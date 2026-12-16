"""Search Agent Platform Memory Bank for facts saved in earlier conversations.

See memory_bank_remember.py for the background. One node per file.
"""

import os

import google.auth
from google.auth.transport.requests import AuthorizedSession
from lfx.custom import Component
from lfx.io import IntInput, MessageTextInput, Output
from lfx.schema.data import Data


def _call(method: str, path: str, body: dict | None = None) -> dict:
    bank = os.environ.get("MEMORY_BANK", "")
    if not bank:
        msg = "MEMORY_BANK is not set. Run scripts/20-create-memory-bank.sh and restart Langflow."
        raise ValueError(msg)
    location = bank.split("/locations/")[1].split("/")[0]
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    session = AuthorizedSession(credentials)
    url = f"https://{location}-aiplatform.googleapis.com/v1beta1/{path.replace('{bank}', bank)}"
    headers = {"x-goog-user-project": os.environ.get("GOOGLE_CLOUD_PROJECT", "")}
    response = session.request(method, url, json=body, headers=headers, timeout=60)
    if response.status_code >= 400:  # noqa: PLR2004
        msg = f"Memory Bank error {response.status_code}: {response.text[:300]}"
        raise ValueError(msg)
    return response.json()


class MemoryBankRecall(Component):
    display_name = "Memory Bank: Recall"
    description = "Search long-term memory (Google Cloud Memory Bank) for facts saved in earlier conversations."
    name = "MemoryBankRecall"
    icon = "Google"

    inputs = [
        MessageTextInput(
            name="query",
            display_name="What to look for",
            info="A topic or question. The most similar saved facts are returned.",
            required=True,
            tool_mode=True,
        ),
        MessageTextInput(
            name="space",
            display_name="Memory Space",
            info="Who shares these memories. Flows with the same space see the same memories.",
            value="team",
            advanced=True,
        ),
        IntInput(name="top_k", display_name="Max Facts", value=5, advanced=True),
    ]

    outputs = [Output(display_name="Memories", name="memories", method="recall")]

    def recall(self) -> Data:
        space = str(self.space or "team").strip() or "team"
        body = {
            "scope": {"space": space},
            "similaritySearchParams": {"searchQuery": str(self.query).strip(), "topK": int(self.top_k)},
        }
        found = _call("POST", "{bank}/memories:retrieve", body).get("retrievedMemories", [])
        facts = [{"fact": m["memory"]["fact"], "saved_at": m["memory"].get("updateTime", "")} for m in found]
        self.status = f"{len(facts)} facts"
        return Data(data={"space": space, "memories": facts})
