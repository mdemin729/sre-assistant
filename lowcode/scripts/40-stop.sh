#!/usr/bin/env bash
# Stops the low-code variant without deleting anything. Idempotent. Undo: 41-start.sh.
#
#   * Cloud Run service: closed to requests from outside (ingress internal). Cloud Run
#     has no "stop"; a service that receives no requests scales to zero and costs
#     nothing. This matters because an open browser tab with the flow editor polls
#     Langflow once a minute, which alone keeps an instance (5.5 vCPU) running and
#     billed around the clock.
#   * Cloud SQL instance: stopped (activation policy NEVER). Its 10 GB disk is still
#     billed, about 2 USD per month; the flows, users and chat history stay in it.
#
# Not touched: the Memory Bank instance, the secrets, the images (no standing charge
# worth naming).
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh

gcloud run services update "${SERVICE}" --project="${PROJECT}" --region="${REGION}" \
  --ingress=internal --min=0 --quiet >/dev/null
echo ">> Cloud Run service ${SERVICE}: ingress internal (unreachable from outside), scales to zero"

gcloud sql instances patch "${SQL_INSTANCE}" --project="${PROJECT}" --activation-policy=NEVER --quiet >/dev/null
echo ">> Cloud SQL instance ${SQL_INSTANCE}: stopped"
