"""Read a Google Doc as plain text, as the service account of the workbench.

Langflow's built-in Drive nodes use the `drive.file` scope, which only reaches files
created by the app or picked through it. This node reads any document that was shared
with the workbench's service account (as Viewer): the people who own the documents
decide what the agents may read, with the normal Share dialog.

Authentication: the identity of the Cloud Run service, asked for a read-only Drive
token. No key file. On a developer machine the gcloud user credentials do not carry
the Drive scope, so this node works on Cloud Run only.

One node per file: see bigquery_query.py.
"""

import re

import google.auth
from google.auth.transport.requests import AuthorizedSession
from lfx.custom import Component
from lfx.io import IntInput, MessageTextInput, Output
from lfx.schema.data import Data

_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
_DRIVE = "https://www.googleapis.com/drive/v3/files"


def _session() -> AuthorizedSession:
    credentials, _ = google.auth.default(scopes=_SCOPES)
    return AuthorizedSession(credentials)


def _check(response) -> None:
    if response.status_code == 404:  # noqa: PLR2004
        msg = "Document not found. Share it with the service account of the workbench (Viewer) and try again."
        raise ValueError(msg)
    if response.status_code == 403:  # noqa: PLR2004
        msg = f"Google Drive refused the request: {response.text[:300]}"
        raise ValueError(msg)
    response.raise_for_status()


class GoogleDocsRead(Component):
    display_name = "Google Docs: Read Document"
    description = "Read a Google Doc as text. The document must be shared with the workbench's service account."
    name = "GoogleDocsReadServiceAccount"
    icon = "Google"

    inputs = [
        MessageTextInput(
            name="document",
            display_name="Document URL or ID",
            info="https://docs.google.com/document/d/<id>/edit, or just the id.",
            required=True,
            tool_mode=True,
        ),
        IntInput(name="max_chars", display_name="Max Characters", value=60000, advanced=True),
    ]

    outputs = [Output(display_name="Document", name="document_out", method="read_document")]

    def read_document(self) -> Data:
        value = str(self.document).strip()
        match = re.search(r"/d/([A-Za-z0-9_-]{20,})", value)
        file_id = match.group(1) if match else value
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,}", file_id):
            msg = "Expected a Google Docs URL or a document id."
            raise ValueError(msg)
        session = _session()
        meta = session.get(f"{_DRIVE}/{file_id}", params={"fields": "id,name,mimeType,modifiedTime", "supportsAllDrives": "true"}, timeout=30)
        _check(meta)
        info = meta.json()
        if info["mimeType"] != "application/vnd.google-apps.document":
            msg = f"'{info['name']}' is not a Google Doc ({info['mimeType']})."
            raise ValueError(msg)
        export = session.get(f"{_DRIVE}/{file_id}/export", params={"mimeType": "text/plain"}, timeout=60)
        _check(export)
        text = export.content.decode("utf-8", errors="replace").lstrip("﻿")
        limit = int(self.max_chars)
        self.status = f"{info['name']}: {len(text)} characters"
        return Data(data={"title": info["name"], "modified": info["modifiedTime"], "truncated": len(text) > limit, "text": text[:limit]})
