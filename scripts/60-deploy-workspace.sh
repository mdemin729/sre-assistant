#!/usr/bin/env bash
# Creates or updates the agent workspace: one VM where a coding agent (OpenCode with
# Gemini models) answers requests of the Slack bot. Idempotent. See workspace/README.md.
#
# STANDING CHARGE: the VM runs all the time. e2-medium (2 shared vCPU, 4 GB) with a
# 30 GB disk and an external address is about 30 USD a month, 1 USD a day.
# Stop paying for the machine (the disk, about 3 USD a month, stays):
#   gcloud compute instances stop workspace --zone us-central1-a
#
# What changes on a re-run: a new bundle (workspace/blueprint.yaml, home/, runner/) is
# uploaded and the VM is restarted, which applies it. Sessions survive: they are on the
# VM's disk.
#
# The VM has no entry from the internet: one firewall rule lets the project's own
# subnet (the Slack bot, through Direct VPC egress) and IAP tunnels reach port 8080,
# and the runner there serves only the Slack bot's service account.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

VM="workspace"
ZONE="${ZONE:-${REGION}-a}"
MACHINE_TYPE="${MACHINE_TYPE:-e2-medium}"
VM_SA="workspace-agent"
VM_SA_EMAIL="${VM_SA}@${PROJECT_ID}.iam.gserviceaccount.com"
MEMBER="serviceAccount:${VM_SA_EMAIL}"
BUCKET="${PROJECT_ID}-workspace"
CALLER="slack-bot@${PROJECT_ID}.iam.gserviceaccount.com"
AUDIENCE="workspace-runner"
OPENCODE_VERSION="1.19.6"
ROLE_ID="geminiCaller"   # created by 51-deploy-slack-bot.sh: aiplatform.endpoints.predict only
WORKSPACE_DIR="${SCRIPT_DIR}/../workspace"

# Refuse a bad blueprint here rather than on the VM, where it would only show in a log.
(cd "${SCRIPT_DIR}/../agent" && uv run python ../workspace/runner/blueprint.py check ../workspace/blueprint.yaml)

gcloud services enable compute.googleapis.com storage.googleapis.com aiplatform.googleapis.com \
  secretmanager.googleapis.com --project "${PROJECT_ID}" >/dev/null

if ! gcloud iam service-accounts describe "${VM_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${VM_SA}" --project="${PROJECT_ID}" \
    --display-name="Agent workspace VM (calls Gemini, reads its bundle and the repositories' tokens)"
  sleep 15  # a new service account takes a few seconds to become usable
fi
if ! gcloud iam roles describe "${ROLE_ID}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam roles create "${ROLE_ID}" --project="${PROJECT_ID}" \
    --title="Gemini caller" --description="Call models, nothing else" \
    --permissions="aiplatform.endpoints.predict" --stage=GA --quiet >/dev/null
fi
# The agent runs commands a stranger's text may have talked it into, so this account is
# what limits the damage: it may call models and read the things below, nothing else.
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="${MEMBER}" \
  --role="projects/${PROJECT_ID}/roles/${ROLE_ID}" --condition=None --quiet >/dev/null

if ! gcloud storage buckets describe "gs://${BUCKET}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://${BUCKET}" --project="${PROJECT_ID}" --location="${REGION}" \
    --uniform-bucket-level-access --public-access-prevention
fi
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" --member="${MEMBER}" \
  --role="roles/storage.objectViewer" --quiet >/dev/null

# The read-only tokens of private repositories, as the blueprint names them.
for secret in $(sed -n 's/^[[:space:]]*token_secret:[[:space:]]*\([A-Za-z0-9._-]*\).*/\1/p' "${WORKSPACE_DIR}/blueprint.yaml" | tr -d '\r' | sort -u); do
  gcloud secrets add-iam-policy-binding "${secret}" --project="${PROJECT_ID}" --member="${MEMBER}" \
    --role="roles/secretmanager.secretAccessor" --quiet >/dev/null
  echo ">> ${VM_SA_EMAIL} may read the secret ${secret}"
done

BUNDLE="$(mktemp)"
trap 'rm -f "${BUNDLE}"' EXIT
tar -czf "${BUNDLE}" -C "${WORKSPACE_DIR}" --exclude='__pycache__' blueprint.yaml home runner vm/workspace-agent
gcloud storage cp "${BUNDLE}" "gs://${BUCKET}/bundle.tgz" --project="${PROJECT_ID}" --quiet
echo ">> bundle uploaded to gs://${BUCKET}/bundle.tgz"

# A fixed internal address, so the Slack bot's setting does not change with the VM.
if ! gcloud compute addresses describe workspace-ip --region="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud compute addresses create workspace-ip --region="${REGION}" --subnet=default --project="${PROJECT_ID}"
fi
ADDRESS="$(gcloud compute addresses describe workspace-ip --region="${REGION}" --project="${PROJECT_ID}" --format='value(address)' | tr -d '\r')"
SUBNET_RANGE="$(gcloud compute networks subnets describe default --region="${REGION}" --project="${PROJECT_ID}" --format='value(ipCidrRange)' | tr -d '\r')"

# 35.235.240.0/20 is where IAP tunnels come from (checking the runner by hand).
if ! gcloud compute firewall-rules describe workspace-allow-runner --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud compute firewall-rules create workspace-allow-runner --project="${PROJECT_ID}" --network=default \
    --direction=INGRESS --action=ALLOW --rules=tcp:8080 --target-tags=workspace \
    --source-ranges="${SUBNET_RANGE},35.235.240.0/20" \
    --description="The Slack bot (the project's subnet) and IAP tunnels reach the workspace runner"
fi

METADATA="bundle-bucket=${BUCKET},runner-callers=${CALLER},runner-audience=${AUDIENCE},opencode-version=${OPENCODE_VERSION},serial-port-logging-enable=true"
if ! gcloud compute instances describe "${VM}" --zone="${ZONE}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud compute instances create "${VM}" --project="${PROJECT_ID}" --zone="${ZONE}" \
    --machine-type="${MACHINE_TYPE}" \
    --image-family=debian-12 --image-project=debian-cloud \
    --boot-disk-size=30GB --boot-disk-type=pd-balanced \
    --network=default --subnet=default --private-network-ip="${ADDRESS}" \
    --tags=workspace \
    --service-account="${VM_SA_EMAIL}" --scopes=cloud-platform \
    --shielded-secure-boot --shielded-vtpm --shielded-integrity-monitoring \
    --metadata="${METADATA}" \
    --metadata-from-file=startup-script="${WORKSPACE_DIR}/vm/startup.sh"
  echo ">> VM created; its first boot installs everything (a few minutes)"
else
  gcloud compute instances add-metadata "${VM}" --zone="${ZONE}" --project="${PROJECT_ID}" \
    --metadata="${METADATA}" --metadata-from-file=startup-script="${WORKSPACE_DIR}/vm/startup.sh" >/dev/null
  # The startup script runs at boot, so a restart is what applies a new bundle. A
  # request being answered at that moment is lost; its session is not.
  echo ">> restarting the VM to apply the bundle"
  gcloud compute instances stop "${VM}" --zone="${ZONE}" --project="${PROJECT_ID}" --quiet
  gcloud compute instances start "${VM}" --zone="${ZONE}" --project="${PROJECT_ID}" --quiet
fi

cat <<DONE
>> workspace: http://${ADDRESS}:8080 (inside the project's network only)
   boot log:   gcloud compute instances get-serial-port-output ${VM} --zone ${ZONE} | grep workspace
   the bot:    scripts/51-deploy-slack-bot.sh   (it finds this address and turns the tool on)
   by hand:    workspace/README.md, "Asking the runner by hand"
DONE
