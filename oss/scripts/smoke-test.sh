#!/usr/bin/env bash
# End-to-end check of the running stack (about 4 minutes). Run after scripts/setup.sh.
# It injects a fault, lets both agent graphs investigate, records the conclusion, and
# then verifies that every UI's backend actually received its data.
#
# Exit code 0 = all checks passed.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
export PYTHONIOENCODING=utf-8

RUN="smoke$(openssl rand -hex 2)"
FAILED=0
check() {  # check "description" command...
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  PASS  ${name}"; else echo "  FAIL  ${name}"; FAILED=$((FAILED + 1)); fi
}
has() { grep -qiE "$2" <<<"$1"; }
GF=(-u "admin:${GRAFANA_ADMIN_PASSWORD}")
LF_AUTH="${LANGFUSE_INIT_PROJECT_PUBLIC_KEY}:${LANGFUSE_INIT_PROJECT_SECRET_KEY}"

echo "== services"
check "Langflow is up"  curl -sf -m 10 http://localhost:7860/health
check "Langfuse is up"  curl -sf -m 10 http://localhost:3000/api/public/health
check "Grafana is up"   curl -sf -m 10 http://localhost:3001/api/health
check "LiteLLM is up"   curl -sf -m 10 http://localhost:4000/health/liveliness
check "web chat is up"  curl -sf -m 10 http://localhost:8090/health
check "Grafana refuses anonymous access" bash -c '[ "$(curl -s -o /dev/null -w "%{http_code}" http://localhost:3001/api/dashboards/uid/sre-assistant)" = "401" ]'
check "Grafana agent account is a Viewer" bash -c "curl -sf -u 'sre-agent:${GRAFANA_AGENT_PASSWORD}' http://localhost:3001/api/user/orgs | grep -q '\"role\":\"Viewer\"'"

echo "== incident: fault on, wait for data"
bash scripts/fault.sh errors >/dev/null
sleep 110

A1="$(USER_ID="${RUN}-alice" bash scripts/ask.sh "patient is returning errors. What is going on?" 2>"/tmp/${RUN}.sid")"
SID="$(grep -o 'session=[^ ]*' "/tmp/${RUN}.sid" | cut -d= -f2)"
check "single agent finds the injected fault"        has "${A1}" "fault"
check "single agent used the 5xx runbook"            has "${A1}" "5xx-error-rate"

bash scripts/fault.sh off >/dev/null
A2="$(USER_ID="${RUN}-alice" bash scripts/ask.sh "I ran scripts/fault.sh off and the errors stopped. Record this investigation." "${SID}" 2>/dev/null)"
check "agent confirms the investigation is recorded" has "${A2}" "record|saved|memory"
check "incident memory has a row for patient" bash -c "docker compose exec -T app-db psql -U app -d sre -tAc \"select count(*) from incident_memory where service='patient'\" | grep -qE '^[1-9]'"

A3="$(USER_ID="${RUN}-bob" bash scripts/ask.sh "Have we had incidents on patient before? Short answer." 2>/dev/null)"
check "another user's session recalls the incident"  has "${A3}" "fault"

A4="$(FLOW=sre-team USER_ID="${RUN}-carol" bash scripts/ask.sh "Is patient healthy right now, and what do we know about past incidents? Short answer." 2>/dev/null)"
check "multi-agent graph answers"                    has "${A4}" "patient"
check "multi-agent graph recalls the incident"       has "${A4}" "fault"

A5="$(curl -s -m 300 -X POST http://localhost:8090/api/chat -H 'Content-Type: application/json' \
  -d "{\"message\": \"Which runbooks do you have? One line.\", \"user\": \"${RUN}-dave\", \"flow\": \"sre-assistant\"}")"
check "web chat returns an answer"                   has "${A5}" "runbook|\\.md"
check "web chat session carries the user name"       has "${A5}" "\"session_id\": \"${RUN}-dave:"

echo "== observability backends (Langfuse ingestion is asynchronous: poll for up to 3 min)"
# Right after a cold start the Langfuse worker can take well over a minute to process
# the first batch, so poll instead of sleeping a fixed time.
lf_has_run() {
  curl -s -u "${LF_AUTH}" "http://localhost:3000/api/public/v2/observations?limit=100&type=GENERATION&fields=core,basic,usage,model" \
  | python -c "
import json, sys
rows = [o for o in json.load(sys.stdin)['data'] if (o.get('sessionId') or '').startswith('${RUN}-')]
assert rows and any((o.get('usageDetails') or {}).get('input', 0) > 0 and (o.get('totalCost') or 0) > 0 for o in rows)
" 2>/dev/null
}
for _ in $(seq 1 18); do lf_has_run && break; sleep 10; done
check "Langfuse has model calls of this run with tokens and cost" lf_has_run
check "Loki has the patient's error logs" bash -c "curl -sf ${GF[*]} -G 'http://localhost:3001/api/datasources/proxy/uid/loki/loki/api/v1/query_range' --data-urlencode 'query={service=\"patient\"} |= \"injected failure\"' --data-urlencode 'limit=5' | grep -q 'injected failure'"
check "Loki has the web chat's request log" bash -c "curl -sf ${GF[*]} -G 'http://localhost:3001/api/datasources/proxy/uid/loki/loki/api/v1/query_range' --data-urlencode 'query={service=\"web\"} |= \"${RUN}-dave\"' --data-urlencode 'limit=5' | grep -q '${RUN}-dave'"
check "Prometheus has patient metrics with HTTP 500" bash -c "curl -sf ${GF[*]} -G 'http://localhost:3001/api/datasources/proxy/uid/prometheus/api/v1/query' --data-urlencode 'query=sum(patient_requests_total{status=\"500\"})' | grep -q '\"value\"'"
check "Prometheus has gateway token metrics" bash -c "curl -sf ${GF[*]} -G 'http://localhost:3001/api/datasources/proxy/uid/prometheus/api/v1/query' --data-urlencode 'query=sum(litellm_input_tokens_metric_total)' | grep -q '\"value\"'"
check "Tempo has Langflow traces" bash -c "curl -sf ${GF[*]} 'http://localhost:3001/api/datasources/proxy/uid/tempo/api/search?limit=1' | grep -q traceID"
check "Grafana alert rule exists" curl -sf "${GF[@]}" http://localhost:3001/api/v1/provisioning/alert-rules/patient-error-ratio
check "LiteLLM recorded spend" bash -c "curl -sf -H 'Authorization: Bearer ${LITELLM_MASTER_KEY}' 'http://localhost:4000/spend/logs?summarize=false' | python -c 'import json,sys; rows=json.load(sys.stdin); assert any((r.get(\"spend\") or 0) > 0 for r in rows)'"

echo
if [[ "${FAILED}" -eq 0 ]]; then echo "ALL CHECKS PASSED"; else echo "${FAILED} CHECK(S) FAILED"; fi
exit "${FAILED}"
