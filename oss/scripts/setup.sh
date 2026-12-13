#!/usr/bin/env bash
# One-time configuration of the running stack. Idempotent; run after `docker compose up -d`.
#
#   1. Langflow: register the two MCP servers and import the agent flow
#   2. Langfuse: define the price of the model, so traces show cost in USD
#   3. Grafana:  create the dashboard
#
# Everything here could also be clicked in the three UIs; the script exists so that
# the proof of concept can be rebuilt from an empty machine.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

LANGFLOW="http://localhost:7860"
LANGFUSE="http://localhost:3000"
GRAFANA="http://localhost:3001"

wait_for() {  # wait_for NAME URL
  echo -n ">> waiting for $1 "
  for _ in $(seq 1 90); do
    if curl -sf -m 5 -o /dev/null "$2"; then echo "ok"; return 0; fi
    echo -n "."; sleep 4
  done
  echo " timed out" >&2; return 1
}

wait_for Langflow "${LANGFLOW}/health"
wait_for Langfuse "${LANGFUSE}/api/public/health"
wait_for Grafana  "${GRAFANA}/api/health"

# ---------- 1. Langflow ----------
TOKEN="$(curl -sS -X POST "${LANGFLOW}/api/v1/login" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode "username=${LANGFLOW_SUPERUSER}" \
  --data-urlencode "password=${LANGFLOW_SUPERUSER_PASSWORD}" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
AUTH=(-H "Authorization: Bearer ${TOKEN}" -H 'Content-Type: application/json')

register_mcp() {  # register_mcp NAME URL
  if curl -sf "${AUTH[@]}" "${LANGFLOW}/api/v2/mcp/servers/$1" >/dev/null; then
    echo ">> MCP server $1 already registered"
  else
    curl -sSf -X POST "${AUTH[@]}" "${LANGFLOW}/api/v2/mcp/servers/$1" -d "{\"url\": \"$2\"}" >/dev/null
    echo ">> MCP server $1 registered ($2)"
  fi
}
register_mcp sre-tools http://sre-tools:8000/mcp
register_mcp grafana   http://mcp-grafana:8000/mcp

# Two graphs: a single agent, and a coordinator with two specialist agents.
EXISTING="$(curl -sS "${AUTH[@]}" "${LANGFLOW}/api/v1/flows/?get_all=true" \
  | python -c 'import json,sys; print(" ".join(f.get("endpoint_name") or "" for f in json.load(sys.stdin)))')"
for flow in sre-assistant sre-team; do
  if [[ " ${EXISTING} " == *" ${flow} "* ]]; then
    echo ">> flow ${flow} already exists (edit it in the UI; export with scripts/export-flow.sh)"
  else
    curl -sSf -X POST "${AUTH[@]}" "${LANGFLOW}/api/v1/flows/" --data-binary "@langflow/${flow}.flow.json" >/dev/null
    echo ">> flow ${flow} imported"
  fi
done

# ---------- 2. Langfuse: model price (USD per token; Gemini 3.5 Flash-Lite list price) ----------
LF_AUTH="${LANGFUSE_INIT_PROJECT_PUBLIC_KEY}:${LANGFUSE_INIT_PROJECT_SECRET_KEY}"
if curl -sS -u "${LF_AUTH}" "${LANGFUSE}/api/public/models?limit=100" \
   | python -c 'import json,sys; sys.exit(0 if any(m["modelName"]=="sre-default" for m in json.load(sys.stdin)["data"]) else 1)'; then
  echo ">> Langfuse model price already defined"
else
  curl -sSf -u "${LF_AUTH}" -X POST "${LANGFUSE}/api/public/models" -H 'Content-Type: application/json' \
    -d '{"modelName":"sre-default","matchPattern":"(?i)^(sre-default|gemini-3\\.5-flash-lite)$","unit":"TOKENS","inputPrice":0.0000003,"outputPrice":0.0000025}' >/dev/null
  echo ">> Langfuse model price defined"
fi

# ---------- 3. Grafana dashboard ----------
# admin/admin is the built-in login of the grafana/otel-lgtm development image.
python -c 'import json; print(json.dumps({"dashboard": json.load(open("grafana/dashboard.json", encoding="utf-8")), "overwrite": True}))' \
  | curl -sSf -u admin:admin -X POST "${GRAFANA}/api/dashboards/db" -H 'Content-Type: application/json' --data-binary @- >/dev/null
echo ">> Grafana dashboard created"

cat <<INFO

Open:
  Langflow  ${LANGFLOW}   user ${LANGFLOW_SUPERUSER}, password: LANGFLOW_SUPERUSER_PASSWORD in oss/.env
  Langfuse  ${LANGFUSE}   user ${LANGFUSE_INIT_USER_EMAIL}, password: LANGFUSE_INIT_USER_PASSWORD in oss/.env
  Grafana   ${GRAFANA}/d/sre-assistant   (admin / admin)
INFO
