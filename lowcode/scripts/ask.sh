#!/usr/bin/env bash
# Ask a flow from the command line.
#   bash scripts/ask.sh FLOW "question" [session id]
#   TARGET=cloud bash scripts/ask.sh ...   (needs `gcloud run services proxy lowcode --port 7862`)
# FLOW is the endpoint name: data-analyst, repo-guide, research-assistant.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
if [[ "${TARGET:-local}" == "cloud" ]]; then
  source scripts/cloud-env.sh
  LANGFLOW=http://localhost:7862
  LANGFLOW_API_KEY="$(gcloud secrets versions access latest --secret lowcode-api-key --project "${PROJECT}")"
else
  LANGFLOW=http://localhost:7861
fi
BODY="$(python -c 'import json,sys; print(json.dumps({"input_value": sys.argv[1], "input_type": "chat", "output_type": "chat", "session_id": sys.argv[2]}))' "$2" "${3:-cli-$(date +%s)}")"
curl -sS -m 300 -X POST "${LANGFLOW}/api/v1/run/$1" -H "x-api-key: ${LANGFLOW_API_KEY}" -H 'Content-Type: application/json' -d "${BODY}" \
  | python -c '
import json, sys
raw = sys.stdin.read()
try:
    message = json.loads(raw)["outputs"][0]["outputs"][0]["results"]["message"]
except Exception:
    sys.exit("unexpected response: " + raw[:800])
print(message["text"])
for block in message.get("content_blocks") or []:
    for item in block.get("contents", []):
        if item.get("type") == "tool_use":
            print("  [tool]", item.get("name"), str(item.get("tool_input"))[:100], "ERROR: " + str(item["error"]) if item.get("error") else "", file=sys.stderr)
'
