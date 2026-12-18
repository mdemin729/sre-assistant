"""GitRepositoryToolset: a set of git repositories as a knowledge base for an agent.

A toolset is ADK's unit of reuse for tools: an object that is configured once and then
put into `tools=[...]` of any agent. This one is configured with the repositories to
clone and, for private hosts, the connections that name the access tokens:

    repositories = GitRepositoryToolset(
        repositories=[
            {"name": "shop-app", "url": "https://gitlab.com/acme/shop-app.git",
             "description": "The online shop: API and checkout."},
        ],
        connections=[GitHostConnection("gitlab.com", token=Secret("gitlab-read-token"))],
    )
    agent = Agent(..., tools=[repositories])

It gives the agent five read-only tools: list_repositories, sync_repository, list_files,
search_code, read_file. There is no index and no embeddings: the agent explores a
repository the way a developer does.

How ADK turns the methods below into tools: the method name becomes the tool name, the
docstring is the description sent to the model (so it is a prompt), the type hints
become the argument schema, and the returned dict is handed back to the model. Every
tool catches RepoError and returns it as text: the model then sees what went wrong
("unknown repository", "no such file") and can correct itself, instead of the whole
request failing with an exception.
"""

import fnmatch
import json
import os
from pathlib import Path

from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.base_toolset import BaseToolset, ToolPredicate
from google.adk.tools.function_tool import FunctionTool

from ..connections import GitHostConnection, resolve
from ..secrets import Secret
from .store import GitRepositoriesConfig, RepoError, Repository, RepositoryStore

MAX_FILES = 400
MAX_MATCHES = 60
MAX_LINE_LENGTH = 300
MAX_READ_LINES = 400
MAX_FILE_BYTES = 2_000_000


def _error(exc: Exception) -> dict:
    return {"status": "error", "error_message": str(exc)}


class GitRepositoryToolset(BaseToolset):
    def __init__(
        self,
        repositories: list[Repository | dict],
        *,
        connections: list[GitHostConnection | dict | str] | None = None,
        tokens: dict[str, Secret | str] | None = None,
        cache_dir: str | Path | None = None,
        allow_http: bool = False,
        tool_filter: ToolPredicate | list[str] | None = None,
        tool_name_prefix: str | None = None,
    ) -> None:
        """
        Args:
            repositories: what to clone: name, url, optional ref (branch or tag) and a
                description that tells the model what the repository is about.
            connections: one GitHostConnection per private host: the object, its
                settings as a dict, or its name in the connections registry
                (adk_components.connections). The token serves the repositories and
                the submodules on that host. Other hosts are cloned anonymously.
            tokens: the short form of `connections`: {host: Secret}, e.g.
                {"gitlab.com": Secret("gitlab-read-token")}.
            cache_dir: where the clones live; see store.default_cache_dir.
            allow_http: accept http:// URLs (tests against a local git server only).
            tool_filter: names of the tools to expose, to leave some out.
            tool_name_prefix: prefix for the tool names, when one agent gets two toolsets.
        """
        super().__init__(tool_filter=tool_filter, tool_name_prefix=tool_name_prefix)
        # Validation of all settings happens here, when the flow is assembled, not on
        # the first question.
        self.config = GitRepositoriesConfig(
            repositories=repositories,
            connections=[resolve(c, GitHostConnection) for c in connections or []],
            tokens=tokens or {},
            cache_dir=cache_dir,
            allow_http=allow_http,
        )
        self.store = RepositoryStore(self.config)

    # --- other ways to create one ---------------------------------------------------

    @classmethod
    def from_file(cls, path: str | Path, **overrides) -> "GitRepositoryToolset":
        """Reads the settings from a JSON file with the same keys as the constructor."""
        settings = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(**{**settings, **overrides})

    @classmethod
    def from_config(cls, config, config_abs_path: str) -> "GitRepositoryToolset":
        """Called by ADK for an agent defined in YAML (Agent Config):

            tools:
              - name: adk_components.GitRepositoryToolset
                args:
                  repositories:
                    - {name: adk-python, url: https://github.com/google/adk-python.git}
                  connections: [gitlab/main]       # a name in the connections file
        """
        return cls(**config.model_dump())

    # --- for the code that assembles a flow -------------------------------------------

    def prefetch(self) -> dict[str, str]:
        """Clones everything now instead of on the first question. Returns, per
        repository, the commit it is at or the error text."""
        result = {}
        for name in self.store.repos:
            try:
                self.store.ensure(name)
                result[name] = self.store.head(name)
            except (RepoError, OSError) as exc:
                result[name] = f"error: {exc}"
        return result

    def summary(self) -> str:
        """One line per repository; agents put it into their description."""
        return "; ".join(f"{repo.name} ({repo.description or repo.url})" for repo in self.store.repos.values())

    # --- what ADK asks for ----------------------------------------------------------------

    async def get_tools(self, readonly_context: ReadonlyContext | None = None) -> list[BaseTool]:
        methods = [self.list_repositories, self.sync_repository, self.list_files, self.search_code, self.read_file]
        tools = [FunctionTool(method) for method in methods]
        return [tool for tool in tools if self._is_tool_selected(tool, readonly_context)]

    async def close(self) -> None:
        pass  # nothing is held open; the clones stay for the next start

    # --- the tools ------------------------------------------------------------------------

    def list_repositories(self) -> dict:
        """Lists the git repositories that form the knowledge base.

        Call this first when it is not obvious which repository a question is about.
        For each repository returns its name, URL, description, whether it is already
        downloaded and, if so, the commit it is at and the submodules it contains.
        """
        try:
            result = []
            for name, repo in self.store.repos.items():
                entry = {"name": name, "url": repo.url, "description": repo.description, "downloaded": self.store.is_cloned(name)}
                if entry["downloaded"]:
                    entry["commit"] = self.store.head(name)
                    entry["submodules"] = self.store.submodules(name)
                result.append(entry)
            return {"status": "success", "repositories": result}
        except (RepoError, OSError, ValueError) as exc:
            return _error(exc)

    def sync_repository(self, repository: str, refresh: bool = False) -> dict:
        """Downloads a repository (with its submodules) or updates it to the newest commit.

        The other tools download a repository by themselves on first use, so this is only
        needed to update one: pass refresh=true when the user asks for the latest state.

        Args:
            repository: name of the repository, as returned by list_repositories.
            refresh: true to fetch the newest commit of an already downloaded repository.
        """
        try:
            self.store.ensure(repository, refresh=refresh)
            return {
                "status": "success",
                "commit": self.store.head(repository),
                "submodules": self.store.submodules(repository),
            }
        except (RepoError, OSError, ValueError) as exc:
            return _error(exc)

    def list_files(self, repository: str, directory: str = "", name_pattern: str = "") -> dict:
        """Lists files of a repository, submodules included.

        Use it to learn the layout of a project before searching. Start with the root
        (empty directory), then go deeper.

        Args:
            repository: name of the repository.
            directory: directory inside the repository, e.g. "src/main"; empty for the root.
            name_pattern: optional file name pattern such as "*.py" or "Dockerfile*". With a
                pattern the listing is recursive; without one only the given directory is
                listed (files and subdirectories).
        """
        try:
            base = self.store.resolve(repository, directory)
            root = self.store.repo_dir(repository).resolve()
            if not base.is_dir():
                raise RepoError(f"'{directory}' is not a directory in '{repository}'")
            if not name_pattern:
                entries = sorted(base.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
                names = [p.name + ("/" if p.is_dir() else "") for p in entries if p.name != ".git"]
                return {"status": "success", "directory": directory or "/", "entries": names[:MAX_FILES], "truncated": len(names) > MAX_FILES}
            found = []
            for current, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if d != ".git"]
                for file in files:
                    if fnmatch.fnmatch(file, name_pattern):
                        found.append(os.path.relpath(os.path.join(current, file), root).replace(os.sep, "/"))
                        if len(found) > MAX_FILES:
                            return {"status": "success", "files": found[:MAX_FILES], "truncated": True}
            return {"status": "success", "files": sorted(found), "truncated": False}
        except (RepoError, OSError, ValueError) as exc:
            return _error(exc)

    def search_code(self, repository: str, query: str, path_pattern: str = "", regex: bool = False) -> dict:
        """Searches the text of all files of a repository, including its submodules.

        Returns matching lines with file path and line number. The search is
        case-insensitive. Search for identifiers, configuration keys, error messages or
        other words that are likely to appear literally in the code; several short
        searches work better than one long phrase.

        Args:
            repository: name of the repository.
            query: text to look for; a literal string unless regex is true.
            path_pattern: optional limit on file paths, e.g. "*.java" or "docs/*".
            regex: true if query is an extended regular expression.
        """
        try:
            root = self.store.ensure(repository)
            args = ["grep", "--recurse-submodules", "-n", "-I", "-i", "--no-color", "-E" if regex else "-F", "-e", query]
            if path_pattern:
                args += ["--", path_pattern]
            lines = self.store.git(*args, cwd=root).splitlines()
            matches = []
            for line in lines[:MAX_MATCHES]:
                # Format: path:line number:text. A path may contain ":" only in theory.
                path, _, rest = line.partition(":")
                number, _, text = rest.partition(":")
                matches.append({"file": path, "line": int(number) if number.isdigit() else 0, "text": text.strip()[:MAX_LINE_LENGTH]})
            return {
                "status": "success",
                "total_matches": len(lines),
                "matches": matches,
                "truncated": len(lines) > MAX_MATCHES,
            }
        except (RepoError, OSError, ValueError) as exc:
            return _error(exc)

    def read_file(self, repository: str, path: str, start_line: int = 1, max_lines: int = 200) -> dict:
        """Reads a text file of a repository (or a part of it) with line numbers.

        Read the relevant file before answering: a search result shows one line, the
        answer usually needs the surrounding code.

        Args:
            repository: name of the repository.
            path: file path inside the repository, as returned by search_code or list_files.
            start_line: first line to return, counted from 1.
            max_lines: how many lines to return (at most 400). If the file is longer, call
                again with a larger start_line.
        """
        try:
            file = self.store.resolve(repository, path)
            if not file.is_file():
                raise RepoError(f"No file '{path}' in '{repository}'")
            if file.stat().st_size > MAX_FILE_BYTES:
                raise RepoError(f"'{path}' is larger than {MAX_FILE_BYTES} bytes; use search_code to find the relevant lines")
            data = file.read_bytes()
            if b"\0" in data[:8000]:
                raise RepoError(f"'{path}' is a binary file")
            lines = data.decode("utf-8", errors="replace").splitlines()
            start = max(start_line, 1)
            count = max(1, min(max_lines, MAX_READ_LINES))
            chunk = lines[start - 1 : start - 1 + count]
            text = "\n".join(f"{start + i}: {line[:1000]}" for i, line in enumerate(chunk))
            return {
                "status": "success",
                "path": path,
                "total_lines": len(lines),
                "first_line": start,
                "last_line": start + len(chunk) - 1,
                "content": text,
            }
        except (RepoError, OSError, ValueError) as exc:
            return _error(exc)
