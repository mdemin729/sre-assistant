"""List the files of a GitHub repository.

Langflow's built-in GitHub bundle works through a GitHub App and covers issues and pull
requests, not file contents. This node reads the file tree over the REST API. Public
repositories need no credentials (60 requests per hour per IP); a token is optional
and, if used, is kept as an encrypted Langflow global variable, not in a file.

One node per file: see google_cloud/bigquery_query.py.
"""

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


class GitHubListFiles(Component):
    display_name = "GitHub: List Files"
    description = "List the files of a GitHub repository (optionally under a folder)."
    name = "GitHubListFilesPublic"
    icon = "Github"

    inputs = [
        MessageTextInput(name="repository", display_name="Repository", info="`owner/name`", required=True, tool_mode=True),
        MessageTextInput(name="folder", display_name="Folder", info="Only files under this path. Empty: whole repository.", tool_mode=True),
        MessageTextInput(name="branch", display_name="Branch", info="Empty: the default branch.", advanced=True),
        SecretStrInput(name="token", display_name="GitHub Token", info="Optional. Needed only for private repositories or higher rate limits.", advanced=True),
        IntInput(name="max_files", display_name="Max Files", value=300, advanced=True),
    ]

    outputs = [Output(display_name="Files", name="files", method="list_files")]

    def list_files(self) -> Data:
        repo = _repo(self.repository)
        branch = str(self.branch or "").strip() or _get(f"/repos/{repo}", self.token)["default_branch"]
        tree = _get(f"/repos/{repo}/git/trees/{branch}", self.token, {"recursive": "1"})
        prefix = str(self.folder or "").strip().strip("/")
        files = [
            {"path": item["path"], "size": item.get("size", 0)}
            for item in tree["tree"]
            if item["type"] == "blob" and (not prefix or item["path"].startswith(prefix + "/") or item["path"] == prefix)
        ]
        self.status = f"{len(files)} files"
        return Data(data={"repository": repo, "branch": branch, "files": files[: int(self.max_files)], "total": len(files)})
