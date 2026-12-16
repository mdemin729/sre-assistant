#!/usr/bin/env bash
# Deploys the Cloud Run service from cloud/service.template.yaml. Idempotent.
#   bash scripts/32-deploy.sh [image tag]     (default: the tag of the last build)
#   MIN_INSTANCES=1 bash scripts/32-deploy.sh  keeps one instance warm, e.g. for a demo
#   ALWAYS_ON=1 bash scripts/32-deploy.sh      always-on instance with the trigger listener
# The service is private: no --allow-unauthenticated. It is deployed with IAP enabled;
# who may sign in is granted by scripts/33-enable-iap.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh
TAG="${1:-$(cat cloud/.image-tag.local)}"
MEMORY_BANK="$(grep -E '^MEMORY_BANK=' .env | cut -d= -f2-)"
LANGFLOW_JIRA_CLOUD_ID="$(grep -E '^LANGFLOW_JIRA_CLOUD_ID=' .env | cut -d= -f2- || true)"
# Two modes.
#   default       scale to zero; a cold start takes about two minutes; no triggers.
#   ALWAYS_ON=1   one instance that never stops, with CPU between requests, and the
#                 trigger listener (Slack bot). STANDING COST: about 110-115 USD per
#                 month for 2 vCPU + 4 GiB at us-central1 list prices (instance-based
#                 billing: 0.000018 USD per vCPU-second, 0.000002 USD per GiB-second).
if [[ "${ALWAYS_ON:-0}" == "1" ]]; then
  MIN_INSTANCES=1 CPU_THROTTLING=false LISTENERS_MODE=subprocess
  LANGFLOW_CPU=1 LANGFLOW_MEMORY=2560Mi LITELLM_CPU=0.75 LITELLM_MEMORY=1280Mi OTEL_CPU=0.25
else
  MIN_INSTANCES="${MIN_INSTANCES:-0}" CPU_THROTTLING=true LISTENERS_MODE=off
  # Generous CPU shortens the cold start; it is only billed while requests are served.
  LANGFLOW_CPU=4 LANGFLOW_MEMORY=4Gi LITELLM_CPU=1 LITELLM_MEMORY=1536Mi OTEL_CPU=0.5
fi
export CPU_THROTTLING LISTENERS_MODE LANGFLOW_CPU LANGFLOW_MEMORY LITELLM_CPU LITELLM_MEMORY OTEL_CPU
DEPLOYED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
export DEPLOYED_AT MIN_INSTANCES PROJECT PROJECT_NUMBER REGION SERVICE SA SQL_CONNECTION IMAGES TAG MEMORY_BANK LANGFLOW_JIRA_CLOUD_ID

RENDERED="$(mktemp)"
trap 'rm -f "${RENDERED}"' EXIT
# The template holds no secrets, only references to Secret Manager.
python - "$RENDERED" <<'PY'
import os, string, sys
text = open("cloud/service.template.yaml", encoding="utf-8").read()
open(sys.argv[1], "w", encoding="utf-8").write(string.Template(text).substitute(os.environ))
PY
gcloud run services replace "${RENDERED}" --project "${PROJECT}" --region "${REGION}" --quiet
URL="$(gcloud run services describe "${SERVICE}" --project "${PROJECT}" --region "${REGION}" --format='value(status.url)')"
echo ">> deployed ${SERVICE} (${TAG}) at ${URL}"
