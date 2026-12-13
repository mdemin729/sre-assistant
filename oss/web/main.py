"""End-user web chat for the open-source variant: one HTML page and a thin proxy to
the Langflow API. Standard library only.

    browser --> this service --(x-api-key)--> Langflow /api/v1/run/<flow>

Why a separate chat instead of the Langflow Playground: the Playground needs a
Langflow login, i.e. the right to edit agents. End users should only talk to them.

Who the user is
---------------
1. If a reverse proxy that does authentication (e.g. oauth2-proxy) sits in front, it
   passes the verified e-mail in the X-Forwarded-Email header: that value wins.
2. Otherwise the name typed on the page is used. That is a stub for the demo: nobody
   checks it.
The user id is sent to Langflow as `user_id` (it appears in Langfuse trace metadata as
`langflow.tracing_user_id`) and is the prefix of the session id ("alice:3f9c..."),
which is what Langfuse groups conversations by.
"""

import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LANGFLOW_URL = os.environ.get("LANGFLOW_URL", "http://langflow:7860")
LANGFLOW_API_KEY = os.environ["LANGFLOW_API_KEY"]
# Flows the page may call: endpoint name -> label shown in the page.
FLOWS = {"sre-assistant": "Single agent", "sre-team": "Team (coordinator + 2 specialists)"}

INDEX_HTML = (Path(__file__).parent / "index.html").read_bytes()


def log(severity: str, message: str, **fields) -> None:
    """One JSON object per line on stdout; Alloy ships it to Loki."""
    print(json.dumps({"severity": severity, "message": message, **fields}), flush=True)


def user_of(headers, claimed: str) -> str:
    verified = headers.get("X-Forwarded-Email")
    if verified:
        return verified
    claimed = re.sub(r"[^A-Za-z0-9@._-]", "", claimed or "")[:64]
    return claimed or "anonymous"


def final_text(message: dict) -> str:
    """Returns the answer of the top-level agent only.

    Langflow 1.14 appends the streamed answers of agents used as tools (sub-agents) to
    the calling agent's message, so a multi-agent run returns "specialist 1 answer +
    specialist 2 answer + final answer" as one string. The same message also lists
    every tool call with its output, so the specialists' answers can be cut out again.
    """
    text = message.get("text") or ""
    for block in message.get("content_blocks") or []:
        for item in block.get("contents") or []:
            output = item.get("output")
            content = output.get("content") if isinstance(output, dict) else None
            if item.get("type") == "tool_use" and isinstance(content, str) and len(content) > 20:
                text = text.replace(content, "", 1)
    return text.strip()


def ask_langflow(flow: str, user: str, session_id: str, message: str) -> str:
    body = json.dumps(
        {
            "input_value": message,
            "session_id": session_id,
            "user_id": user,
            "input_type": "chat",
            "output_type": "chat",
        }
    ).encode()
    request = urllib.request.Request(
        f"{LANGFLOW_URL}/api/v1/run/{flow}?stream=false",
        data=body,
        headers={"x-api-key": LANGFLOW_API_KEY, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.load(response)
    return final_text(result["outputs"][0]["outputs"][0]["results"]["message"])


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self._send(200, "text/html; charset=utf-8", INDEX_HTML)
        elif self.path == "/api/config":
            verified = self.headers.get("X-Forwarded-Email")
            self._json(200, {"flows": FLOWS, "verified_user": verified})
        elif self.path == "/health":
            self._json(200, {"status": "ok"})
        else:
            self._send(404, "text/plain", b"not found")

    def do_POST(self):
        if self.path != "/api/chat":
            self._send(404, "text/plain", b"not found")
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            message = str(body["message"]).strip()
            flow = body.get("flow") or "sre-assistant"
        except (ValueError, KeyError):
            self._json(400, {"error": "expected JSON with a 'message' field"})
            return
        if not message or flow not in FLOWS:
            self._json(400, {"error": "empty message or unknown flow"})
            return

        user = user_of(self.headers, body.get("user", ""))
        session_id = body.get("session_id") or ""
        # A session belongs to the user in its prefix; anything else starts a new one.
        if not session_id.startswith(user + ":"):
            session_id = f"{user}:{secrets.token_hex(4)}"

        log("INFO", "chat request", user=user, session_id=session_id, flow=flow)
        try:
            text = ask_langflow(flow, user, session_id, message)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            log("ERROR", "langflow error", user=user, session_id=session_id, status=e.code, detail=detail)
            self._json(502, {"error": f"Agent runtime returned {e.code}: {detail}", "session_id": session_id})
            return
        except Exception as e:  # network errors, timeouts, unexpected response shape
            log("ERROR", "chat failed", user=user, session_id=session_id, error=str(e))
            self._json(502, {"error": str(e), "session_id": session_id})
            return
        self._json(200, {"text": text, "session_id": session_id, "user": user})

    def _json(self, status: int, obj: dict) -> None:
        self._send(status, "application/json", json.dumps(obj).encode())

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass  # our own JSON log lines are enough


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    log("INFO", "web chat started", port=port, langflow=LANGFLOW_URL)
    try:
        ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
