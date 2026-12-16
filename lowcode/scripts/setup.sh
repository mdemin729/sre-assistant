#!/usr/bin/env bash
# Imports the demo flows from flows/ into Langflow. Idempotent: a flow that already
# exists is left alone (it may have been edited in the UI) unless --replace is given.
#   bash scripts/setup.sh [--replace]
# For the Cloud Run deployment, start `gcloud run services proxy lowcode --port 7862`
# and run:  TARGET=cloud bash scripts/setup.sh [--replace]
# The admin password is then read from Secret Manager into memory, not from .env.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
REPLACE="${1:-}"
if [[ "${TARGET:-local}" == "cloud" ]]; then
  source scripts/cloud-env.sh
  LANGFLOW=http://localhost:7862
  LANGFLOW_SUPERUSER=admin
  LANGFLOW_SUPERUSER_PASSWORD="$(gcloud secrets versions access latest --secret lowcode-superuser-password --project "${PROJECT}")"
else
  LANGFLOW=http://localhost:7861
fi

printf '>> waiting for Langflow '
until curl -sf "${LANGFLOW}/health" >/dev/null; do printf '.'; sleep 5; done; echo ok

TOKEN="$(curl -sS -X POST "${LANGFLOW}/api/v1/login" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode "username=${LANGFLOW_SUPERUSER}" \
  --data-urlencode "password=${LANGFLOW_SUPERUSER_PASSWORD}" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
AUTH=(-H "Authorization: Bearer ${TOKEN}" -H 'Content-Type: application/json')

for file in flows/*.flow.json; do
  name="$(basename "${file}" .flow.json)"
  id="$(curl -sS "${AUTH[@]}" "${LANGFLOW}/api/v1/flows/?get_all=true" \
    | python -c 'import json,sys; print(next((f["id"] for f in json.load(sys.stdin) if f.get("endpoint_name")==sys.argv[1]), ""))' "${name}")"
  if [[ -n "${id}" && "${REPLACE}" != "--replace" ]]; then
    echo ">> flow ${name} already exists (edited in the UI? use --replace to overwrite)"
    continue
  fi
  if [[ -n "${id}" ]]; then curl -sSf -X DELETE "${AUTH[@]}" "${LANGFLOW}/api/v1/flows/${id}" >/dev/null; fi
  curl -sSf -X POST "${AUTH[@]}" "${LANGFLOW}/api/v1/flows/" --data-binary "@${file}" >/dev/null
  echo ">> flow ${name} imported"
done

cat <<INFO

Flows imported into ${LANGFLOW}.
Local: http://localhost:7861, user admin, password LANGFLOW_SUPERUSER_PASSWORD in lowcode/.env
INFO
