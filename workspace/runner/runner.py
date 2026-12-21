"""The runner: a small HTTP service on the workspace VM that hands requests to the agent.

    POST /v1/sessions/<key>/messages   {"text": "..."}   ->   {"answer": "...", ...}
    GET  /healthz

One key is one conversation: the first request of a key starts an OpenCode session, the
next ones continue it (`opencode run --session <id>`). The Slack bot uses its session id
of a Slack thread as the key, so a thread is one session of the agent. Which OpenCode
session belongs to a key is kept in a file, and OpenCode keeps the sessions themselves
on disk, so both survive a restart of the service and of the machine.

The runner, not OpenCode, enforces the limits of the blueprint: a request is stopped
when it runs too long or its model calls cost too much, and no request starts once the
day's budget is spent. (OpenCode's own step limit cannot be used with Gemini: see
docs/FINDINGS.md.)

Callers prove who they are with a Google ID token (`Authorization: Bearer ...`); only
the service accounts named in RUNNER_CALLERS are served.

Standard library only: it runs with the Python of the VM's image.
"""

import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("runner")

KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
ROUTE = re.compile(r"^/v1/sessions/([^/]+)/messages$")
MAX_TEXT = 20_000          # characters of one request
MAX_COMMANDS = 30          # tool calls reported back
DEFAULT_LIMITS = {"request_usd": 0.5, "daily_usd": 10.0, "timeout_seconds": 600, "parallel": 2}
OPENCODE = ("opencode", "run", "--format", "json")


class Refused(Exception):
    """A request that is not run; `status` is the HTTP status to answer with."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Runner:
    """Runs the agent for one request at a time per key, and keeps the books."""

    def __init__(self, *, state: Path, workdir: Path, limits: dict | None = None,
                 command: tuple[str, ...] = OPENCODE, env: dict | None = None):
        self.state, self.workdir, self.command, self.env = Path(state), Path(workdir), tuple(command), env
        self.limits = {**DEFAULT_LIMITS, **(limits or {})}
        self.state.mkdir(parents=True, exist_ok=True)
        self._books = threading.Lock()                       # guards the two files and _keys
        self._keys: dict[str, threading.Lock] = {}           # one request at a time per key
        self._slots = threading.Semaphore(int(self.limits["parallel"]))

    # -- the two files ------------------------------------------------------------

    def _read(self, name: str) -> dict:
        try:
            return json.loads((self.state / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, name: str, data: dict) -> None:
        temporary = self.state / (name + ".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(self.state / name)                 # never a half-written file

    def spent_today(self) -> float:
        spend = self._read("spend.json")
        return float(spend.get("usd", 0)) if spend.get("date") == _today() else 0.0

    def _record(self, key: str, session: str | None, cost: float) -> None:
        with self._books:
            if session:
                sessions = self._read("sessions.json")
                sessions[key] = session
                self._write("sessions.json", sessions)
            self._write("spend.json", {"date": _today(), "usd": round(self.spent_today() + cost, 6)})

    # -- one request --------------------------------------------------------------

    def ask(self, key: str, text: str) -> dict:
        if not KEY.match(key):
            raise Refused(400, "the session key must be lower-case letters, digits and '-'")
        if not text.strip() or len(text) > MAX_TEXT:
            raise Refused(400, f"the text must have 1 to {MAX_TEXT} characters")
        with self._books:
            lock = self._keys.setdefault(key, threading.Lock())
        with lock, self._slots:
            # Checked after waiting: the requests before this one may have spent the rest.
            if self.spent_today() >= self.limits["daily_usd"]:
                raise Refused(429, f"today's budget of ${self.limits['daily_usd']:.2f} is spent")
            session = self._read("sessions.json").get(key)
            started = time.monotonic()
            result = self._run(text, session)
            if session and result["stopped"] == "error" and result["steps"] == 0:
                # OpenCode no longer has that session (its data was lost): start anew
                # rather than fail every later message of the thread.
                log.warning("session of %s cannot be continued, starting a new one", key)
                result = self._run(text, None)
            self._record(key, result["session"], result["cost_usd"])
            log.info(json.dumps({"key": key, "seconds": round(time.monotonic() - started, 1),
                                 "cost_usd": result["cost_usd"], "steps": result["steps"],
                                 "commands": len(result["commands"]), "stopped": result["stopped"]}))
            return result

    def _run(self, text: str, session: str | None) -> dict:
        command = [*self.command, *(["--session", session] if session else [])]
        # The text goes to standard input, never onto the command line: it comes from
        # outside and must not be read as an option.
        process = subprocess.Popen(
            command, cwd=self.workdir, env=self.env, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=(os.name == "posix"))          # its own group: see _stop
        stopped: list[str] = []
        timer = threading.Timer(self.limits["timeout_seconds"], lambda: (stopped.append("timeout"), _stop(process)))
        timer.start()
        answer: list[str] = []      # the text of the step being read
        said: list[str] = []        # the last text of any step, for a run that is stopped
        commands: list[str] = []
        cost, steps, error, finished = 0.0, 0, None, False
        try:
            try:
                process.stdin.write(text)
                process.stdin.close()
            except OSError:
                pass                                         # it died at once; the exit code says so
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                session = event.get("sessionID") or session
                part = event.get("part") or {}
                kind = event.get("type")
                if kind == "step_start":
                    answer, finished = [], False
                elif kind == "text" and part.get("text"):
                    answer.append(part["text"])
                    said = answer
                elif kind == "tool_use" and len(commands) < MAX_COMMANDS:
                    title = (part.get("state") or {}).get("title") or ""
                    commands.append(f"{part.get('tool', 'tool')}: {title}"[:200])
                elif kind == "step_finish":
                    steps += 1
                    cost += float(part.get("cost") or 0)
                    finished = part.get("reason") == "stop"
                    if cost > self.limits["request_usd"] and not finished:
                        stopped.append("cost")
                        _stop(process)
                elif kind == "error":
                    error = str(((event.get("error") or {}).get("data") or {}).get("message")
                                or (event.get("error") or {}).get("name") or "error")[:500]
            process.wait()
        finally:
            timer.cancel()
            _stop(process)
        reason = stopped[0] if stopped else None if finished and not error else "error"
        if reason == "error" and not error:
            error = f"the agent ended without an answer (exit code {process.returncode})"
        return {"answer": "\n\n".join(answer if finished else said).strip(), "session": session,
                "cost_usd": round(cost, 6), "steps": steps, "commands": commands,
                "stopped": reason, "error": error if reason == "error" else None}


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _stop(process: subprocess.Popen) -> None:
    """Ends the agent and whatever it started (a shell command may still be running)."""
    if process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        pass


# ------------------------------------------------------------------------ who calls

class GoogleCallers:
    """Accepts a Google ID token of one of the named service accounts.

    The token is checked by Google's tokeninfo endpoint, which keeps this file free of a
    JWT library; an accepted token is remembered until it expires.
    """

    URL = "https://oauth2.googleapis.com/tokeninfo?id_token="

    def __init__(self, audience: str, callers: set[str]):
        self.audience, self.callers = audience, callers
        self._known: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def __call__(self, authorization: str) -> str | None:
        """Returns the caller's e-mail, or None when the request is not to be served."""
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        with self._lock:
            expires, email = self._known.get(token, (0.0, ""))
        if expires > time.time():
            return email
        try:
            with urllib.request.urlopen(self.URL + urllib.parse.quote(token), timeout=10) as response:
                claims = json.load(response)
        except (urllib.error.URLError, ValueError, TimeoutError):
            return None
        email = claims.get("email", "")
        if (claims.get("aud") != self.audience or email not in self.callers
                or str(claims.get("email_verified")).lower() != "true"
                or claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com")):
            return None
        with self._lock:
            if len(self._known) > 100:
                self._known.clear()
            self._known[token] = (float(claims.get("exp", 0)), email)
        return email


# ----------------------------------------------------------------------------- HTTP

def handler(runner: Runner, callers) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/healthz":
                self._reply(200, {"ok": True})
            else:
                self._reply(404, {"error": "not found"})

        def do_POST(self) -> None:
            route = ROUTE.match(self.path)
            if not route:
                return self._reply(404, {"error": "not found"})
            if not callers(self.headers.get("Authorization", "")):
                return self._reply(401, {"error": "a Google ID token of an allowed caller is required"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4 * MAX_TEXT:
                    raise Refused(413, "the request body is empty or too large")
                text = json.loads(self.rfile.read(length)).get("text")
                if not isinstance(text, str):
                    raise Refused(400, 'the body must be {"text": "..."}')
                self._reply(200, runner.ask(route.group(1), text))
            except Refused as refused:
                self._reply(refused.status, {"error": str(refused)})
            except ValueError:
                self._reply(400, {"error": "the body must be JSON"})
            except Exception:                                # one bad run must not end the service
                log.exception("request failed")
                self._reply(500, {"error": "the runner failed; see its log"})

        def log_message(self, *args) -> None:               # the runner logs requests itself
            pass

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stdout)
    state = Path(os.environ.get("RUNNER_STATE", Path.home() / "state"))
    try:
        limits = json.loads((state / "limits.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        limits = {}
    callers = {email.strip() for email in os.environ.get("RUNNER_CALLERS", "").split(",") if email.strip()}
    audience = os.environ.get("RUNNER_AUDIENCE", "workspace-runner")
    if not callers:
        sys.exit("RUNNER_CALLERS is empty: nobody could call the runner")
    runner = Runner(state=state, workdir=Path(os.environ.get("RUNNER_WORKDIR", Path.home() / "repos")), limits=limits)
    port = int(os.environ.get("RUNNER_PORT", "8080"))
    log.info("serving on port %d for %s; limits %s", port, ", ".join(sorted(callers)), runner.limits)
    ThreadingHTTPServer(("0.0.0.0", port), handler(runner, GoogleCallers(audience, callers))).serve_forever()


if __name__ == "__main__":
    main()
