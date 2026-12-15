#!/usr/bin/env bash
# One-time configuration of the running stack. Idempotent; run after `docker compose up -d`.
#
#   1. Grafana:  a Viewer account for the agent, the dashboard, one alert rule
#   2. Langflow: register the two MCP servers and import the agent graphs
#   3. Langfuse: define the price of the model, so traces show cost in USD
#
# Everything here could also be clicked in the UIs; the script exists so that the
# proof of concept can be rebuilt from an empty machine.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

LANGFLOW="http://localhost:7860"
LANGFUSE="http://localhost:3000"
GRAFANA="http://localhost:3001"
LITELLM="http://localhost:4000"

wait_for() {  # wait_for NAME URL
  echo -n ">> waiting for $1 "
  for _ in $(seq 1 120); do
    if curl -sf -m 5 -o /dev/null "$2"; then echo "ok"; return 0; fi
    echo -n "."; sleep 4
  done
  echo " timed out" >&2; return 1
}

wait_for Grafana  "${GRAFANA}/api/health"
wait_for LiteLLM  "${LITELLM}/health/liveliness"
wait_for Langfuse "${LANGFUSE}/api/public/health"
wait_for Langflow "${LANGFLOW}/health"

# ---------- 1. Grafana ----------
GF=(-u "admin:${GRAFANA_ADMIN_PASSWORD}" -H 'Content-Type: application/json')

# The agent's MCP server logs in as this account. Viewer = can query datasources and
# read dashboards, cannot change anything.
if curl -sf "${GF[@]}" "${GRAFANA}/api/users/lookup?loginOrEmail=sre-agent" >/dev/null; then
  echo ">> Grafana user sre-agent already exists"
else
  USER_ID="$(curl -sSf "${GF[@]}" -X POST "${GRAFANA}/api/admin/users" \
    -d "{\"name\": \"SRE agent\", \"login\": \"sre-agent\", \"password\": \"${GRAFANA_AGENT_PASSWORD}\", \"OrgId\": 1}" \
    | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
  curl -sSf "${GF[@]}" -X PATCH "${GRAFANA}/api/org/users/${USER_ID}" -d '{"role": "Viewer"}' >/dev/null
  echo ">> Grafana user sre-agent created (Viewer)"
fi

python -c 'import json; print(json.dumps({"dashboard": json.load(open("grafana/dashboard.json", encoding="utf-8")), "overwrite": True}))' \
  | curl -sSf "${GF[@]}" -X POST "${GRAFANA}/api/dashboards/db" --data-binary @- >/dev/null
echo ">> Grafana dashboard created"

# Alert rule: more than 20% of patient requests fail for one minute.
curl -sf "${GF[@]}" "${GRAFANA}/api/folders/sre" >/dev/null \
  || curl -sSf "${GF[@]}" -X POST "${GRAFANA}/api/folders" -d '{"uid": "sre", "title": "SRE"}' >/dev/null
if curl -sf "${GF[@]}" "${GRAFANA}/api/v1/provisioning/alert-rules/patient-error-ratio" >/dev/null; then
  echo ">> Grafana alert rule already exists"
else
  # X-Disable-Provenance keeps the rule editable in the Grafana UI.
  curl -sSf "${GF[@]}" -H 'X-Disable-Provenance: true' -X POST \
    "${GRAFANA}/api/v1/provisioning/alert-rules" --data-binary @grafana/alert-rule.json >/dev/null
  echo ">> Grafana alert rule created"
fi

# ---------- 2. Langflow ----------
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

# ---------- 3. Langfuse: model price (USD per token; Gemini 3.5 Flash-Lite list price) ----------
LF_AUTH="${LANGFUSE_INIT_PROJECT_PUBLIC_KEY}:${LANGFUSE_INIT_PROJECT_SECRET_KEY}"
# The list is paginated and Langfuse ships hundreds of built-in models, so walk all pages.
lf_model_exists() {
  local page=1 out
  while :; do
    out=$(curl -sS -u "${LF_AUTH}" "${LANGFUSE}/api/public/models?limit=100&page=${page}" \
      | python -c 'import json,sys; d=json.load(sys.stdin); print("found" if any(m["modelName"]=="sre-default" for m in d["data"]) else ("more" if d["meta"]["page"]<d["meta"]["totalPages"] else "none"))')
    case "${out}" in found) return 0 ;; more) page=$((page+1)) ;; *) return 1 ;; esac
  done
}
if lf_model_exists; then
  echo ">> Langfuse model price already defined"
else
  curl -sSf -u "${LF_AUTH}" -X POST "${LANGFUSE}/api/public/models" -H 'Content-Type: application/json' \
    -d '{"modelName":"sre-default","matchPattern":"(?i)^(sre-default|gemini-3\\.5-flash-lite)$","unit":"TOKENS","inputPrice":0.0000003,"outputPrice":0.0000025}' >/dev/null
  echo ">> Langfuse model price defined"
fi

cat <<INFO

Open (passwords are in oss/.env under the names given):
  Chat      http://localhost:8090                        no login (type a user name)
  Langflow  ${LANGFLOW}                        ${LANGFLOW_SUPERUSER} / LANGFLOW_SUPERUSER_PASSWORD
  Langfuse  ${LANGFUSE}                        ${LANGFUSE_INIT_USER_EMAIL} / LANGFUSE_INIT_USER_PASSWORD
  Grafana   ${GRAFANA}/d/sre-assistant         admin / GRAFANA_ADMIN_PASSWORD
  LiteLLM   ${LITELLM}/ui                      admin / LITELLM_UI_PASSWORD
INFO
