#!/usr/bin/env bash
# Builds the Langflow, LiteLLM and collector images with Cloud Build and pushes them
# to Artifact Registry. The tag is the git commit, so a deploy names exactly what runs.
# .gcloudignore keeps lowcode/.env out of the upload. The build identity is the
# run-builder service account created by scripts/05-setup-build-sa.sh of the root project.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh
TAG="${1:-$(git rev-parse --short HEAD)}"
gcloud builds submit . --project "${PROJECT}" --region "${REGION}" --config cloud/cloudbuild.yaml \
  --substitutions "_IMAGES=${IMAGES},_TAG=${TAG}" \
  --service-account "projects/${PROJECT}/serviceAccounts/run-builder@${PROJECT}.iam.gserviceaccount.com" --quiet
echo "${TAG}" > cloud/.image-tag.local
echo ">> images ${IMAGES}/{langflow,litellm,otel}:${TAG}. Next: bash scripts/32-deploy.sh"
