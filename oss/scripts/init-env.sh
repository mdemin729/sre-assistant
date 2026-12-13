#!/usr/bin/env bash
# Creates or completes oss/.env with random local secrets (git-ignored).
# Idempotent: values that already exist are kept (so data volumes stay readable), only
# missing variables are added.
#
# These are credentials of local containers only. The one real credential involved is
# your gcloud Application Default Credentials file: it is NOT copied anywhere, the
# LiteLLM container mounts it read-only from its usual location.
set -euo pipefail
cd "$(dirname "$0")/.."
touch .env

rnd() { openssl rand -hex "${1:-16}"; }
get() { grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }
# set_default NAME VALUE: append NAME=VALUE unless NAME is already in .env
set_default() { if ! grep -qE "^$1=" .env; then echo "$1=$2" >> .env; fi; }

# Where gcloud keeps ADC: %APPDATA%\gcloud on Windows, ~/.config/gcloud elsewhere.
if [[ -n "${APPDATA:-}" ]]; then ADC_DIR="$(cygpath -m "${APPDATA}")/gcloud"; else ADC_DIR="${HOME}/.config/gcloud"; fi
if [[ ! -f "${ADC_DIR}/application_default_credentials.json" ]]; then
  echo "No ADC file in ${ADC_DIR}. Run: gcloud auth application-default login" >&2
  exit 1
fi

# --- model provider (the only cloud dependency) ---
set_default GOOGLE_CLOUD_PROJECT "${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
set_default ADC_FILE "${ADC_DIR}/application_default_credentials.json"

# --- LiteLLM (model gateway) ---
set_default LITELLM_MASTER_KEY "sk-$(rnd 24)"
set_default LITELLM_SALT_KEY "sk-$(rnd 24)"          # encrypts keys stored in its DB
set_default LITELLM_UI_PASSWORD "$(rnd 12)"           # admin UI at :4000/ui, user "admin"

# --- Langflow ---
set_default LANGFLOW_SUPERUSER admin
set_default LANGFLOW_SUPERUSER_PASSWORD "$(rnd 12)"
# Langflow encrypts stored credentials with Fernet: the key must be 32 bytes in
# url-safe base64, not hex.
set_default LANGFLOW_SECRET_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
# API key for running flows; Langflow takes it from the environment (see compose).
set_default LANGFLOW_API_KEY "sk-$(rnd 24)"
set_default APP_DB_PASSWORD "$(rnd)"

# --- Grafana ---
set_default GRAFANA_ADMIN_PASSWORD "$(rnd 12)"
# A Viewer account for the agent's MCP server (created by scripts/setup.sh).
set_default GRAFANA_AGENT_PASSWORD "$(rnd 12)"

# --- Langfuse (variable names are those of langfuse/docker-compose.yml) ---
set_default TELEMETRY_ENABLED false
set_default POSTGRES_PASSWORD "$(rnd)"
set_default DATABASE_URL "postgresql://postgres:$(get POSTGRES_PASSWORD)@postgres:5432/postgres"
set_default SALT "$(rnd)"
set_default ENCRYPTION_KEY "$(rnd 32)"
set_default NEXTAUTH_SECRET "$(rnd)"
set_default CLICKHOUSE_PASSWORD "$(rnd)"
set_default REDIS_AUTH "$(rnd)"
set_default MINIO_ROOT_PASSWORD "$(rnd)"
set_default LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY "$(get MINIO_ROOT_PASSWORD)"
set_default LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY "$(get MINIO_ROOT_PASSWORD)"
set_default LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY "$(get MINIO_ROOT_PASSWORD)"
# Headless initialisation: organisation, project, API keys and the first user.
set_default LANGFUSE_INIT_ORG_ID sre
set_default LANGFUSE_INIT_ORG_NAME SRE
set_default LANGFUSE_INIT_PROJECT_ID sre-assistant
set_default LANGFUSE_INIT_PROJECT_NAME sre-assistant
set_default LANGFUSE_INIT_PROJECT_PUBLIC_KEY "pk-lf-$(rnd)"
set_default LANGFUSE_INIT_PROJECT_SECRET_KEY "sk-lf-$(rnd)"
set_default LANGFUSE_INIT_USER_EMAIL admin@example.com
set_default LANGFUSE_INIT_USER_NAME admin
set_default LANGFUSE_INIT_USER_PASSWORD "$(rnd 12)"

echo "$(pwd)/.env has $(grep -cE '^[A-Z_]+=' .env) variables"
