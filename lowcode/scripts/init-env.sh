#!/usr/bin/env bash
# Creates or completes lowcode/.env with random local secrets (git-ignored).
# Idempotent: existing values are kept, only missing variables are added.
#
# The only real credential involved is your gcloud Application Default Credentials
# file. It is NOT copied anywhere: containers mount it read-only from its usual place.
set -euo pipefail
cd "$(dirname "$0")/.."
touch .env

rnd() { openssl rand -hex "${1:-16}"; }
set_default() { if ! grep -qE "^$1=" .env; then echo "$1=$2" >> .env; fi; }

if [[ -n "${APPDATA:-}" ]]; then ADC_DIR="$(cygpath -m "${APPDATA}")/gcloud"; else ADC_DIR="${HOME}/.config/gcloud"; fi
if [[ ! -f "${ADC_DIR}/application_default_credentials.json" ]]; then
  echo "No ADC file in ${ADC_DIR}. Run: gcloud auth application-default login" >&2
  exit 1
fi

set_default GOOGLE_CLOUD_PROJECT "${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
set_default ADC_FILE "${ADC_DIR}/application_default_credentials.json"
set_default DB_PASSWORD "$(rnd)"
set_default LITELLM_MASTER_KEY "sk-$(rnd 24)"
set_default LANGFLOW_SUPERUSER admin
set_default LANGFLOW_SUPERUSER_PASSWORD "$(rnd 12)"
# Fernet key: 32 bytes in url-safe base64 (not hex).
set_default LANGFLOW_SECRET_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
set_default LANGFLOW_API_KEY "sk-$(rnd 24)"

echo "$(pwd)/.env has $(grep -cE '^[A-Z_]+=' .env) variables"
