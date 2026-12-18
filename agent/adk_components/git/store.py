"""Local store of git repositories: clones them on demand and keeps them for reuse.

The store is the knowledge base behind `GitRepositoryToolset`. It only shells out to the
`git` command line (no git library): the same binary works for GitHub, GitLab and any
other HTTPS remote.

Layout on disk:  <cache dir>/<repository name>/   - one shallow clone per repository,
with its submodules checked out inside it, so a search covers the dependencies that a
project pulls in through submodules.

Safety rules applied to every git call (see `_git_env`):
  * A token for a private repository is never written anywhere. The settings hold a
    connection per host that names a secret; its value is put into the environment of the git child process
    only, and git asks for it through a credential helper at the moment it needs it.
    The same token serves the submodules that live on the same host.
  * HTTPS only. Submodules that point at SSH addresses of the well-known hosts are
    rewritten to HTTPS, anything else fails instead of trying another protocol.
  * git never asks for a password interactively (it would hang a server process).
  * Symbolic links are checked out as plain text files, so a repository cannot make
    a read escape from its own directory.
  * Nothing from a repository is ever executed: clones do not run hooks, and the agent
    has no tool that runs code.
"""

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from ..connections import GitHostConnection
from ..secrets import Secret, SecretError

log = logging.getLogger("adk_components.git")

CLONE_TIMEOUT_S = 600

# git reads this file instead of the user's ~/.gitconfig. A file is used (rather than
# `git -c key=value`) because git strips command-line settings when it starts the child
# process that clones a submodule, while GIT_CONFIG_GLOBAL is passed down.
_GIT_CONFIG = """\
[core]
	symlinks = false
	longpaths = true
[advice]
	detachedHead = false
[url "https://github.com/"]
	insteadOf = git@github.com:
	insteadOf = ssh://git@github.com/
	insteadOf = git://github.com/
[url "https://gitlab.com/"]
	insteadOf = git@gitlab.com:
	insteadOf = ssh://git@gitlab.com/
"""


class RepoError(Exception):
    """A problem the model can be told about (unknown repository, failed clone, bad path)."""


class Repository(BaseModel):
    """One repository of the knowledge base."""

    # Also the directory name of the clone and the name the model uses for it.
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    url: str
    ref: str | None = None  # branch or tag; None means the remote's default branch
    description: str = ""  # tells the model what the repository is about

    @property
    def host(self) -> str:
        """Host with port, e.g. "gitlab.com": what a GitHostConnection is matched by."""
        return urlsplit(self.url).netloc


class GitRepositoriesConfig(BaseModel):
    """Settings of the git knowledge base (see GitRepositoryToolset)."""

    repositories: list[Repository]
    # One connection per private host. Its token is used for every repository and
    # submodule on that host. Read-only tokens are enough.
    connections: list[GitHostConnection] = []
    # The short form of the same: {"github.com": Secret("github-read-token")}.
    tokens: dict[str, Secret] = {}
    # Where the clones live. Give each differently configured toolset its own directory.
    cache_dir: Path | None = None
    # Accept http:// URLs. For tests against a local git server only.
    allow_http: bool = False

    @field_validator("repositories")
    @classmethod
    def _unique_names(cls, repositories: list[Repository]) -> list[Repository]:
        names = [r.name for r in repositories]
        duplicates = {n for n in names if names.count(n) > 1}
        if duplicates:
            raise ValueError(f"Repository names must be unique: {', '.join(sorted(duplicates))}")
        return repositories

    def hosts(self) -> dict[str, GitHostConnection]:
        """Both settings as one mapping of host to connection."""
        result = {host: GitHostConnection(host, token=token) for host, token in self.tokens.items()}
        for connection in self.connections:
            if connection.host in result:
                raise ValueError(f"More than one connection (or token) for the git host {connection.host}")
            result[connection.host] = connection
        return result


def default_cache_dir() -> Path:
    """$ADK_COMPONENTS_CACHE/git, or a directory under the system's temporary directory.

    On Cloud Run the file system is memory: clones count against the memory limit and
    are made again after a restart (docs/FINDINGS.md).
    """
    base = os.environ.get("ADK_COMPONENTS_CACHE") or Path(tempfile.gettempdir()) / "adk-components"
    return Path(base) / "git"


class RepositoryStore:
    def __init__(self, config: GitRepositoriesConfig) -> None:
        self.repos = {repo.name: repo for repo in config.repositories}
        self.hosts = config.hosts()
        self.allow_http = config.allow_http
        self.cache_dir = Path(config.cache_dir or default_cache_dir()).resolve()
        for repo in config.repositories:
            if not (repo.url.startswith("https://") or (self.allow_http and repo.url.startswith("http://"))):
                raise ValueError(f"Repository {repo.name}: only https:// URLs are supported, got {repo.url}")
        # The token of host number N travels in this environment variable of the git process.
        self._token_variables = {host: f"ADK_GIT_TOKEN_{i}" for i, host in enumerate(sorted(self.hosts))}
        # One lock per repository: two sessions asking for the same repository at once
        # must not clone it twice. (Sessions of one agent process share this store.)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    # --- git ---------------------------------------------------------------------

    def _credential_config(self) -> str:
        """git settings that hand out the tokens, one section per host that has one.

        A credential helper is a command git runs when a server asks for a password.
        Here it is a one-line shell function that prints the value of an environment
        variable, so this file contains the variable's NAME only. The empty `helper =`
        line first removes the helpers inherited from the system configuration (on
        Windows that is a credential manager which would otherwise open a login window).
        """
        sections = []
        for host, variable in self._token_variables.items():
            user = self.hosts[host].user()
            helper = f"!f() {{ test \\\"$1\\\" = get && printf 'username=%s\\\\npassword=%s\\\\n' {user} \\\"${variable}\\\"; }}; f"
            for scheme in ("https", "http") if self.allow_http else ("https",):
                sections.append(f'[credential "{scheme}://{host}"]\n\thelper =\n\thelper = "{helper}"\n')
        return "".join(sections)

    def _git_env(self) -> dict[str, str]:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        content = _GIT_CONFIG + self._credential_config()
        # The file name carries a hash of the content, so two stores that share a cache
        # directory but differ in settings never overwrite each other's file.
        config = self.cache_dir / f".gitconfig-{hashlib.sha256(content.encode()).hexdigest()[:12]}"
        if not config.exists():
            config.write_text(content, encoding="utf-8")
        env = dict(os.environ)
        env.update(
            GIT_CONFIG_GLOBAL=str(config),
            GIT_ALLOW_PROTOCOL="https:http" if self.allow_http else "https",  # applies to submodules as well
            GIT_TERMINAL_PROMPT="0",
            GCM_INTERACTIVE="never",  # the Windows credential manager must not open a window
            GIT_LFS_SKIP_SMUDGE="1",  # large binary files are of no use for answering questions
        )
        for host, variable in self._token_variables.items():
            try:
                env[variable] = self.hosts[host].token.value()
            except SecretError as exc:
                # Not fatal here: repositories on other hosts must keep working. A
                # repository on this host fails in `ensure` with the full message.
                log.warning("no git token for %s: %s", host, exc)
        return env

    def git(self, *args: str, cwd: Path | None = None, timeout: int = 120) -> str:
        """Runs git and returns its output; raises RepoError with git's own message on failure."""
        try:
            done = subprocess.run(  # noqa: S603 - arguments are a list, no shell is involved
                ["git", *args],
                cwd=cwd,
                env=self._git_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RepoError(f"git {args[0]} did not finish in {timeout} seconds") from exc
        # 1 from `git grep` means "no matches", which is not an error.
        if done.returncode != 0 and not (args[0] == "grep" and done.returncode == 1):
            raise RepoError(f"git {args[0]} failed: {done.stderr.strip()[-800:]}")
        return done.stdout

    # --- clones ------------------------------------------------------------------

    def _lock(self, name: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(name, threading.Lock())

    def repo_dir(self, name: str) -> Path:
        return self.cache_dir / name

    def is_cloned(self, name: str) -> bool:
        return name in self.repos and (self.repo_dir(name) / ".git").exists()

    def ensure(self, name: str, refresh: bool = False) -> Path:
        """Returns the local directory of a repository, cloning it first when needed.

        An existing clone is reused as it is, also across restarts of the agent. With
        `refresh` it is moved to the newest commit of its branch.
        """
        if name not in self.repos:
            raise RepoError(f"Unknown repository '{name}'. Known repositories: {', '.join(sorted(self.repos))}")
        repo = self.repos[name]
        target = self.repo_dir(name)
        with self._lock(name):
            if self.is_cloned(name) and not refresh:
                return target
            if repo.host in self.hosts:
                try:  # fail with a clear message before git fails with an obscure one
                    self.hosts[repo.host].token.value()
                except SecretError as exc:
                    raise RepoError(f"Repository '{name}' needs an access token for {repo.host}: {exc}") from exc
            if not self.is_cloned(name):
                self._clone(repo, target)
            else:
                self._refresh(repo, target)
        return target

    def _clone(self, repo: Repository, target: Path) -> None:
        # Clone into a temporary directory and rename at the end: a reader never sees a
        # half-finished clone, and a second process that lost the race just drops its copy.
        temp = self.cache_dir / f".tmp-{repo.name}-{uuid.uuid4().hex[:8]}"
        command = ["clone", "--depth", "1", "--single-branch", "--recurse-submodules", "--shallow-submodules"]
        if repo.ref:
            command += ["--branch", repo.ref]
        try:
            self.git(*command, repo.url, str(temp), timeout=CLONE_TIMEOUT_S)
            try:
                temp.rename(target)
            except OSError:
                if not self.is_cloned(repo.name):
                    raise
        finally:
            if temp.exists():
                shutil.rmtree(temp, ignore_errors=True)

    def _refresh(self, repo: Repository, target: Path) -> None:
        self.git("fetch", "--depth", "1", "origin", repo.ref or "HEAD", cwd=target, timeout=CLONE_TIMEOUT_S)
        # The clone is a cache that nobody edits, so moving it with --hard loses nothing.
        self.git("reset", "--hard", "FETCH_HEAD", cwd=target)
        self.git("submodule", "update", "--init", "--recursive", "--depth", "1", cwd=target, timeout=CLONE_TIMEOUT_S)

    def head(self, name: str) -> str:
        return self.git("log", "-1", "--format=%h %cs %s", cwd=self.repo_dir(name)).strip()

    def submodules(self, name: str) -> list[dict]:
        """Submodules that are checked out inside the clone, nested ones included."""
        out = self.git("submodule", "status", "--recursive", cwd=self.repo_dir(name))
        result = []
        for line in out.splitlines():
            parts = line.strip().lstrip("+-U").split()
            if len(parts) >= 2:
                result.append({"path": parts[1], "commit": parts[0][:10]})
        return result

    def resolve(self, name: str, relative: str) -> Path:
        """Turns a path given by the model into a real path inside the repository.

        The model is not trusted with paths: anything that ends up outside the clone
        ("../..", an absolute path) is refused.
        """
        root = self.ensure(name).resolve()
        path = (root / relative.strip().lstrip("/\\")).resolve()
        if path != root and root not in path.parents:
            raise RepoError(f"Path '{relative}' is outside of repository '{name}'")
        if ".git" in path.relative_to(root).parts:
            raise RepoError("The .git directory is not readable")
        return path
