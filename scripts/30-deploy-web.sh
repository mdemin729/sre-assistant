#!/usr/bin/env bash
# Stage 6. Deploys the web chat to Cloud Run (private) with its own service account
# that may do exactly one thing: call our agent. Idempotent.
#
# Open it afterwards with:
#   gcloud run services proxy web --region us-central1 --port 8080
# and browse http://localhost:8080 (the proxy adds your Google ID token to requests).

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

SERVICE="web"
RUN_SA="web-chat"
RUN_SA_EMAIL="${RUN_SA}@${PROJECT_ID}.iam.gserviceaccount.com"
ROLE_ID="sreAgentInvoker"
ROLE="projects/${PROJECT_ID}/roles/${ROLE_ID}"

AGENT_ID="$(bash "${SCRIPT_DIR}/agent-id.sh")"
AGENT_RESOURCE="projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${AGENT_ID}"

bash "${SCRIPT_DIR}/05-setup-build-sa.sh"
BUILD_SA_EMAIL="run-builder@${PROJECT_ID}.iam.gserviceaccount.com"

if ! gcloud iam service-accounts describe "${RUN_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${RUN_SA}" --project="${PROJECT_ID}" \
    --display-name="web chat runtime (may only call the sre-assistant agent)"
  sleep 15  # a new service account takes a few seconds to become usable
fi

# A custom role with the two permissions the backend needs: read the agent resource
# (the SDK does this to discover the agent's methods) and query it. There is no
# predefined role this narrow; roles/aiplatform.user would also allow calling models,
# creating agents, etc.
PERMISSIONS="aiplatform.reasoningEngines.get,aiplatform.reasoningEngines.query"
if gcloud iam roles describe "${ROLE_ID}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam roles update "${ROLE_ID}" --project="${PROJECT_ID}" \
    --permissions="${PERMISSIONS}" --quiet >/dev/null
else
  gcloud iam roles create "${ROLE_ID}" --project="${PROJECT_ID}" \
    --title="SRE agent invoker" --description="Query a deployed agent, nothing else" \
    --permissions="${PERMISSIONS}" --stage=GA --quiet >/dev/null
fi

# Bind the role on the agent resource itself, not on the project: the web chat can call
# this one agent and no other. gcloud has no command for IAM on agents, so this is the
# REST API: read the policy, add the member, write it back (the etag guards against
# concurrent edits).
TOKEN="$(gcloud auth print-access-token)"
API="https://${REGION}-aiplatform.googleapis.com/v1/${AGENT_RESOURCE}"
POLICY="$(curl -sS -X POST "${API}:getIamPolicy" -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" -d '{}')"
NEW_POLICY="$(python -c '
import json, sys
policy, role, member = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3]
bindings = policy.setdefault("bindings", [])
binding = next((b for b in bindings if b["role"] == role), None)
if binding is None:
    binding = {"role": role, "members": []}
    bindings.append(binding)
if member not in binding["members"]:
    binding["members"].append(member)
print(json.dumps({"policy": policy}))
' "${POLICY}" "${ROLE}" "serviceAccount:${RUN_SA_EMAIL}")"
curl -sS --fail-with-body -X POST "${API}:setIamPolicy" -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" -d "${NEW_POLICY}" >/dev/null
echo ">> ${RUN_SA_EMAIL} has ${ROLE} on ${AGENT_RESOURCE}"

gcloud run deploy "${SERVICE}" \
  --project="${PROJECT_ID}" --region="${REGION}" \
  --source="${SCRIPT_DIR}/../web" \
  --service-account="${RUN_SA_EMAIL}" \
  --build-service-account="projects/${PROJECT_ID}/serviceAccounts/${BUILD_SA_EMAIL}" \
  --no-allow-unauthenticated \
  --cpu=1 --memory=512Mi \
  --min-instances=0 --max-instances=1 \
  --timeout=300 \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},AGENT_RESOURCE=${AGENT_RESOURCE}" \
  --quiet

echo ">> URL: $(gcloud run services describe "${SERVICE}" --project="${PROJECT_ID}" --region="${REGION}" --format='value(status.url)')"
echo ">> Open: gcloud run services proxy ${SERVICE} --region ${REGION} --port 8080   then http://localhost:8080"
