"""List the Google Docs that were shared with the service account of the workbench.

Lets an agent find a document by title before reading it. See google_docs_read.py for
the access model. Works on Cloud Run only. One node per file.
"""

import google.auth
from google.auth.transport.requests import AuthorizedSession
from lfx.custom import Component
from lfx.io import MessageTextInput, Output
from lfx.schema.data import Data

_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
_DRIVE = "https://www.googleapis.com/drive/v3/files"


class GoogleDocsList(Component):
    display_name = "Google Docs: List Shared Documents"
    description = "List the Google Docs shared with the workbench's service account, optionally filtered by words in the title."
    name = "GoogleDocsListServiceAccount"
    icon = "Google"

    inputs = [
        MessageTextInput(
            name="title_contains",
            display_name="Title Contains",
            info="Optional words to look for in the title. Empty: all shared documents.",
            tool_mode=True,
        ),
    ]

    outputs = [Output(display_name="Documents", name="documents", method="list_documents")]

    def list_documents(self) -> Data:
        credentials, _ = google.auth.default(scopes=_SCOPES)
        session = AuthorizedSession(credentials)
        query = "mimeType='application/vnd.google-apps.document' and trashed=false"
        words = str(self.title_contains or "").strip().replace("\\", " ").replace("'", " ")
        if words:
            query += f" and name contains '{words}'"
        response = session.get(
            _DRIVE,
            params={
                "q": query,
                "fields": "files(id,name,modifiedTime,owners(displayName))",
                "pageSize": "50",
                "orderBy": "modifiedTime desc",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            },
            timeout=30,
        )
        if response.status_code >= 400:  # noqa: PLR2004
            msg = f"Google Drive error {response.status_code}: {response.text[:300]}"
            raise ValueError(msg)
        files = [
            {
                "id": f["id"],
                "title": f["name"],
                "modified": f.get("modifiedTime", ""),
                "owner": (f.get("owners") or [{}])[0].get("displayName", ""),
                "url": f"https://docs.google.com/document/d/{f['id']}/edit",
            }
            for f in response.json().get("files", [])
        ]
        self.status = f"{len(files)} documents"
        return Data(data={"documents": files})
