#!/usr/bin/env bash
# Stage 0. Enables the APIs the demo needs. Idempotent: safe to re-run.
# Enabling an API costs nothing by itself.

source "$(dirname "$0")/env.sh"

APIS=(
  aiplatform.googleapis.com            # Agent Platform: Agent Runtime, Sessions, Memory Bank, Gemini
  cloudresourcemanager.googleapis.com  # required by the ADK deployment docs
  storage.googleapis.com               # staging bucket for agent deployment
  run.googleapis.com                   # Cloud Run: patient and web
  cloudbuild.googleapis.com            # container builds for `gcloud run deploy --source`
  artifactregistry.googleapis.com      # stores the built images
  cloudscheduler.googleapis.com        # load generator
  logging.googleapis.com               # logs + the remote Cloud Logging MCP server
  monitoring.googleapis.com            # metrics + the remote Cloud Monitoring MCP server
  cloudtrace.googleapis.com            # agent traces
  telemetry.googleapis.com             # OpenTelemetry (OTLP) ingestion from the agent
  iam.googleapis.com                   # service accounts
  apphub.googleapis.com                # the Agent Platform console refuses to open an agent's pages without it
)

# One call for the whole list (bash drops the comments inside the array itself).
gcloud services enable "${APIS[@]}" --project="${PROJECT_ID}"

echo ">> Enabled APIs from the list:"
gcloud services list --enabled --project="${PROJECT_ID}" --format='value(config.name)' \
  | grep -xE "$(IFS='|'; echo "${APIS[*]}")" | sort
