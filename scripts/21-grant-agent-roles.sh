#!/usr/bin/env bash
# Stage 4. Grants the deployed agent's own identity (Agent Identity) read-only access to
# logs and metrics. Idempotent. Run after scripts/20-deploy-agent.sh.
#
# The principal is not a service account: it is derived from the agent's resource name,
#   principal://agents.global.org-<ORG_ID>.system.id.goog/resources/aiplatform/projects/<NUMBER>/locations/<REGION>/reasoningEngines/<ID>
# and is read from the deployed resource (`spec.effectiveIdentity`), not constructed by hand.
#
# Roles (all on the project, see docs/IAM.md):
#   roles/mcp.toolUser       - permission to call tools on Google's remote MCP servers at all
#   roles/logging.viewer     - read log entries (the Logging MCP tools use the caller's rights)
#   roles/monitoring.viewer  - read metrics and alert policies
# The docs ask for logging.admin / monitoring.admin; viewer turned out to be enough.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

AGENT_ID="$(bash "${SCRIPT_DIR}/agent-id.sh")"

# v1beta1: the identity fields are only returned by the beta API.
IDENTITY="$(
  curl -sS -H "Authorization: Bearer $(gcloud auth print-access-token)" \
    "https://${REGION}-aiplatform.googleapis.com/v1beta1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${AGENT_ID}" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["spec"].get("effectiveIdentity",""))'
)"

if [[ "${IDENTITY}" != agents.global.* ]]; then
  echo "The agent does not use Agent Identity (effectiveIdentity='${IDENTITY}')." >&2
  echo "Set \"identity_type\": \"AGENT_IDENTITY\" in .agent_engine_config.json and redeploy." >&2
  exit 1
fi

MEMBER="principal://${IDENTITY}"
echo ">> agent principal: ${MEMBER}"

for ROLE in roles/mcp.toolUser roles/logging.viewer roles/monitoring.viewer; do
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="${MEMBER}" --role="${ROLE}" --condition=None --quiet >/dev/null
  echo ">> granted ${ROLE}"
done
