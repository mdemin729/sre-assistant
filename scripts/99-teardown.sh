#!/usr/bin/env bash
# Stage 8. Deletes everything the other scripts created. DESTRUCTIVE and irreversible:
# the agent with all its sessions and memories, both Cloud Run services, the load
# generator, service accounts, the custom role, IAM bindings, the alert policy, build
# artifacts and the audit-log configuration.
#
# It refuses to run unless you pass the project ID as confirmation:
#
#   scripts/99-teardown.sh sre-agent-517521
#
# Left in place on purpose: the project itself, enabled APIs, logs and traces already
# written (they expire on their own: logs after 30 days), and the default Compute
# Engine service account. To remove absolutely everything, delete the project instead:
#   gcloud projects delete <PROJECT_ID>
#
# Each step tolerates "not found", so the script can be re-run after a partial failure.
#
# NOTE: this script has never been executed (project rule: only on the owner's explicit
# command). Read it before the first run.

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

step "Agent (Agent Runtime), including its sessions and memories"
AGENT_ID="$(bash "${SCRIPT_DIR}/agent-id.sh" 2>/dev/null || true)"
if [[ -n "${AGENT_ID}" ]]; then
  AGENT_RESOURCE="projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${AGENT_ID}"
  # The agent identity's project-level role bindings are NOT removed with the agent,
  # so remove them first. The principal is read from the resource, as in
  # 21-grant-agent-roles.sh (identity fields are only in the v1beta1 API).
  IDENTITY="$(curl -sS -H "Authorization: Bearer ${TOKEN}" \
    "https://${REGION}-aiplatform.googleapis.com/v1beta1/${AGENT_RESOURCE}" \
    | python -c 'import json,sys; print(json.load(sys.stdin).get("spec", {}).get("effectiveIdentity", ""))')"
  if [[ "${IDENTITY}" == agents.* ]]; then
    for role in roles/mcp.toolUser roles/logging.viewer roles/monitoring.viewer; do
      try gcloud projects remove-iam-policy-binding "${PROJECT_ID}" \
        --member="principal://${IDENTITY}" --role="${role}" --condition=None --quiet >/dev/null
    done
  fi
  # force=true also deletes child resources (sessions, memories).
  try curl -sS --fail-with-body -X DELETE -H "Authorization: Bearer ${TOKEN}" \
    "${AIP}/${AGENT_RESOURCE}?force=true"
else
  echo "   (no agent named sre-assistant)"
fi

step "Cloud Run services"
for service in web patient; do
  try gcloud run services delete "${service}" --project="${PROJECT_ID}" --region="${REGION}" --quiet
done

step "Build artifacts: container images and uploaded sources"
try gcloud artifacts repositories delete cloud-run-source-deploy \
  --project="${PROJECT_ID}" --location="${REGION}" --quiet
try gcloud storage rm --recursive "gs://run-sources-${PROJECT_ID}-${REGION}" --quiet

step "Project-level IAM binding of the build account"
try gcloud projects remove-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:run-builder@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/run.builder" --condition=None --quiet >/dev/null

step "Service accounts"
for sa in web-chat patient-invoker patient-run run-builder; do
  try gcloud iam service-accounts delete "${sa}@${PROJECT_ID}.iam.gserviceaccount.com" \
    --project="${PROJECT_ID}" --quiet
done

step "Custom role (soft-deleted first; the role ID stays reserved for a while)"
try gcloud iam roles delete sreAgentInvoker --project="${PROJECT_ID}" --quiet >/dev/null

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
