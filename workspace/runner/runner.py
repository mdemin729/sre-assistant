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

The runner and the agent are two users of the machine. The runner's books (which
session belongs to which key, what was spent, the limits) are files the agent cannot
write, and the runner starts and stops the agent through one helper that sudo lets it
run as the agent's user (vm/workspace-agent). Otherwise a request could talk the agent
into resetting its own budget.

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
QUEUE_SECONDS = 30         # how long a request waits for its turn before it is refused
DEFAULT_LIMITS = {"request_usd": 0.5, "daily_usd": 10.0, "timeout_seconds": 600, "parallel": 2}
OPENCODE = ("opencode", "run", "--format", "json")
SESSION = re.compile(r"^ses_[A-Za-z0-9]{1,60}$")   # what OpenCode calls a session
LOST = "Session not found"                         # what OpenCode prints for an id it does not have


class Refused(Exception):
    """A request that is not run; `status` is the HTTP status to answer with."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Runner:
    """Runs the agent for one request at a time per key, and keeps the books."""

    def __init__(self, *, state: Path, workdir: Path | None = None, limits: dict | None = None,
                 command: tuple[str, ...] = OPENCODE, control: tuple[str, ...] | None = None,
                 queue_seconds: float = QUEUE_SECONDS):
        """
        Args:
            state: the folder of the runner's own files.
            workdir: where the agent is started; None when `command` goes there itself.
            command: what starts the agent; `--session <id>` is appended.
            control: the helper that ends the agent's processes when they belong to
                another user: `control kill <process group>` and `control sweep`.
                None: the agent is a child of the same user and is killed directly.
            queue_seconds: how long a request waits for its turn.
        """
        self.state, self.workdir, self.command = Path(state), workdir, tuple(command)
        self.control, self.queue_seconds = control, queue_seconds
        self.limits = {**DEFAULT_LIMITS, **(limits or {})}
        self._running = 0                                    # requests the agent is working on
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
            if session and SESSION.match(session):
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
        # A request waits for its turn only briefly. The caller gives up after a time of
        # its own, and a request that started after that would be paid for and its
        # answer thrown away.
        deadline = time.monotonic() + self.queue_seconds
        if not lock.acquire(timeout=self.queue_seconds):
            raise Refused(503, "the engineer is still working on the previous request of this conversation")
        try:
            if not self._slots.acquire(timeout=max(0.0, deadline - time.monotonic())):
                raise Refused(503, "the engineer is busy with other conversations; try again in a few minutes")
            try:
                return self._answer(key, text)
            finally:
                self._slots.release()
        finally:
            lock.release()

    def _answer(self, key: str, text: str) -> dict:
        # Checked after waiting: the requests before this one may have spent the rest.
        if self.spent_today() >= self.limits["daily_usd"]:
            raise Refused(429, f"today's budget of ${self.limits['daily_usd']:.2f} is spent")
        session = self._read("sessions.json").get(key)
        if session and not SESSION.match(session):
            session = None
        started = time.monotonic()
        with self._books:
            self._running += 1
        try:
            result = self._run(text, session)
            if session and result.pop("lost"):
                # OpenCode says it does not have that session (its data was lost): start
                # anew rather than fail every later message of the thread. Any other
                # error keeps the session: a model that is briefly unavailable must not
                # cost a thread its history.
                log.warning("session of %s cannot be continued, starting a new one", key)
                result = self._run(text, None)
            result.pop("lost", None)
        finally:
            with self._books:
                self._running -= 1
                if self._running == 0 and self.control:
                    # A command the agent started may have left the agent's process
                    # group and outlived it. With nothing being answered, nothing of the
                    # agent's user has a reason to run. Under the lock: the next request
                    # counts itself in only after the sweep, so it is not swept away.
                    subprocess.run([*self.control, "sweep"], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        self._record(key, result["session"], result["cost_usd"])
        log.info(json.dumps({"key": key, "seconds": round(time.monotonic() - started, 1),
                             "cost_usd": result["cost_usd"], "steps": result["steps"],
                             "commands": len(result["commands"]), "stopped": result["stopped"]}))
        return result

    def _stop(self, process: subprocess.Popen) -> None:
        """Ends the agent and what it started in its process group."""
        if process.poll() is not None:
            return
        try:
            if self.control:
                # The agent runs as another user, whom the runner may not signal: the
                # helper, run as that user, kills the group. sudo itself then ends.
                subprocess.run([*self.control, "kill", str(process.pid)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            elif os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except OSError:
            pass

    def _run(self, text: str, session: str | None) -> dict:
        command = [*self.command, *(["--session", session] if session else [])]
        # The text goes to standard input, never onto the command line: it comes from
        # outside and must not be read as an option.
        process = subprocess.Popen(
            command, cwd=self.workdir, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=(os.name == "posix"))          # its own group: see _stop
        stopped: list[str] = []
        timer = threading.Timer(self.limits["timeout_seconds"], lambda: (stopped.append("timeout"), self._stop(process)))
        timer.start()
        lost = False                # OpenCode said it does not know the session
        answer: list[str] = []      # the text of the step being read
        said: list[str] = []        # the last text of any step, for a run that is stopped
        commands: list[str] = []
        cost, steps, error, finished, ended = 0.0, 0, None, False, None
        try:
            try:
                process.stdin.write(text)
                process.stdin.close()
            except OSError:
                pass                                         # it died at once; the exit code says so
            for line in process.stdout:
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        continue
                except ValueError:
                    lost = lost or LOST in line          # errors come as plain text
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
                    ended = part.get("reason")
                    finished = ended == "stop"
                    if cost > self.limits["request_usd"] and not finished:
                        stopped.append("cost")
                        self._stop(process)
                elif kind == "error":
                    error = str(((event.get("error") or {}).get("data") or {}).get("message")
                                or (event.get("error") or {}).get("name") or "error")[:500]
            process.wait()
        finally:
            timer.cancel()
            self._stop(process)
        reason = stopped[0] if stopped else None if finished and not error else "error"
        if reason == "error" and not error:
            error = f"the agent ended without an answer (last step: {ended}, exit code {process.returncode})"
        return {"answer": "\n\n".join(answer if finished else said).strip(), "session": session,
                "cost_usd": round(cost, 6), "steps": steps, "commands": commands,
                "stopped": reason, "error": error if reason == "error" else None,
                "lost": lost and steps == 0}


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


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
    state = Path(os.environ.get("RUNNER_STATE", "/var/lib/workspace-runner"))
    try:
        limits = json.loads((state / "limits.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        limits = {}
    callers = {email.strip() for email in os.environ.get("RUNNER_CALLERS", "").split(",") if email.strip()}
    audience = os.environ.get("RUNNER_AUDIENCE", "workspace-runner")
    if not callers:
        sys.exit("RUNNER_CALLERS is empty: nobody could call the runner")
    # RUNNER_AGENT is the helper that sudo lets this user run as the agent's user.
    helper = tuple(os.environ.get("RUNNER_AGENT", "sudo -n -u agent /usr/local/bin/workspace-agent").split())
    runner = Runner(state=state, limits=limits, command=(*helper, "run"), control=helper)
    port = int(os.environ.get("RUNNER_PORT", "8080"))
    log.info("serving on port %d for %s; limits %s", port, ", ".join(sorted(callers)), runner.limits)
    ThreadingHTTPServer(("0.0.0.0", port), handler(runner, GoogleCallers(audience, callers))).serve_forever()


if __name__ == "__main__":
    main()
