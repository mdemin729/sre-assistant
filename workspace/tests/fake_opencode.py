"""Stands in for `opencode run --format json` in the runner's tests.

Reads the request from standard input and prints the events OpenCode 1.x prints. The
first word of the request chooses the behaviour: `slow` never finishes, `costly` runs
tool steps for ever, `broken` reports an error after a step, `unavailable` reports one
before any step (a model that is briefly down), anything else is answered at once. The
session `ses_lost` is one OpenCode does not have.
"""

import json
import sys
import time

args = sys.argv[1:]
session = args[args.index("--session") + 1] if "--session" in args else "ses_new"
text = sys.stdin.read()


def emit(kind, **part):
    print(json.dumps({"type": kind, "sessionID": session, "part": part}), flush=True)


if session == "ses_lost":
    print("Error: Session not found", file=sys.stderr, flush=True)   # as OpenCode 1.19.6 says it
    sys.exit(1)
if text.startswith("unavailable"):
    print(json.dumps({"type": "error", "sessionID": session,
                      "error": {"name": "APIError", "data": {"message": "503 try again"}}}), flush=True)
    sys.exit(1)
if text.startswith("broken"):
    emit("step_start")
    emit("step_finish", reason="tool-calls", cost=0.01)
    print(json.dumps({"type": "error", "sessionID": session,
                      "error": {"name": "APIError", "data": {"message": "model said no"}}}), flush=True)
    sys.exit(1)
if text.startswith("slow"):
    emit("step_start")
    emit("text", text="still looking")
    time.sleep(60)
while text.startswith("costly"):
    emit("step_start")
    emit("text", text="one more command")
    emit("tool_use", tool="bash", state={"title": "ls"})
    emit("step_finish", reason="tool-calls", cost=0.2)
    time.sleep(0.05)

emit("step_start")
emit("text", text="let me look")
emit("tool_use", tool="bash", state={"title": "rg TODO"})
emit("step_finish", reason="tool-calls", cost=0.01)
emit("step_start")
emit("text", text=f"answer to: {text} (session {session})")
emit("step_finish", reason="stop", cost=0.02)
