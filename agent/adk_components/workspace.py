"""workspace_engineer: a tool that hands a request to the coding agent in the workspace VM.

The workspace (workspace/README.md) is a virtual machine with clones of the team's
repositories, the team's skills and a coding agent (OpenCode with a Gemini model) that
can run commands there. Its runner takes requests over HTTP; this tool is the caller.

    coordinator(specialists=[...], tools=[workspace_engineer("http://10.128.0.2:8080")])

One conversation of the calling agent is one session of the engineer: the tool sends
the id of the ADK session it is called in as the key, so the engineer remembers what was
asked earlier in the same Slack thread. That is why the tool belongs on the outermost
agent: an agent called through AgentTool runs in a session of its own, new every time.

The caller proves who it is with a Google ID token of its own service account (on Cloud
Run and on a VM the metadata server issues one; a developer's own login cannot, so the
tool is for deployed agents).
"""

import asyncio
import logging
import re
from collections.abc import Callable

import httpx
from google.adk.tools import ToolContext

log = logging.getLogger("adk_components.workspace")

INSTRUCTION = """\
You also have the tool `ask_engineer`: a support engineer who works on a machine with
clones of the team's repositories and can run commands there (search, git history,
scripts). Use it for a task that needs work rather than a lookup: investigating why
something behaves as it does, checking something by running it, a task with several
steps. It takes up to ten minutes and costs more than a specialist, so do not use it for
what a specialist answers. Send a complete request: the engineer sees only what you
send, but remembers the earlier requests of this conversation."""

CONNECT_SECONDS = 10

STOPPED = {
    "timeout": "The engineer was stopped because the request took too long; the answer may be incomplete.",
    "cost": "The engineer was stopped because the request reached its cost limit; the answer may be incomplete.",
}


def _identity(audience: str) -> str:
    """An ID token of the service account this process runs as."""
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    return id_token.fetch_id_token(Request(), audience)


def session_key(session_id: str) -> str:
    """The runner accepts lower-case letters, digits and '-', 80 characters at most."""
    return re.sub(r"[^a-z0-9-]+", "-", session_id.lower()).strip("-")[:80] or "session"


def workspace_engineer(
    url: str,
    *,
    audience: str = "workspace-runner",
    timeout: float = 660,
    identity: Callable[[str], str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Callable:
    """Creates the `ask_engineer` tool.

    Args:
        url: where the runner listens, e.g. "http://10.128.0.2:8080".
        audience: what the ID token is issued for; the runner accepts only its own.
        timeout: seconds to wait for an answer; a little more than the runner's own limit.
        identity: returns the ID token for an audience; the service account's by default.
        transport: for tests, in place of the network.
    """
    base = url.rstrip("/")
    token_for = identity or _identity

    async def ask_engineer(request: str, tool_context: ToolContext) -> dict:
        """Hands a task to the support engineer, who works in the team's repositories and can run commands.

        Args:
            request: the complete task in plain words, with every detail the engineer needs.

        Returns:
            `answer`: what the engineer found; `commands`: what was run to find it;
            `note` when the work was cut short; `error` when there is no answer.
        """
        key = session_key(tool_context.session.id)
        try:
            # Fetching the token is a blocking network call; keep the event loop free.
            token = await asyncio.to_thread(token_for, audience)
            # The long wait is for the answer only. A stopped VM does not refuse a
            # connection, it never answers: without a short limit of its own, connecting
            # would hang for as long as an answer may take.
            limits = httpx.Timeout(timeout, connect=CONNECT_SECONDS)
            async with httpx.AsyncClient(timeout=limits, transport=transport) as client:
                response = await client.post(f"{base}/v1/sessions/{key}/messages", json={"text": request},
                                             headers={"Authorization": f"Bearer {token}"})
            body = response.json()
        except Exception as exc:    # the model gets a sentence, not a stack trace
            log.warning("workspace request failed: %s", exc)
            return {"error": f"The engineer could not be reached: {type(exc).__name__}."}
        if response.status_code != 200:
            log.warning("workspace answered %s: %s", response.status_code, body.get("error"))
            return {"error": f"The engineer did not take the request: {body.get('error', response.status_code)}"}
        log.info("engineer answered %s: %s step(s), $%s, stopped=%s", key, body.get("steps"),
                 body.get("cost_usd"), body.get("stopped"))
        if body.get("stopped") == "error":
            return {"error": f"The engineer failed: {body.get('error')}", "answer": body.get("answer", "")}
        result = {"answer": body.get("answer", ""), "commands": body.get("commands", [])}
        if body.get("stopped"):
            result["note"] = STOPPED.get(body["stopped"], "The engineer was stopped early.")
        return result

    return ask_engineer
