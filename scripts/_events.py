"""Pretty-prints the event stream returned by the agent (one JSON object per line).

Used by scripts/ask.sh. With VERBOSE=1 also prints tool arguments and results in full.
"""
import json
import os
import sys

verbose = bool(os.environ.get("VERBOSE"))
limit = None if verbose else 160

for line in sys.stdin:
    line = line.strip()
    if line.startswith("data:"):
        line = line[5:].strip()
    if not line:
        continue
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        print(line)
        continue
    if "error" in event:
        print("ERROR:", json.dumps(event["error"]))
        continue
    for part in (event.get("content") or {}).get("parts", []):
        if "function_call" in part:
            call = part["function_call"]
            print("[tool call]", call["name"], json.dumps(call.get("args", {}))[:limit])
        elif "function_response" in part:
            resp = part["function_response"]
            print("[tool result]", resp["name"], json.dumps(resp.get("response", {}))[:limit])
        elif part.get("text"):
            print(part["text"])
