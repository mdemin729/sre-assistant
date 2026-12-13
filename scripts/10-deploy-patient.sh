#!/usr/bin/env bash
# Stage 3. Deploys the patient service to Cloud Run. Idempotent.
#
# - private: no unauthenticated access; callers need roles/run.invoker
# - smallest size, scale to zero, at most one instance (the fault mode lives in memory)
# - runs as its own service account that has no roles at all (it only writes to stdout)

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

SERVICE="patient"
RUN_SA="patient-run"
RUN_SA_EMAIL="${RUN_SA}@${PROJECT_ID}.iam.gserviceaccount.com"

# Build identity. `gcloud run deploy --source` builds the image with Cloud Build. In a
# new project the default Compute Engine service account that Cloud Build would use has
# no roles, so the build fails. Instead of granting roles to that shared default
# account, builds run as a dedicated account with the one role meant for this purpose.
bash "${SCRIPT_DIR}/05-setup-build-sa.sh"
BUILD_SA_EMAIL="run-builder@${PROJECT_ID}.iam.gserviceaccount.com"

# Create the runtime service account if it does not exist yet.
if ! gcloud iam service-accounts describe "${RUN_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${RUN_SA}" --project="${PROJECT_ID}" \
    --display-name="patient service runtime (no roles)"
  sleep 15  # a new service account takes a few seconds to become usable
fi

# --source: Cloud Build builds the Dockerfile and stores the image in Artifact Registry.
gcloud run deploy "${SERVICE}" \
  --project="${PROJECT_ID}" --region="${REGION}" \
  --source="${SCRIPT_DIR}/../patient" \
  --service-account="${RUN_SA_EMAIL}" \
  --build-service-account="projects/${PROJECT_ID}/serviceAccounts/${BUILD_SA_EMAIL}" \
  --no-allow-unauthenticated \
  --cpu=1 --memory=256Mi \
  --min-instances=0 --max-instances=1 \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=${PROJECT_ID}" \
  --quiet

echo ">> URL: $(gcloud run services describe "${SERVICE}" --project="${PROJECT_ID}" --region="${REGION}" --format='value(status.url)')"
