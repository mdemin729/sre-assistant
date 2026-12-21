"""Applies blueprint.yaml to the machine. Run as root by vm/startup.sh at every boot.

What it does, in order:
  1. `initialize` as root, only when its text changed since the last run;
  2. the agent's home: OpenCode configuration, rules and skills from home/;
  3. the repositories: clone or update, as the agent's user;
  4. `maintenance` as the agent's user in ~/repos;
  5. `knowledge` into ~/repos/AGENTS.md.

The agent may write only where it works: its clones, ~/scratch and OpenCode's own data.
Its home, its configuration, rules, skills and the knowledge file belong to root, and
the limits to the runner's folder, so a request cannot talk the agent into rewriting
what every later session starts from.

Only the standard library and PyYAML (python3-yaml from Debian). The checks of the file
(`load`) are separate from the actions, so tests and the deploy script can validate a
blueprint on any machine: `python blueprint.py check blueprint.yaml`.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import yaml

USER = "agent"
HOME = Path("/home") / USER
REPOS = HOME / "repos"
WRITABLE = (".local", ".cache", "scratch")      # of the home, what the agent owns
RUNNER_USER = "runner"
RUNNER_STATE = Path("/var/lib/workspace-runner")  # the runner's books; not the agent's to write
OLD_STATE = HOME / "state"                        # where they were before the two users were split
OPENCODE = HOME / ".config" / "opencode"
STAMP = Path("/var/lib/workspace/initialize.sha256")
METADATA = "http://metadata.google.internal/computeMetadata/v1"

DEFAULT_LIMITS = {"request_usd": 0.5, "daily_usd": 10.0, "timeout_seconds": 600, "parallel": 2}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
KNOWN = {"agent", "limits", "repositories", "initialize", "maintenance", "knowledge"}


class BlueprintError(ValueError):
    """The blueprint file says something this version cannot do."""


def load(path: str | Path) -> dict:
    """Reads and checks a blueprint; returns it with the defaults filled in."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise BlueprintError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BlueprintError("a blueprint is a mapping of sections")
    unknown = set(data) - KNOWN
    if unknown:
        raise BlueprintError(f"unknown section(s): {', '.join(sorted(unknown))}")

    model = (data.get("agent") or {}).get("model")
    if not isinstance(model, str) or "/" not in model:
        raise BlueprintError("agent.model must be '<provider>/<model>'")

    limits = {**DEFAULT_LIMITS, **(data.get("limits") or {})}
    for key, value in limits.items():
        if key not in DEFAULT_LIMITS:
            raise BlueprintError(f"unknown limit: {key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise BlueprintError(f"limits.{key} must be a positive number")

    repositories, names = [], set()
    for item in data.get("repositories") or []:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            raise BlueprintError("every repository needs a url")
        url = urlsplit(item["url"])
        if url.scheme != "https" or not url.netloc or url.username or url.password:
            raise BlueprintError(f"{item['url']}: only https URLs without credentials")
        name = item.get("name") or url.path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
        if not NAME.match(name) or name in names:
            raise BlueprintError(f"{item['url']}: folder name '{name}' is invalid or used twice")
        names.add(name)
        for key in ("ref", "token_secret"):
            if key in item and not (isinstance(item[key], str) and NAME.match(item[key].replace("/", "-"))):
                raise BlueprintError(f"{item['url']}: bad {key}")
        repositories.append({"url": item["url"], "name": name, "host": url.netloc,
                             "ref": item.get("ref"), "token_secret": item.get("token_secret")})

    for section in ("initialize", "maintenance"):
        if not isinstance(data.get(section, ""), str):
            raise BlueprintError(f"{section} must be a block of shell text")

    knowledge = []
    for item in data.get("knowledge") or []:
        if not isinstance(item, dict) or not isinstance(item.get("contents"), str):
            raise BlueprintError("every knowledge item needs contents")
        knowledge.append({"name": str(item.get("name", "note")), "contents": item["contents"]})

    return {"model": model, "limits": limits, "repositories": repositories,
            "initialize": data.get("initialize", ""), "maintenance": data.get("maintenance", ""),
            "knowledge": knowledge}


def opencode_config(blueprint: dict) -> dict:
    """The OpenCode configuration of the agent's user (format of OpenCode 1.x)."""
    return {
        "$schema": "https://opencode.ai/config.json",
        "model": blueprint["model"],
        "autoupdate": False,     # the version is the one the startup script installs
        "share": "disabled",     # sessions are never published
        # The agent may run commands and write scratch files; what it can reach is decided
        # by the machine's service account and the read-only tokens, not by these rules.
        "permission": {"edit": "allow", "bash": "allow", "webfetch": "deny"},
    }


def knowledge_text(blueprint: dict) -> str:
    parts = ["# This workspace\n"]
    for item in blueprint["knowledge"]:
        parts.append(f"## {item['name']}\n\n{item['contents'].rstrip()}\n")
    return "\n".join(parts)


# ---------------------------------------------------------------- actions (on the VM)

def run(command: list[str], *, user: str | None = None, cwd: Path | None = None,
        env: dict | None = None) -> None:
    if user:
        command = ["runuser", "-u", user, "--", *command]
    print("+", " ".join(command[:6]), flush=True)
    subprocess.run(command, cwd=cwd, env={**os.environ, **(env or {})}, check=True)


def metadata(path: str) -> str:
    request = urllib.request.Request(f"{METADATA}/{path}", headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read().decode()


def secret(name: str) -> str:
    """Reads a secret with the machine's own identity. The value stays in memory."""
    project = metadata("project/project-id")
    token = json.loads(metadata("instance/service-accounts/default/token"))["access_token"]
    url = f"https://secretmanager.googleapis.com/v1/projects/{project}/secrets/{name}/versions/latest:access"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return base64.b64decode(json.load(response)["payload"]["data"]).decode().strip()


def git_env(repository: dict) -> dict:
    """How git gets the token: environment only, never a URL, a file or a command line."""
    if not repository["token_secret"]:
        return {}
    basic = base64.b64encode(f"x-access-token:{secret(repository['token_secret'])}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.https://{repository['host']}/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}


def apply(path: str, bundle: Path) -> None:
    blueprint = load(path)

    digest = hashlib.sha256(blueprint["initialize"].encode()).hexdigest()
    if blueprint["initialize"].strip() and (not STAMP.exists() or STAMP.read_text() != digest):
        run(["bash", "-euo", "pipefail", "-c", blueprint["initialize"]],
            env={"DEBIAN_FRONTEND": "noninteractive"})
        STAMP.parent.mkdir(parents=True, exist_ok=True)
        STAMP.write_text(digest)

    # The runner's books. Sessions and spending made before the two users were split
    # are taken along once.
    RUNNER_STATE.mkdir(parents=True, exist_ok=True)
    for name in ("sessions.json", "spend.json"):
        if (OLD_STATE / name).is_file() and not (RUNNER_STATE / name).exists():
            shutil.copyfile(OLD_STATE / name, RUNNER_STATE / name)
    (RUNNER_STATE / "limits.json").write_text(json.dumps(blueprint["limits"]))
    run(["chown", "-R", f"{RUNNER_USER}:{RUNNER_USER}", str(RUNNER_STATE)])
    run(["chmod", "700", str(RUNNER_STATE)])

    # The home is rebuilt as a list of what may be there: OpenCode also reads rules,
    # skills and configuration from other places in a home (~/.claude, ~/.agents, an
    # opencode.json next to the clones), so whatever is not listed is removed.
    names = {repository["name"] for repository in blueprint["repositories"]}
    keep = {HOME: {".config", "repos", *WRITABLE}, HOME / ".config": {"opencode"}, REPOS: {"AGENTS.md", *names}}
    for folder, kept in keep.items():
        folder.mkdir(parents=True, exist_ok=True)
        for entry in folder.iterdir():
            if entry.name not in kept:
                print("removing", entry, flush=True)
                shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
    shutil.rmtree(OPENCODE, ignore_errors=True)              # a removed skill goes away
    OPENCODE.mkdir()
    (OPENCODE / "opencode.json").write_text(json.dumps(opencode_config(blueprint), indent=2))
    shutil.copyfile(bundle / "home" / "AGENTS.md", OPENCODE / "AGENTS.md")
    shutil.copytree(bundle / "home" / "skills", OPENCODE / "skills")
    (REPOS / "AGENTS.md").write_text(knowledge_text(blueprint))
    for path in (HOME, HOME / ".config", REPOS):
        os.chown(path, 0, 0)
        path.chmod(0o755)
    run(["chown", "-R", "root:root", str(OPENCODE), str(REPOS / "AGENTS.md")])
    run(["chmod", "-R", "a+rX,go-w", str(OPENCODE), str(REPOS / "AGENTS.md")])
    for name in WRITABLE:
        (HOME / name).mkdir(exist_ok=True)
        run(["chown", "-R", f"{USER}:{USER}", str(HOME / name)])

    for repository in blueprint["repositories"]:
        target, env = REPOS / repository["name"], git_env(repository)
        target.mkdir(exist_ok=True)                          # ~/repos itself is root's
        run(["chown", "-R", f"{USER}:{USER}", str(target)])
        if not (target / ".git").exists():
            run(["git", "clone", repository["url"], str(target)], user=USER, env=env)
        else:
            run(["git", "-C", str(target), "fetch", "--prune", "origin"], user=USER, env=env)
        if repository["ref"]:
            run(["git", "-C", str(target), "checkout", repository["ref"]], user=USER)
        # A branch follows its remote; a tag or a commit has nothing to follow.
        subprocess.run(["runuser", "-u", USER, "--", "git", "-C", str(target), "merge", "--ff-only", "@{u}"],
                       check=False)

    if blueprint["maintenance"].strip():
        run(["bash", "-euo", "pipefail", "-c", blueprint["maintenance"]], user=USER, cwd=REPOS,
            env={"HOME": str(HOME)})


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "check":
            checked = load(sys.argv[2])
            print(f"ok: {len(checked['repositories'])} repositories, model {checked['model']}")
        elif len(sys.argv) == 3 and sys.argv[1] == "apply":
            apply(sys.argv[2], Path(sys.argv[2]).resolve().parent)
        else:
            sys.exit("usage: blueprint.py check|apply <blueprint.yaml>")
    except BlueprintError as exc:
        sys.exit(f"blueprint: {exc}")
