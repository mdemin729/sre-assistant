#!/usr/bin/env bash
# Google Cloud resources for the Langflow workbench. Idempotent: every step checks
# before creating. Authentication: gcloud only. Secrets are generated here and piped
# straight into Secret Manager; they never touch a file.
#
# STANDING COST: Cloud SQL db-f1-micro with 10 GB, about 10 USD per month while running
# (stop it with: gcloud sql instances patch lowcode-db --activation-policy=NEVER).
# Everything else is pay-per-use or free at this size.
#
# Every role granted here is listed with its reason in lowcode/docs/IAM.md.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh

echo ">> APIs"
gcloud services enable --project "${PROJECT}" \
  run.googleapis.com sqladmin.googleapis.com secretmanager.googleapis.com iap.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com aiplatform.googleapis.com \
  bigquery.googleapis.com telemetry.googleapis.com drive.googleapis.com docs.googleapis.com

echo ">> Artifact Registry repository ${REPO}"
gcloud artifacts repositories describe "${REPO}" --location "${REGION}" --project "${PROJECT}" >/dev/null 2>&1 \
  || gcloud artifacts repositories create "${REPO}" --repository-format=docker --location "${REGION}" \
       --project "${PROJECT}" --description "Images of the Langflow workbench"

echo ">> service account ${SA}"
gcloud iam service-accounts describe "${SA}" --project "${PROJECT}" >/dev/null 2>&1 \
  || gcloud iam service-accounts create "${SA_NAME}" --project "${PROJECT}" \
       --display-name "Langflow workbench runtime"

grant() {  # grant ROLE: project-level role for the runtime service account
  gcloud projects add-iam-policy-binding "${PROJECT}" --member "serviceAccount:${SA}" --role "$1" \
    --condition=None --quiet >/dev/null
  echo "   $1"
}
echo ">> project roles for ${SA}"
grant roles/aiplatform.user                    # Gemini on Vertex AI, Memory Bank
grant roles/bigquery.jobUser                   # run queries (billed to this project)
grant roles/cloudsql.client                    # connect to the Langflow database
grant roles/telemetry.writer                   # traces, metrics, logs over OTLP
grant roles/monitoring.metricWriter            # OTLP metrics land in Cloud Monitoring
grant roles/logging.logWriter                  # container logs
grant roles/serviceusage.serviceUsageConsumer  # name this project as quota project in API calls

secret() {  # secret NAME VALUE: create once, never overwrite (data must stay readable)
  if gcloud secrets describe "$1" --project "${PROJECT}" >/dev/null 2>&1; then
    echo "   $1 exists"
  else
    printf '%s' "$2" | gcloud secrets create "$1" --project "${PROJECT}" --replication-policy=automatic --data-file=- >/dev/null
    echo "   $1 created"
  fi
  gcloud secrets add-iam-policy-binding "$1" --project "${PROJECT}" --member "serviceAccount:${SA}" \
    --role roles/secretmanager.secretAccessor --quiet >/dev/null
}
rnd() { openssl rand -hex "${1:-16}"; }

echo ">> Cloud SQL instance ${SQL_INSTANCE} (takes about 10 minutes the first time)"
if ! gcloud sql instances describe "${SQL_INSTANCE}" --project "${PROJECT}" >/dev/null 2>&1; then
  gcloud sql instances create "${SQL_INSTANCE}" --project "${PROJECT}" --region "${REGION}" \
    --database-version=POSTGRES_17 --edition=enterprise --tier=db-f1-micro \
    --storage-type=HDD --storage-size=10 --no-storage-auto-increase \
    --availability-type=zonal --no-backup --quiet
fi
gcloud sql databases describe langflow --instance "${SQL_INSTANCE}" --project "${PROJECT}" >/dev/null 2>&1 \
  || gcloud sql databases create langflow --instance "${SQL_INSTANCE}" --project "${PROJECT}" --quiet

echo ">> secrets"
# The database password exists only inside the connection URL secret. If that secret
# is missing, a new password is set on the database user and stored.
if ! gcloud secrets describe lowcode-database-url --project "${PROJECT}" >/dev/null 2>&1; then
  DB_PASSWORD="$(rnd 24)"
  if gcloud sql users list --instance "${SQL_INSTANCE}" --project "${PROJECT}" --format='value(name)' | grep -qx langflow; then
    gcloud sql users set-password langflow --instance "${SQL_INSTANCE}" --project "${PROJECT}" --password "${DB_PASSWORD}" --quiet
  else
    gcloud sql users create langflow --instance "${SQL_INSTANCE}" --project "${PROJECT}" --password "${DB_PASSWORD}" --quiet
  fi
  # Cloud Run exposes the instance as a unix socket under /cloudsql/<connection name>.
  secret lowcode-database-url "postgresql://langflow:${DB_PASSWORD}@/langflow?host=/cloudsql/${SQL_CONNECTION}"
  unset DB_PASSWORD
else
  secret lowcode-database-url ""
fi
secret lowcode-secret-key "$(openssl rand -base64 32 | tr '+/' '-_')"   # Fernet key for stored credentials
secret lowcode-superuser-password "$(rnd 12)"
secret lowcode-api-key "sk-$(rnd 24)"
secret lowcode-litellm-key "sk-$(rnd 24)"
# OAuth apps of Slack and Jira for Langflow Connections; filled in by the owner with
# scripts/34-oauth-registrations.sh. Starts as an empty JSON object.
secret lowcode-oauth-registrations "{}"

echo ">> Memory Bank instance"
bash scripts/20-create-memory-bank.sh | grep '>> projects' || true

echo ">> done. Next: bash scripts/31-build-images.sh"
