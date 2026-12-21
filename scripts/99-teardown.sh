#!/usr/bin/env bash
# Stage 8. Deletes everything the scripts of this repository created in the project.
# DESTRUCTIVE and irreversible:
#   * SRE assistant: the agent with all its sessions and memories, the Cloud Run
#     services `web` and `patient`, the load generator, service accounts, the custom
#     role, IAM bindings, the alert policy, build artifacts, the audit-log configuration;
#   * component-library example: the agent `example-data-analyst` in Agent Runtime
#     with its role binding;
#   * Slack bot on ADK: the Cloud Run service `slack-bot`, its two secrets (the Slack
#     tokens), its service account with its role bindings, the custom role, and the
#     session store `slack-bot-sessions` WITH ALL DIALOGUES OF THE BOT;
#   * agent workspace (workspace/): the VM `workspace` WITH ALL SESSIONS OF THE CODING
#     AGENT on its disk, its address, firewall rule, bundle bucket, service account;
#   * low-code variant (lowcode/): the Cloud Run service `lowcode`, the Cloud SQL
#     instance `lowcode-db` WITH ALL FLOWS, USERS AND CHAT HISTORY stored in it, the
#     `lowcode-*` secrets, the Memory Bank instance `lowcode-memory` with its memories,
#     the image repository, the service account with its role bindings.
#
# It refuses to run unless you pass the project ID as confirmation:
#
#   scripts/99-teardown.sh sre-agent-517521
#
# Left in place on purpose: the project itself, enabled APIs, logs and traces already
# written (they expire on their own: logs after 30 days), and the default Compute
# Engine service account. Also left, because they were made by hand in the console and
# no script knows them: the OAuth client and consent screen used by Identity-Aware
# Proxy for the low-code variant. Nothing outside Google Cloud is touched: the Slack and
# Jira apps, the local Docker stacks.
# To remove absolutely everything, delete the project instead:
#   gcloud projects delete <PROJECT_ID>
#
# Each step tolerates "not found", so the script can be re-run after a partial failure.
#
# NOTE: this script has never been executed (project rule: only on the owner's explicit
# command). Read it before the first run. The Slack bot and low-code steps were added
# later and are equally untested.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

if [[ "${1:-}" != "${PROJECT_ID}" ]]; then
  echo "Refusing to run. To delete everything in ${PROJECT_ID}, run:" >&2
  echo "  scripts/99-teardown.sh ${PROJECT_ID}" >&2
  exit 1
fi

step() { echo; echo ">> $*"; }
try()  { "$@" || echo "   (skipped: not found or already deleted)"; }  # keep going

TOKEN="$(gcloud auth print-access-token)"
AIP="https://${REGION}-aiplatform.googleapis.com/v1"

step "Cloud Scheduler jobs"
for job in patient-ok patient-slow patient-error; do
  try gcloud scheduler jobs delete "${job}" --project="${PROJECT_ID}" --location="${REGION}" --quiet
done

step "Alert policy"
curl -sS -H "Authorization: Bearer ${TOKEN}" \
  "https://monitoring.googleapis.com/v3/projects/${PROJECT_ID}/alertPolicies" \
  | python -c 'import json,sys; [print(p["name"]) for p in json.load(sys.stdin).get("alertPolicies", []) if p["displayName"].startswith("sre-assistant:")]' \
  | while read -r policy; do
      try curl -sS --fail-with-body -X DELETE -H "Authorization: Bearer ${TOKEN}" \
        "https://monitoring.googleapis.com/v3/${policy}"
    done

step "Agents (Agent Runtime), including their sessions and memories"
delete_agent() {  # delete_agent <display name> <role of its identity>...
  local display_name=$1; shift
  local agent_id resource identity role
  agent_id="$(AGENT_DISPLAY_NAME="${display_name}" bash "${SCRIPT_DIR}/agent-id.sh" 2>/dev/null || true)"
  if [[ -z "${agent_id}" ]]; then
    echo "   (no agent named ${display_name})"
    return
  fi
  resource="projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${agent_id}"
  # The agent identity's project-level role bindings are NOT removed with the agent,
  # so remove them first. The principal is read from the resource, as in
  # 21-grant-agent-roles.sh (identity fields are only in the v1beta1 API).
  identity="$(curl -sS -H "Authorization: Bearer ${TOKEN}" \
    "https://${REGION}-aiplatform.googleapis.com/v1beta1/${resource}" \
    | python -c 'import json,sys; print(json.load(sys.stdin).get("spec", {}).get("effectiveIdentity", ""))')"
  if [[ "${identity}" == agents.* ]]; then
    for role in "$@"; do
      try gcloud projects remove-iam-policy-binding "${PROJECT_ID}" \
        --member="principal://${identity}" --role="${role}" --condition=None --quiet >/dev/null
    done
  fi
  # force=true also deletes child resources (sessions, memories).
  try curl -sS --fail-with-body -X DELETE -H "Authorization: Bearer ${TOKEN}" \
    "${AIP}/${resource}?force=true"
}
delete_agent sre-assistant roles/mcp.toolUser roles/logging.viewer roles/monitoring.viewer
# The component-library example (scripts/52-deploy-example-agent.sh).
delete_agent example-data-analyst roles/bigquery.jobUser
# The Slack bot's session store (scripts/session-store-id.sh): an instance without code
# and without an identity of its own, so there are no roles to remove here.
delete_agent slack-bot-sessions

step "Cloud Run services"
for service in web patient slack-bot lowcode; do
  try gcloud run services delete "${service}" --project="${PROJECT_ID}" --region="${REGION}" --quiet
done

step "Agent workspace: VM (its disk and the agent's sessions go with it), address, firewall rule, bucket"
try gcloud compute instances delete workspace --zone="${REGION}-a" --project="${PROJECT_ID}" --quiet
try gcloud compute addresses delete workspace-ip --region="${REGION}" --project="${PROJECT_ID}" --quiet
try gcloud compute firewall-rules delete workspace-allow-runner --project="${PROJECT_ID}" --quiet
try gcloud storage rm -r "gs://${PROJECT_ID}-workspace" --project="${PROJECT_ID}" --quiet

step "Slack bot: the two Slack tokens in Secret Manager"
for secret in slack-bot-app-token slack-bot-bot-token; do
  try gcloud secrets delete "${secret}" --project="${PROJECT_ID}" --quiet
done

step "Low-code variant: Cloud SQL instance (flows, users and chat history go with it)"
try gcloud sql instances delete lowcode-db --project="${PROJECT_ID}" --quiet

step "Low-code variant: secrets"
for secret in lowcode-database-url lowcode-secret-key lowcode-superuser-password \
              lowcode-api-key lowcode-litellm-key lowcode-oauth-registrations; do
  try gcloud secrets delete "${secret}" --project="${PROJECT_ID}" --quiet
done

step "Low-code variant: Memory Bank instance, including its memories"
MEMORY_ID="$(AGENT_DISPLAY_NAME=lowcode-memory bash "${SCRIPT_DIR}/agent-id.sh" 2>/dev/null || true)"
if [[ -n "${MEMORY_ID}" ]]; then
  try curl -sS --fail-with-body -X DELETE -H "Authorization: Bearer ${TOKEN}" \
    "${AIP}/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${MEMORY_ID}?force=true"
else
  echo "   (no instance named lowcode-memory)"
fi

step "Low-code variant: container images"
try gcloud artifacts repositories delete lowcode \
  --project="${PROJECT_ID}" --location="${REGION}" --quiet

step "Build artifacts: container images and uploaded sources"
try gcloud artifacts repositories delete cloud-run-source-deploy \
  --project="${PROJECT_ID}" --location="${REGION}" --quiet
try gcloud storage rm --recursive "gs://run-sources-${PROJECT_ID}-${REGION}" --quiet

step "Project-level IAM binding of the build account"
try gcloud projects remove-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:run-builder@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/run.builder" --condition=None --quiet >/dev/null

# Project-level bindings are not removed together with a service account: they stay in
# the policy as "deleted:serviceAccount:..." entries. So remove them first.
unbind() {  # unbind <service account name> <role>...
  local member="serviceAccount:$1@${PROJECT_ID}.iam.gserviceaccount.com"; shift
  for role in "$@"; do
    try gcloud projects remove-iam-policy-binding "${PROJECT_ID}" \
      --member="${member}" --role="${role}" --condition=None --quiet >/dev/null
  done
}

step "Project-level IAM bindings of the Slack bot and of the low-code runtime"
unbind slack-bot "projects/${PROJECT_ID}/roles/geminiCaller" roles/bigquery.jobUser roles/telemetry.tracesWriter
# This one has a condition (51-deploy-slack-bot.sh); --all removes it whatever it is.
try gcloud projects remove-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:slack-bot@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/aiplatform.sessionUser" --all --quiet >/dev/null
unbind workspace-agent "projects/${PROJECT_ID}/roles/geminiCaller"
unbind lowcode-langflow roles/aiplatform.user roles/bigquery.jobUser roles/cloudsql.client \
  roles/telemetry.writer roles/monitoring.metricWriter roles/logging.logWriter \
  roles/serviceusage.serviceUsageConsumer

step "Service accounts"
for sa in web-chat patient-invoker patient-run run-builder slack-bot workspace-agent lowcode-langflow; do
  try gcloud iam service-accounts delete "${sa}@${PROJECT_ID}.iam.gserviceaccount.com" \
    --project="${PROJECT_ID}" --quiet
done

step "Custom roles (soft-deleted first; a role ID stays reserved for a while)"
for role in sreAgentInvoker geminiCaller; do
  try gcloud iam roles delete "${role}" --project="${PROJECT_ID}" --quiet >/dev/null
done

step "Data Access audit log configuration"
POLICY_FILE="$(mktemp)"
trap 'rm -f "${POLICY_FILE}"' EXIT
gcloud projects get-iam-policy "${PROJECT_ID}" --format=json > "${POLICY_FILE}"
python - "${POLICY_FILE}" <<'PY'
import json, sys
path = sys.argv[1]
policy = json.load(open(path))
ours = {"aiplatform.googleapis.com", "logging.googleapis.com",
        "monitoring.googleapis.com", "mcp.googleapis.com"}
policy["auditConfigs"] = [c for c in policy.get("auditConfigs", []) if c["service"] not in ours]
json.dump(policy, open(path, "w"))
PY
if command -v cygpath >/dev/null; then POLICY_ARG="$(cygpath -w "${POLICY_FILE}")"; else POLICY_ARG="${POLICY_FILE}"; fi
gcloud projects set-iam-policy "${PROJECT_ID}" "${POLICY_ARG}" --format=none

step "Done. Remaining resources to double-check:"
gcloud run services list --project="${PROJECT_ID}" --format='value(metadata.name)'
gcloud iam service-accounts list --project="${PROJECT_ID}" --format='value(email)'
bash "${SCRIPT_DIR}/agent-id.sh" --list || true
gcloud sql instances list --project="${PROJECT_ID}" --format='value(name)'
gcloud secrets list --project="${PROJECT_ID}" --format='value(name)'
