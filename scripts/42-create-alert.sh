#!/usr/bin/env bash
# Stage 7. One alert policy: the agent's error rate. Idempotent (upsert by display name).
#
# Condition (PromQL over a built-in Agent Runtime metric): more than 5% of requests to
# the agent ended with a 5xx response code over 5 minutes.
# No notification channel is attached: incidents show up in Monitoring > Alerting only.
# Add a channel in the console (Edit policy > Notifications) to get e-mail.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

NAME="sre-assistant: agent error rate > 5%"
AGENT_ID="$(bash "${SCRIPT_DIR}/agent-id.sh")"
API="https://monitoring.googleapis.com/v3/projects/${PROJECT_ID}/alertPolicies"
TOKEN="$(gcloud auth print-access-token)"

BODY="$(python - "${NAME}" "${AGENT_ID}" <<'PY'
import json, sys
name, agent_id = sys.argv[1], sys.argv[2]
selector = ('monitored_resource="aiplatform.googleapis.com/ReasoningEngine",'
            f'reasoning_engine_id="{agent_id}"')
metric = "aiplatform_googleapis_com:reasoning_engine_request_count"
query = (f'sum(rate({metric}{{{selector},response_code_class="5xx"}}[5m]))'
         f' / sum(rate({metric}{{{selector}}}[5m])) > 0.05')
print(json.dumps({
    "displayName": name,
    "combiner": "OR",
    "severity": "WARNING",
    "conditions": [{
        "displayName": "5xx share of agent requests above 5% for 5 minutes",
        "conditionPrometheusQueryLanguage": {
            "query": query, "duration": "300s", "evaluationInterval": "60s"},
    }],
    "documentation": {
        "mimeType": "text/markdown",
        "content": "The sre-assistant agent in Agent Runtime is failing requests. "
                   "Check the agent's logs (reasoning_engine_stderr) and traces.",
    },
}))
PY
)"

# Look up an existing policy with the same display name.
EXISTING="$(curl -sS -H "Authorization: Bearer ${TOKEN}" "${API}" \
  | python -c 'import json,sys; print(next((p["name"] for p in json.load(sys.stdin).get("alertPolicies", []) if p["displayName"] == sys.argv[1]), ""))' "${NAME}")"

if [[ -n "${EXISTING}" ]]; then
  URL="https://monitoring.googleapis.com/v3/${EXISTING}"; METHOD=PATCH
else
  URL="${API}"; METHOD=POST
fi
curl -sS --fail-with-body -X "${METHOD}" "${URL}" -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" -d "${BODY}" \
  | python -c 'import json,sys; p=json.load(sys.stdin); print(">>", p["name"], "enabled=%s" % p.get("enabled"))'
