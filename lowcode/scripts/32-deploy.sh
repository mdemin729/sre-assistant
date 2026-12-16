#!/usr/bin/env bash
# Deploys the Cloud Run service from cloud/service.template.yaml. Idempotent.
#   bash scripts/32-deploy.sh [image tag]     (default: the tag of the last build)
#   MIN_INSTANCES=1 bash scripts/32-deploy.sh  keeps one instance warm, e.g. for a demo
# The service is private: no --allow-unauthenticated. It is deployed with IAP enabled;
# who may sign in is granted by scripts/33-enable-iap.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh
TAG="${1:-$(cat cloud/.image-tag.local)}"
MEMORY_BANK="$(grep -E '^MEMORY_BANK=' .env | cut -d= -f2-)"
LANGFLOW_JIRA_CLOUD_ID="$(grep -E '^LANGFLOW_JIRA_CLOUD_ID=' .env | cut -d= -f2- || true)"
# A cold start takes about two minutes. MIN_INSTANCES=1 keeps one instance warm (billed
# while idle); the default 0 scales to zero.
MIN_INSTANCES="${MIN_INSTANCES:-0}"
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
