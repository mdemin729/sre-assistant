#!/usr/bin/env bash
# Creates the service account used by Cloud Build when deploying Cloud Run services from
# source (`gcloud run deploy --source`). Idempotent. Called by the deploy scripts.
#
# roles/run.builder ("Cloud Run Builder") is the predefined role for exactly this: read
# the uploaded sources, write build logs, push the image to Artifact Registry.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
QUIET=1 source "${SCRIPT_DIR}/env.sh"

BUILD_SA="run-builder"
BUILD_SA_EMAIL="${BUILD_SA}@${PROJECT_ID}.iam.gserviceaccount.com"

if ! gcloud iam service-accounts describe "${BUILD_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${BUILD_SA}" --project="${PROJECT_ID}" \
    --display-name="Cloud Build identity for Cloud Run source deploys"
  sleep 15  # a new service account takes a few seconds to become usable
fi

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${BUILD_SA_EMAIL}" --role="roles/run.builder" \
  --condition=None --quiet >/dev/null
echo ">> build service account: ${BUILD_SA_EMAIL} (roles/run.builder)" >&2
