#!/usr/bin/env bash
# Asks the SRE assistant flow in Langflow a question over its REST API.
#
#   scripts/ask.sh "What is going on with patient?"
#   scripts/ask.sh "And how do I fix it?" SESSION_ID      # continue a conversation
#   USER_ID=alice@example.com scripts/ask.sh "..."        # label the session with a user
#   FLOW=sre-team scripts/ask.sh "..."                    # the multi-agent graph
#
# Authentication: the API key from .env (LANGFLOW_API_KEY), sent as x-api-key.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

QUESTION="${1:?usage: ask.sh \"question\" [session_id]}"
USER_ID="${USER_ID:-$(whoami)}"
# Langflow has no separate "user id" for a run; by convention here the session id is
# "<user>:<random>", which is also what Langfuse shows as the session.
SESSION_ID="${2:-${USER_ID}:$(openssl rand -hex 4)}"
LANGFLOW_URL="${LANGFLOW_URL:-http://localhost:7860}"

echo ">> session=${SESSION_ID}" >&2
# user_id is forwarded to tracing only (Langfuse metadata "langflow.tracing_user_id").
BODY="$(python -c 'import json,sys; print(json.dumps({"input_value": sys.argv[1], "session_id": sys.argv[2], "user_id": sys.argv[3], "input_type": "chat", "output_type": "chat"}))' "${QUESTION}" "${SESSION_ID}" "${USER_ID}")"

# FLOW is the flow's endpoint name, so no flow id is needed.
curl -sS -X POST "${LANGFLOW_URL}/api/v1/run/${FLOW:-sre-assistant}?stream=false" \
  -H "x-api-key: ${LANGFLOW_API_KEY}" -H 'Content-Type: application/json' -d "${BODY}" \
  | PYTHONIOENCODING=utf-8 python -c '
import json, sys
raw = sys.stdin.read()
try:
    message = json.loads(raw)["outputs"][0]["outputs"][0]["results"]["message"]
    text = message["text"]
    # Cut out the answers of sub-agents, which Langflow appends to the final message
    # (see final_text() in web/main.py).
    for block in message.get("content_blocks") or []:
        for item in block.get("contents") or []:
            content = (item.get("output") or {}).get("content") if isinstance(item.get("output"), dict) else None
            if item.get("type") == "tool_use" and isinstance(content, str) and len(content) > 20:
                text = text.replace(content, "", 1)
    print(text.strip())
except Exception:
    print(raw[:2000])
'
