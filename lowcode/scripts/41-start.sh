#!/usr/bin/env bash
# Starts the low-code variant again after 40-stop.sh. Idempotent.
# STANDING COST while started: Cloud SQL db-f1-micro, about 10 USD per month; Cloud Run
# only while requests are served (an open editor tab counts as requests all the time).
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh

gcloud sql instances patch "${SQL_INSTANCE}" --project="${PROJECT}" --activation-policy=ALWAYS --quiet >/dev/null
echo ">> Cloud SQL instance ${SQL_INSTANCE}: started"

gcloud run services update "${SERVICE}" --project="${PROJECT}" --region="${REGION}" \
  --ingress=all --quiet >/dev/null
echo ">> Cloud Run service ${SERVICE}: reachable again (behind IAP); the first request takes about two minutes"
