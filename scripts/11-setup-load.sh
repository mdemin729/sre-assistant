#!/usr/bin/env bash
# Stage 3. Load generator: Cloud Scheduler jobs that call the patient. Idempotent.
#
#   patient-ok     every minute      GET /ok
#   patient-slow   every minute      GET /slow
#   patient-error  every 10 minutes  GET /error   (a small steady background of 5xx)
#
# The patient is private, so each job authenticates with an OIDC token of a dedicated
# service account that is allowed to invoke this one service and nothing else.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

SERVICE="patient"
INVOKER_SA="patient-invoker"
INVOKER_SA_EMAIL="${INVOKER_SA}@${PROJECT_ID}.iam.gserviceaccount.com"

URL="$(gcloud run services describe "${SERVICE}" --project="${PROJECT_ID}" --region="${REGION}" --format='value(status.url)')"

if ! gcloud iam service-accounts describe "${INVOKER_SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${INVOKER_SA}" --project="${PROJECT_ID}" \
    --display-name="Cloud Scheduler -> patient invoker"
  sleep 10  # a new service account takes a few seconds to become usable in IAM bindings
fi

# The role is granted on the service, not on the project: the narrowest possible scope.
gcloud run services add-iam-policy-binding "${SERVICE}" \
  --project="${PROJECT_ID}" --region="${REGION}" \
  --member="serviceAccount:${INVOKER_SA_EMAIL}" --role="roles/run.invoker" \
  --quiet >/dev/null

upsert_job() {
  local name="$1" schedule="$2" path="$3"
  local verb="create"
  if gcloud scheduler jobs describe "${name}" --project="${PROJECT_ID}" --location="${REGION}" >/dev/null 2>&1; then
    verb="update"
  fi
  gcloud scheduler jobs "${verb}" http "${name}" \
    --project="${PROJECT_ID}" --location="${REGION}" \
    --schedule="${schedule}" \
    --uri="${URL}${path}" --http-method=GET \
    --oidc-service-account-email="${INVOKER_SA_EMAIL}" \
    --oidc-token-audience="${URL}" \
    --attempt-deadline=30s \
    --quiet >/dev/null
  echo ">> ${verb}d job ${name}: '${schedule}' GET ${path}"
}

upsert_job patient-ok    "* * * * *"    /ok
upsert_job patient-slow  "* * * * *"    /slow
upsert_job patient-error "*/10 * * * *" /error

gcloud scheduler jobs list --project="${PROJECT_ID}" --location="${REGION}" \
  --format='table(name.basename(), schedule, state, httpTarget.uri)'
