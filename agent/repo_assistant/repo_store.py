"""Local store of git repositories: clones them on demand and keeps them for reuse.

The store is the agent's knowledge base. It only shells out to the `git` command line
(no git library): the same binary works for GitHub, GitLab and any other HTTPS remote.

Layout on disk:  <cache dir>/<repository name>/   - one shallow clone per repository,
with its submodules checked out inside it, so a search covers the dependencies that a
project pulls in through submodules.

Safety rules applied to every git call (see `_git_env`):
  * A token for a private repository is never written anywhere: `repos.json` names the
    environment variable that holds it, and git asks for it through a credential
    helper at the moment it needs it. The same token serves the submodules that live
    on the same host.
  * HTTPS only. Submodules that point at SSH addresses of the well-known hosts are
    rewritten to HTTPS, anything else fails instead of trying another protocol.
  * git never asks for a password interactively (it would hang a server process).
  * Symbolic links are checked out as plain text files, so a repository cannot make
    a read escape from its own directory.
  * Nothing from a repository is ever executed: clones do not run hooks, and the agent
    has no tool that runs code.
"""

import json
import os
import re
import shutil
import subprocess
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

PACKAGE_DIR = Path(__file__).parent

# Where the list of repositories comes from and where the clones live. Both can be
# overridden through the environment, which is how a deployment will point them at a
# mounted volume later.
CONFIG_FILE = Path(os.environ.get("REPO_ASSISTANT_CONFIG", PACKAGE_DIR / "repos.json"))
CACHE_DIR = Path(os.environ.get("REPO_ASSISTANT_CACHE", PACKAGE_DIR.parent / ".repo-cache")).resolve()

CLONE_TIMEOUT_S = 600

# Plain http:// is refused unless this is set. It exists for the integration test, which
# talks to a GitLab container on localhost; never set it in a deployment.
ALLOW_HTTP = os.environ.get("REPO_ASSISTANT_ALLOW_HTTP") == "1"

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


@dataclass(frozen=True)
class Repo:
    name: str
    url: str
    ref: str | None = None  # branch or tag; None means the remote's default branch
    description: str = ""
    # Name of the environment variable that holds a read-only access token; None for a
    # public repository. The token itself never appears in the configuration.
    token_env: str | None = None

    @property
    def host(self) -> str:
        """Scheme and host, e.g. "https://gitlab.com": what a token is valid for."""
        parts = urlsplit(self.url)
        return f"{parts.scheme}://{parts.netloc}"


def configured_repos() -> dict[str, Repo]:
    """Reads the list of repositories. Read on every call: the file is small, and an
    edit takes effect without restarting the agent."""
    entries = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    repos = {}
    for entry in entries:
        repo = Repo(entry["name"], entry["url"], entry.get("ref"), entry.get("description", ""), entry.get("token_env"))
        if not (repo.url.startswith("https://") or (ALLOW_HTTP and repo.url.startswith("http://"))):
            raise RepoError(f"Repository {repo.name}: only https:// URLs are supported, got {repo.url}")
        if repo.token_env and not re.fullmatch(r"[A-Z_][A-Z0-9_]*", repo.token_env):
            raise RepoError(f"Repository {repo.name}: token_env must be the NAME of an environment variable")
        repos[repo.name] = repo
    return repos


def _credential_config() -> str:
    """git settings that hand out the tokens, one section per host that has one.

    A credential helper is a command git runs when a server asks for a password. Here
    it is a one-line shell function that prints the value of an environment variable,
    so this file contains the variable's NAME only. The empty `helper =` line first
    removes the helpers inherited from the system configuration (on Windows that is a
    credential manager which would otherwise open a login window).
    """
    sections = []
    seen = set()
    for repo in configured_repos().values():
        if not repo.token_env or repo.host in seen:
            continue
        seen.add(repo.host)
        # GitLab accepts any user name together with an access token; GitHub documents
        # this one for tokens.
        user = "x-access-token" if "github" in repo.host else "oauth2"
        helper = f"!f() {{ test \\\"$1\\\" = get && printf 'username=%s\\\\npassword=%s\\\\n' {user} \\\"${repo.token_env}\\\"; }}; f"
        sections.append(f'[credential "{repo.host}"]\n\thelper =\n\thelper = "{helper}"\n')
    return "".join(sections)


def _git_env() -> dict[str, str]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    config = CACHE_DIR / ".gitconfig"
    wanted = _GIT_CONFIG + _credential_config()
    if not config.exists() or config.read_text(encoding="utf-8") != wanted:
        config.write_text(wanted, encoding="utf-8")
    env = dict(os.environ)
    env.update(
        GIT_CONFIG_GLOBAL=str(config),
        GIT_ALLOW_PROTOCOL="https:http" if ALLOW_HTTP else "https",  # applies to submodules as well
        GIT_TERMINAL_PROMPT="0",
        GCM_INTERACTIVE="never",  # the Windows credential manager must not open a window
        GIT_LFS_SKIP_SMUDGE="1",  # large binary files are of no use for answering questions
    )
    return env


def git(*args: str, cwd: Path | None = None, timeout: int = 120) -> str:
    """Runs git and returns its output; raises RepoError with git's own message on failure."""
    try:
        done = subprocess.run(  # noqa: S603 - arguments are a list, no shell is involved
            ["git", *args],
            cwd=cwd,
            env=_git_env(),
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


# One lock per repository: two sessions asking for the same repository at once must not
# clone it twice. (Sessions of one agent process share this dictionary.)
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(name: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(name, threading.Lock())


def repo_dir(name: str) -> Path:
    return CACHE_DIR / name


def is_cloned(name: str) -> bool:
    return (repo_dir(name) / ".git").exists()


def ensure(name: str, refresh: bool = False) -> Path:
    """Returns the local directory of a repository, cloning it first when needed.

    An existing clone is reused as it is, also across restarts of the agent. With
    `refresh` it is moved to the newest commit of its branch.
    """
    repos = configured_repos()
    if name not in repos:
        raise RepoError(f"Unknown repository '{name}'. Known repositories: {', '.join(sorted(repos))}")
    repo = repos[name]
    if repo.token_env and not os.environ.get(repo.token_env):
        raise RepoError(f"Repository '{name}' needs an access token in the environment variable {repo.token_env}, which is not set")
    target = repo_dir(name)
    with _lock(name):
        if not is_cloned(name):
            _clone(repo, target)
        elif refresh:
            _refresh(repo, target)
    return target


def _clone(repo: Repo, target: Path) -> None:
    # Clone into a temporary directory and rename at the end: a reader never sees a
    # half-finished clone, and a second process that lost the race just drops its copy.
    temp = CACHE_DIR / f".tmp-{repo.name}-{uuid.uuid4().hex[:8]}"
    command = ["clone", "--depth", "1", "--single-branch", "--recurse-submodules", "--shallow-submodules"]
    if repo.ref:
        command += ["--branch", repo.ref]
    try:
        git(*command, repo.url, str(temp), timeout=CLONE_TIMEOUT_S)
        try:
            temp.rename(target)
        except OSError:
            if not is_cloned(repo.name):
                raise
    finally:
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)


def _refresh(repo: Repo, target: Path) -> None:
    git("fetch", "--depth", "1", "origin", repo.ref or "HEAD", cwd=target, timeout=CLONE_TIMEOUT_S)
    # The clone is a cache that nobody edits, so moving it with --hard loses nothing.
    git("reset", "--hard", "FETCH_HEAD", cwd=target)
    git("submodule", "update", "--init", "--recursive", "--depth", "1", cwd=target, timeout=CLONE_TIMEOUT_S)


def head(name: str) -> str:
    return git("log", "-1", "--format=%h %cs %s", cwd=repo_dir(name)).strip()


def submodules(name: str) -> list[dict]:
    """Submodules that are checked out inside the clone, nested ones included."""
    out = git("submodule", "status", "--recursive", cwd=repo_dir(name))
    result = []
    for line in out.splitlines():
        parts = line.strip().lstrip("+-U").split()
        if len(parts) >= 2:
            result.append({"path": parts[1], "commit": parts[0][:10]})
    return result


def resolve(name: str, relative: str) -> Path:
    """Turns a path given by the model into a real path inside the repository.

    The model is not trusted with paths: anything that ends up outside the clone
    ("../..", an absolute path) is refused.
    """
    root = ensure(name).resolve()
    path = (root / relative.strip().lstrip("/\\")).resolve()
    if path != root and root not in path.parents:
        raise RepoError(f"Path '{relative}' is outside of repository '{name}'")
    if ".git" in path.relative_to(root).parts:
        raise RepoError("The .git directory is not readable")
    return path
