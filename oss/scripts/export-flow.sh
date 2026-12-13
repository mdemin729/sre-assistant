#!/usr/bin/env bash
# Saves the current agent graphs from Langflow to langflow/*.flow.json, so
# that changes made in the visual editor end up in git.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
LANGFLOW="http://localhost:7860"
TOKEN="$(curl -sS -X POST "${LANGFLOW}/api/v1/login" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode "username=${LANGFLOW_SUPERUSER}" \
  --data-urlencode "password=${LANGFLOW_SUPERUSER_PASSWORD}" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
curl -sS -H "Authorization: Bearer ${TOKEN}" "${LANGFLOW}/api/v1/flows/?get_all=true" \
  | PYTHONIOENCODING=utf-8 python -c '
import json, sys
flows = {f.get("endpoint_name"): f for f in json.load(sys.stdin)}
for endpoint in ("sre-assistant", "sre-team"):
    flow = flows[endpoint]
    out = {k: flow[k] for k in ("name", "description", "endpoint_name", "data")}
    with open(f"langflow/{endpoint}.flow.json", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(endpoint, "exported:", len(out["data"]["nodes"]), "nodes,", len(out["data"]["edges"]), "edges")
'
