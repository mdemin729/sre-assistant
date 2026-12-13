"""The "patient": a tiny HTTP service that exists only to produce real logs and metrics.

Endpoints:
    GET  /ok                              -> 200
    GET  /slow                            -> 200 after 1-2 s (slow by design)
    GET  /error                           -> 500 (always; a small steady background of errors)
    GET  /fault                           -> current fault mode
    POST /fault?mode=errors|latency|off   -> switch fault injection

Fault modes affect /ok and /slow:
    errors  -> ~80% of requests fail with 500
    latency -> every request takes 2-4 s longer

Only the Python standard library is used: no web framework, no dependencies.

The fault mode is kept in memory. That is enough because the service is deployed with
max-instances=1; it resets to FAULT_MODE (default "off") when the instance restarts.
"""

import json
import os
import random
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

FAULT_MODES = ("off", "errors", "latency")
PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "")

# Module-level mutable state, shared by all request threads (a plain string swap is atomic).
fault_mode = os.environ.get("FAULT_MODE", "off")


def log(severity: str, message: str, trace_header: str = "", **fields) -> None:
    """Writes one structured log entry.

    Cloud Run captures stdout. If a line is a JSON object, Cloud Logging parses it:
    `severity` and `message` become the entry's severity and text, everything else
    lands in `jsonPayload` and can be filtered on (e.g. jsonPayload.latency_ms>1000).
    """
    entry = {"severity": severity, "message": message, **fields}
    # Links the entry to the request's trace, so logs are grouped per request in the console.
    if trace_header and PROJECT:
        trace_id = trace_header.split("/")[0]
        entry["logging.googleapis.com/trace"] = f"projects/{PROJECT}/traces/{trace_id}"
    print(json.dumps(entry), flush=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def _handle(self) -> None:
        global fault_mode
        started = time.monotonic()
        url = urlparse(self.path)
        path = url.path
        trace = self.headers.get("X-Cloud-Trace-Context", "")
        mode = fault_mode  # snapshot, so one request sees one consistent mode

        status, body = 200, {"status": "ok"}
        error = None

        if path == "/fault":
            if self.command == "POST":
                new_mode = parse_qs(url.query).get("mode", [""])[0]
                if new_mode not in FAULT_MODES:
                    status, body = 400, {"error": f"mode must be one of {FAULT_MODES}"}
                else:
                    fault_mode = new_mode
                    # A WARNING so that the switch stands out when reading the logs.
                    log("WARNING", "fault mode changed", trace, mode=new_mode, previous_mode=mode)
            if status == 200:
                body = {"fault_mode": fault_mode}

        elif path in ("/ok", "/slow"):
            if path == "/slow":
                time.sleep(random.uniform(1.0, 2.0))
            if mode == "latency":
                time.sleep(random.uniform(2.0, 4.0))
            if mode == "errors" and random.random() < 0.8:
                status, error = 500, "injected failure: downstream dependency unavailable"

        elif path == "/error":
            status, error = 500, "simulated failure of the /error endpoint"

        elif path == "/":
            body = {"service": "patient", "fault_mode": fault_mode}

        else:
            status, body = 404, {"error": "not found"}

        if error:
            body = {"error": error}

        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

        latency_ms = round((time.monotonic() - started) * 1000)
        log(
            "ERROR" if status >= 500 else "INFO",
            error or f"{self.command} {path} -> {status}",
            trace,
            method=self.command,
            path=path,
            status=status,
            latency_ms=latency_ms,
            fault_mode=mode,
        )

    def log_message(self, format, *args) -> None:
        # Silence the default plain-text access log: we write our own JSON lines.
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))  # Cloud Run tells the container which port to use
    log("INFO", "patient started", port=port, fault_mode=fault_mode)
    try:
        ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
