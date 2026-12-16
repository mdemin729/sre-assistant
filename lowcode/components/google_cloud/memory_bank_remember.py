"""Save a fact to Agent Platform Memory Bank (long-term memory shared between sessions).

Memory Bank is normally used from ADK agents, but it is a plain REST API of an Agent
Platform instance, so any application can call it. Authentication: Application Default
Credentials. The instance is created by scripts/20-create-memory-bank.sh and its
resource name arrives in the MEMORY_BANK environment variable.

Memories are grouped by a scope (a small key/value map). This node uses one key,
`space`: everybody who uses the same space shares the memories. Memory Bank itself
merges a new fact with similar existing ones (consolidation).

One node per file: see bigquery_query.py.
"""

import os
import time

import google.auth
from google.auth.transport.requests import AuthorizedSession
from lfx.custom import Component
from lfx.io import MessageTextInput, Output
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


class MemoryBankRemember(Component):
    display_name = "Memory Bank: Remember"
    description = "Save a fact worth keeping for future conversations to long-term memory (Google Cloud Memory Bank)."
    name = "MemoryBankRemember"
    icon = "Google"

    inputs = [
        MessageTextInput(
            name="fact",
            display_name="Fact",
            info="One self-contained sentence: a preference, a decision, a definition, a finding.",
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
    ]

    outputs = [Output(display_name="Result", name="result", method="remember")]

    def remember(self) -> Data:
        fact = str(self.fact).strip()
        if not fact:
            msg = "The fact is empty."
            raise ValueError(msg)
        space = str(self.space or "team").strip() or "team"
        operation = _call(
            "POST",
            "{bank}/memories:generate",
            {"directMemoriesSource": {"directMemories": [{"fact": fact}]}, "scope": {"space": space}},
        )
        # generate is a long-running operation: poll it briefly so the flow can report the outcome.
        for _ in range(15):
            if operation.get("done"):
                break
            time.sleep(2)
            operation = _call("GET", operation["name"])
        actions = [m.get("action", "") for m in operation.get("response", {}).get("generatedMemories", [])]
        self.status = ", ".join(actions) or "accepted"
        return Data(data={"saved": fact, "space": space, "outcome": actions or ["accepted, still processing"]})
