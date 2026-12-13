"""Web chat backend: one HTML page plus a thin proxy to the agent in Agent Runtime.

    browser --(ID token, checked by Cloud Run)--> this service --(its own service
    account, Agent Platform SDK)--> agent

Endpoints:
    GET  /          the chat page (static/index.html)
    GET  /api/me    who the backend thinks the caller is
    POST /api/chat  {"message": "...", "session_id": "..." (optional)}
                    -> a stream of JSON lines: session, tool_call, tool_result, text, error

The server keeps no state: the conversation lives in Agent Platform Sessions, the page
only remembers the session id.

Only the Python standard library and the Agent Platform SDK are used. `http.server` is
a simple blocking server (one thread per request), roughly a servlet container without
the container; fine for a demo with a handful of users.
"""

import asyncio
import base64
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agentplatform

PROJECT = os.environ["GOOGLE_CLOUD_PROJECT"]
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
# Full resource name: projects/<p>/locations/<l>/reasoningEngines/<id>
AGENT_RESOURCE = os.environ["AGENT_RESOURCE"]
# Used when there is no ID token on the request, i.e. when running on a laptop.
DEV_USER = os.environ.get("DEV_USER", "local-dev@example.com")

INDEX_HTML = (Path(__file__).parent / "static" / "index.html").read_bytes()

client = agentplatform.Client(project=PROJECT, location=LOCATION)
# get() returns a proxy object whose methods (async_create_session, async_stream_query)
# are generated from what the deployed agent declares. Needs reasoningEngines.get.
agent = client.runtimes.get(name=AGENT_RESOURCE)


def log(severity: str, message: str, **fields) -> None:
    """One JSON object per line on stdout: Cloud Logging parses it into jsonPayload."""
    print(json.dumps({"severity": severity, "message": message, **fields}), flush=True)


def caller_email(headers) -> str:
    """Returns the email of the authenticated caller.

    The service is private, so Cloud Run itself verifies the caller's Google ID token
    (and the roles/run.invoker permission) before the request reaches this code. Cloud
    Run offers no ready-made "user email" header, but it passes the token on, so the
    email is read from the token's payload. The signature is NOT re-checked here: that
    is safe only because nothing can reach the container without passing Cloud Run's
    check first.
    """
    token = headers.get("X-Serverless-Authorization") or headers.get("Authorization") or ""
    parts = token.removeprefix("Bearer ").split(".")
    if len(parts) != 3:
        return DEV_USER
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)  # restore base64 padding
        return json.loads(base64.urlsafe_b64decode(payload)).get("email") or DEV_USER
    except ValueError:
        return DEV_USER


async def chat(user: str, session_id: str | None, message: str, emit) -> None:
    """Sends one message to the agent and emits simplified events as they arrive."""
    if not session_id:
        # The user id is stored on the session; it is what the console shows in the
        # Sessions list and what ties traces to a person.
        session = await agent.async_create_session(user_id=user)
        session_id = session["id"]
    emit({"type": "session", "session_id": session_id, "user": user})

    async for event in agent.async_stream_query(user_id=user, session_id=session_id, message=message):
        for part in (event.get("content") or {}).get("parts", []):
            if "function_call" in part:
                emit({"type": "tool_call", "name": part["function_call"]["name"]})
            elif "function_response" in part:
                emit({"type": "tool_result", "name": part["function_response"]["name"]})
            elif part.get("text"):
                emit({"type": "text", "text": part["text"]})


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # connection closes after each response: simplest way to stream

    def do_GET(self):
        if self.path == "/":
            self._send(200, "text/html; charset=utf-8", INDEX_HTML)
        elif self.path == "/api/me":
            self._send(200, "application/json", json.dumps({"user": caller_email(self.headers)}).encode())
        else:
            self._send(404, "text/plain", b"not found")

    def do_POST(self):
        if self.path != "/api/chat":
            self._send(404, "text/plain", b"not found")
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            message = str(body["message"]).strip()
            session_id = body.get("session_id") or None
        except (ValueError, KeyError):
            self._send(400, "text/plain", b"expected JSON with a 'message' field")
            return
        if not message:
            self._send(400, "text/plain", b"empty message")
            return

        user = caller_email(self.headers)
        log("INFO", "chat request", user=user, session_id=session_id)

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def emit(event: dict) -> None:
            self.wfile.write((json.dumps(event) + "\n").encode())
            self.wfile.flush()

        try:
            # Each request thread runs its own short-lived event loop for the SDK's
            # async methods.
            asyncio.run(chat(user, session_id, message, emit))
        except Exception as e:
            log("ERROR", "chat failed", user=user, session_id=session_id, error=str(e))
            try:
                emit({"type": "error", "text": str(e)})
            except OSError:
                pass  # the browser went away

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass  # Cloud Run already writes a request log entry for every request


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    log("INFO", "web chat started", port=port, agent=AGENT_RESOURCE)
    try:
        ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
