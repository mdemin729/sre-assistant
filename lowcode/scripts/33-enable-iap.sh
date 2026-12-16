#!/usr/bin/env bash
# Puts Identity-Aware Proxy in front of the Cloud Run service and lets people in.
#   bash scripts/33-enable-iap.sh [member ...]
# A member is user:someone@example.com, group:..., or domain:... . Without arguments
# the current gcloud account is granted access. Idempotent. IAP on Cloud Run has no
# charge of its own.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh
MEMBERS=("$@")
if [[ ${#MEMBERS[@]} -eq 0 ]]; then MEMBERS=("user:$(gcloud config get-value account 2>/dev/null)"); fi

echo ">> IAP on ${SERVICE}"
gcloud run services update "${SERVICE}" --project "${PROJECT}" --region "${REGION}" --iap --quiet >/dev/null

# IAP calls the service as its own service agent, which therefore needs run.invoker.
gcloud beta services identity create --service=iap.googleapis.com --project "${PROJECT}" >/dev/null 2>&1 || true
gcloud run services add-iam-policy-binding "${SERVICE}" --project "${PROJECT}" --region "${REGION}" \
  --member "serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-iap.iam.gserviceaccount.com" \
  --role roles/run.invoker --quiet >/dev/null
echo "   IAP service agent may invoke the service"

for member in "${MEMBERS[@]}"; do
  gcloud beta iap web add-iam-policy-binding --project "${PROJECT}" --region "${REGION}" \
    --resource-type=cloud-run --service "${SERVICE}" \
    --member "${member}" --role roles/iap.httpsResourceAccessor --quiet >/dev/null
  echo "   access granted to ${member}"
done
echo ">> open $(gcloud run services describe "${SERVICE}" --project "${PROJECT}" --region "${REGION}" --format='value(status.url)')"
