"""The agent's tools: list repositories, list files, search, read.

ADK turns each plain function into a tool: the name becomes the tool name, the
docstring is the description sent to the model (so it is a prompt), the type hints
become the argument schema, and the returned dict is handed back to the model.

Every tool catches RepoError and returns it as text: the model then sees what went
wrong ("unknown repository", "no such file") and can correct itself, instead of the
whole request failing with an exception.
"""

import fnmatch
import os

from . import repo_store
from .repo_store import RepoError

MAX_FILES = 400
MAX_MATCHES = 60
MAX_LINE_LENGTH = 300
MAX_READ_LINES = 400
MAX_FILE_BYTES = 2_000_000


def _error(exc: Exception) -> dict:
    return {"status": "error", "error_message": str(exc)}


def list_repositories() -> dict:
    """Lists the git repositories that form the knowledge base.

    Call this first when it is not obvious which repository a question is about.
    For each repository returns its name, URL, description, whether it is already
    downloaded and, if so, the commit it is at and the submodules it contains.
    """
    try:
        result = []
        for name, repo in repo_store.configured_repos().items():
            entry = {"name": name, "url": repo.url, "description": repo.description, "downloaded": repo_store.is_cloned(name)}
            if entry["downloaded"]:
                entry["commit"] = repo_store.head(name)
                entry["submodules"] = repo_store.submodules(name)
            result.append(entry)
        return {"status": "success", "repositories": result}
    except (RepoError, OSError, ValueError) as exc:
        return _error(exc)


def sync_repository(repository: str, refresh: bool = False) -> dict:
    """Downloads a repository (with its submodules) or updates it to the newest commit.

    The other tools download a repository by themselves on first use, so this is only
    needed to update one: pass refresh=true when the user asks for the latest state.

    Args:
        repository: name of the repository, as returned by list_repositories.
        refresh: true to fetch the newest commit of an already downloaded repository.
    """
    try:
        repo_store.ensure(repository, refresh=refresh)
        return {
            "status": "success",
            "commit": repo_store.head(repository),
            "submodules": repo_store.submodules(repository),
        }
    except (RepoError, OSError, ValueError) as exc:
        return _error(exc)


def list_files(repository: str, directory: str = "", name_pattern: str = "") -> dict:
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
        base = repo_store.resolve(repository, directory)
        root = repo_store.repo_dir(repository).resolve()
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


def search_code(repository: str, query: str, path_pattern: str = "", regex: bool = False) -> dict:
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
        root = repo_store.ensure(repository)
        args = ["grep", "--recurse-submodules", "-n", "-I", "-i", "--no-color", "-E" if regex else "-F", "-e", query]
        if path_pattern:
            args += ["--", path_pattern]
        lines = repo_store.git(*args, cwd=root).splitlines()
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


def read_file(repository: str, path: str, start_line: int = 1, max_lines: int = 200) -> dict:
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
        file = repo_store.resolve(repository, path)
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
