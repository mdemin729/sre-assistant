#!/usr/bin/env bash
# Asks the deployed agent a question over plain REST (curl + a gcloud access token).
#
#   scripts/ask.sh "What should I check when 5xx spikes?"
#   scripts/ask.sh "And how do I roll back?" SESSION_ID     # continue a session
#   RAW=1 scripts/ask.sh "..."                              # print the raw event stream
#
# The caller identity is whoever `gcloud auth print-access-token` belongs to; that is
# what shows up in audit logs. `user_id` is a free-form label stored on the session.

QUIET=1 source "$(dirname "$0")/env.sh"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

QUESTION="${1:?usage: ask.sh \"question\" [session_id]}"
SESSION_ID="${2:-}"
USER_ID="${USER_ID:-$(gcloud config get-value account 2>/dev/null)}"

AGENT_ID="$(bash "${SCRIPT_DIR}/agent-id.sh")"
BASE="https://${REGION}-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${AGENT_ID}"
TOKEN="$(gcloud auth print-access-token)"

# Create a session first if none was given. `:query` is the non-streaming method; the
# body names the Python method to call on the deployed app (`class_method`) and its
# keyword arguments (`input`).
if [[ -z "${SESSION_ID}" ]]; then
  SESSION_ID="$(
    curl -sS -X POST "${BASE}:query" \
      -H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json" \
      -d "$(python -c 'import json,sys; print(json.dumps({"class_method":"async_create_session","input":{"user_id":sys.argv[1]}}))' "${USER_ID}")" \
    | python -c 'import json,sys; print(json.load(sys.stdin)["output"]["id"])'
  )"
fi
echo ">> agent=${AGENT_ID} user=${USER_ID} session=${SESSION_ID}" >&2

# Build the JSON body with Python so that quotes in the question are escaped correctly.
BODY="$(python -c '
import json, sys
print(json.dumps({"class_method": "async_stream_query",
                  "input": {"user_id": sys.argv[1], "session_id": sys.argv[2], "message": sys.argv[3]}}))
' "${USER_ID}" "${SESSION_ID}" "${QUESTION}")"

# `:streamQuery` returns one JSON event per line: model text, tool calls, tool results.
STREAM="$(curl -sS -X POST "${BASE}:streamQuery?alt=sse" \
  -H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json" -d "${BODY}")"

if [[ -n "${RAW:-}" ]]; then
  echo "${STREAM}"
  exit 0
fi

# Pretty-print: tool calls as one-liners, model text as is.
echo "${STREAM}" | PYTHONIOENCODING=utf-8 python -c '
import json, sys
for line in sys.stdin:
    line = line.strip()
    if line.startswith("data:"):
        line = line[5:].strip()
    if not line:
        continue
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        print(line); continue
    if "error" in event:
        print("ERROR:", json.dumps(event["error"])); continue
    for part in (event.get("content") or {}).get("parts", []):
        if "function_call" in part:
            call = part["function_call"]
            print("[tool call]", call["name"], json.dumps(call.get("args", {})))
        elif "function_response" in part:
            print("[tool result]", part["function_response"]["name"])
        elif part.get("text"):
            print(part["text"])
'
