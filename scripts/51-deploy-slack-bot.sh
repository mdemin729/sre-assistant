#!/usr/bin/env bash
# Deploys the ADK Slack bot to Cloud Run. Idempotent.
#
# STANDING CHARGE: Socket Mode is a connection the bot keeps open, so one instance runs
# all the time with its CPU always allocated (1 vCPU, 1 GiB: about 1.7 USD per day).
# Stop paying:  gcloud run services delete slack-bot --region us-central1
#
# Needs the tokens in Secret Manager first: scripts/50-slack-bot-secrets.sh
# The service has no public entry: no unauthenticated access and internal ingress only.
# It only makes outbound calls (Slack, Gemini, BigQuery, git hosts, Sessions).
#
# Dialogues are kept in the managed Sessions service, in an Agent Runtime instance that
# holds nothing else (scripts/session-store-id.sh), so they survive this redeploy.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

SERVICE="slack-bot"
RUN_SA="slack-bot"
RUN_SA_EMAIL="${RUN_SA}@${PROJECT_ID}.iam.gserviceaccount.com"
MEMBER="serviceAccount:${RUN_SA_EMAIL}"
ROLE_ID="geminiCaller"

gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com \
  aiplatform.googleapis.com bigquery.googleapis.com telemetry.googleapis.com cloudtrace.googleapis.com --project "${PROJECT_ID}" >/dev/null

bash "${SCRIPT_DIR}/05-setup-build-sa.sh"
BUILD_SA_EMAIL="run-builder@${PROJECT_ID}.iam.gserviceaccount.com"

if ! gcloud iam service-accounts describe "${RUN_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${RUN_SA}" --project="${PROJECT_ID}" \
    --display-name="Slack bot runtime (calls Gemini, reads BigQuery, reads its two secrets)"
  sleep 15  # a new service account takes a few seconds to become usable
fi

# Calling a Gemini model needs one permission. roles/aiplatform.user would also allow
# creating agents, endpoints, datasets and more, so a custom role is used instead.
if gcloud iam roles describe "${ROLE_ID}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam roles update "${ROLE_ID}" --project="${PROJECT_ID}" \
    --permissions="aiplatform.endpoints.predict" --quiet >/dev/null
else
  gcloud iam roles create "${ROLE_ID}" --project="${PROJECT_ID}" \
    --title="Gemini caller" --description="Call models, nothing else" \
    --permissions="aiplatform.endpoints.predict" --stage=GA --quiet >/dev/null
fi
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="${MEMBER}" \
  --role="projects/${PROJECT_ID}/roles/${ROLE_ID}" --condition=None --quiet >/dev/null
# Run query jobs (billed to this project). The demo dataset itself is public.
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="${MEMBER}" \
  --role="roles/bigquery.jobUser" --condition=None --quiet >/dev/null
# Read its own two secrets, and no others. The bot reads them itself at start, by the
# names given in agent/slack_bot/__main__.py (adk_components.Secret), so nothing about
# secrets is configured on the service. A flow that names more secrets (git tokens)
# needs the same binding for each of them.
# The names must be the ones of the connection slack/main in agent/config/default.yaml
# (agent/tests/settings/test_settings.py checks that the two files agree).
for secret in slack-bot-app-token slack-bot-bot-token; do
  gcloud secrets add-iam-policy-binding "${secret}" --project="${PROJECT_ID}" --member="${MEMBER}" \
    --role="roles/secretmanager.secretAccessor" --quiet >/dev/null
done
# Write traces of the agents' steps (adk_components.export_traces_to_cloud): one
# permission, telemetry.traces.write.
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="${MEMBER}" \
  --role="roles/telemetry.tracesWriter" --condition=None --quiet >/dev/null
# Keep dialogues in the Sessions service. Session roles exist only at project level,
# so a condition narrows this one to sessions whose owner starts with "slack-": that is
# how the bot names the owner (adk_components/slack/bot.py, session_key), and it keeps
# the bot away from the sessions of the other agents in the project.
# From a file: the expression has commas, which --condition=... would split on.
SESSION_STORE_ID="$(bash "${SCRIPT_DIR}/session-store-id.sh")"
CONDITION_FILE="$(mktemp)"
trap 'rm -f "${CONDITION_FILE}"' EXIT
SESSION_ROLE="roles/aiplatform.sessionUser"
EXPRESSION="api.getAttribute('aiplatform.googleapis.com/sessionUserId', '').startsWith('slack-')"
cat > "${CONDITION_FILE}" <<CONDITION
title: slack-bot-sessions-only
description: Only sessions owned by a Slack conversation
expression: ${EXPRESSION}
CONDITION
# A binding with another condition (or with none) is a separate binding and would stay
# next to the new one, so remove what differs first. Nothing is removed on a plain
# re-run: the bot then never is without the role.
EXISTING="$(gcloud projects get-iam-policy "${PROJECT_ID}" --flatten="bindings[].members" \
  --filter="bindings.role=${SESSION_ROLE} AND bindings.members=${MEMBER}" \
  --format="value(bindings.role,bindings.condition.expression)" | tr -d '\r')"
if [[ -n "${EXISTING}" && "${EXISTING}" != "${SESSION_ROLE}"$'\t'"${EXPRESSION}" ]]; then
  echo ">> replacing the ${SESSION_ROLE} binding(s) whose condition differs"
  gcloud projects remove-iam-policy-binding "${PROJECT_ID}" --member="${MEMBER}" \
    --role="${SESSION_ROLE}" --all --quiet >/dev/null
fi
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="${MEMBER}" \
  --role="${SESSION_ROLE}" --condition-from-file="${CONDITION_FILE}" --quiet >/dev/null
echo ">> ${RUN_SA_EMAIL}: geminiCaller, bigquery.jobUser, telemetry.tracesWriter, secretAccessor on its two secrets,"
echo "   aiplatform.sessionUser on sessions owned by 'slack-...' (store ${SESSION_STORE_ID})"

# The agent workspace (scripts/60-deploy-workspace.sh), when there is one: the bot gets
# the tool `ask_engineer`. The workspace has no entry from the internet, so the bot's
# outbound traffic to private addresses goes into the project's network (Direct VPC
# egress); everything else (Slack, Google APIs, git hosts) leaves as before.
ENV_VARS="GOOGLE_GENAI_USE_ENTERPRISE=true,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},FLOW_SESSIONS__STORE=agent_platform,FLOW_SESSIONS__AGENT_ENGINE=${SESSION_STORE_ID},FLOW_TELEMETRY__TRACES=true"
WORKSPACE_IP="$(gcloud compute addresses describe workspace-ip --region="${REGION}" --project="${PROJECT_ID}" \
  --format='value(address)' 2>/dev/null | tr -d '\r' || true)"
if [[ -n "${WORKSPACE_IP}" ]]; then
  NETWORK_FLAGS=(--network=default --subnet=default --vpc-egress=private-ranges-only)
  ENV_VARS+=",FLOW_WORKSPACE__URL=http://${WORKSPACE_IP}:8080"
  echo ">> workspace at ${WORKSPACE_IP}: the bot gets the tool ask_engineer"
else
  NETWORK_FLAGS=(--clear-network)
  echo ">> no workspace in this project: the bot runs without the tool ask_engineer"
fi

gcloud run deploy "${SERVICE}" \
  --project="${PROJECT_ID}" --region="${REGION}" \
  --source="${SCRIPT_DIR}/../agent" \
  --service-account="${RUN_SA_EMAIL}" \
  --build-service-account="projects/${PROJECT_ID}/serviceAccounts/${BUILD_SA_EMAIL}" \
  --no-allow-unauthenticated --ingress=internal \
  --cpu=1 --memory=1Gi \
  --min-instances=1 --max-instances=1 --no-cpu-throttling \
  --set-env-vars="${ENV_VARS}" \
  "${NETWORK_FLAGS[@]}" \
  --clear-secrets \
  --quiet

echo ">> deployed. Logs: gcloud run services logs read ${SERVICE} --region ${REGION} --limit 30"
