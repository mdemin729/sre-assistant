"""Read one text file of a GitHub repository over the REST API.

See github_list_files.py for the background; one node per file.
"""

import base64

import httpx
from lfx.custom import Component
from lfx.io import IntInput, MessageTextInput, Output, SecretStrInput
from lfx.schema.data import Data

_API = "https://api.github.com"


def _get(path: str, token: str | None, params: dict | None = None) -> dict:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = httpx.get(f"{_API}{path}", headers=headers, params=params, timeout=30, follow_redirects=True)
    if response.status_code == 404:  # noqa: PLR2004
        msg = f"Not found: {path}. Check the repository name, the path and the branch."
        raise ValueError(msg)
    if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0":  # noqa: PLR2004
        msg = "GitHub rate limit reached. Add a token in the node settings to raise it."
        raise ValueError(msg)
    response.raise_for_status()
    return response.json()


def _repo(value: str) -> str:
    repo = str(value).strip().removeprefix("https://github.com/").removesuffix(".git").strip("/")
    if repo.count("/") != 1:
        msg = "Repository must look like `owner/name`."
        raise ValueError(msg)
    return repo


class GitHubReadFile(Component):
    display_name = "GitHub: Read File"
    description = "Read one text file from a GitHub repository."
    name = "GitHubReadFilePublic"
    icon = "Github"

    inputs = [
        MessageTextInput(name="repository", display_name="Repository", info="`owner/name`", required=True, tool_mode=True),
        MessageTextInput(name="path", display_name="File Path", info="Path inside the repository, e.g. README.md", required=True, tool_mode=True),
        MessageTextInput(name="branch", display_name="Branch", info="Empty: the default branch.", advanced=True),
        SecretStrInput(name="token", display_name="GitHub Token", info="Optional. Needed only for private repositories or higher rate limits.", advanced=True),
        IntInput(name="max_chars", display_name="Max Characters", value=40000, advanced=True),
    ]

    outputs = [Output(display_name="File", name="file", method="read_file")]

    def read_file(self) -> Data:
        repo = _repo(self.repository)
        path = str(self.path).strip().strip("/")
        branch = str(self.branch or "").strip()
        item = _get(f"/repos/{repo}/contents/{path}", self.token, {"ref": branch} if branch else None)
        if isinstance(item, list):
            msg = f"{path} is a folder. Use `GitHub: List Files`."
            raise ValueError(msg)
        text = base64.b64decode(item.get("content", "")).decode("utf-8", errors="replace")
        limit = int(self.max_chars)
        return Data(data={"repository": repo, "path": path, "truncated": len(text) > limit, "text": text[:limit]})
