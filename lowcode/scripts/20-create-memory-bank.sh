#!/usr/bin/env bash
# Creates a standalone Agent Platform instance that only serves as a Memory Bank for the
# Langflow workbench: no agent code is deployed to it, so there is no runtime charge
# (stored memories are billed per GiB-month). Idempotent: reuses the instance with the
# same display name. Writes its resource name to lowcode/.env as MEMORY_BANK.
#
# Authentication: gcloud. No keys.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
LOCATION="${MEMORY_LOCATION:-us-central1}"
NAME="lowcode-memory"
API="https://${LOCATION}-aiplatform.googleapis.com/v1beta1"
PARENT="projects/${GOOGLE_CLOUD_PROJECT}/locations/${LOCATION}"
AUTH=(-H "Authorization: Bearer $(gcloud auth print-access-token)" -H "x-goog-user-project: ${GOOGLE_CLOUD_PROJECT}" -H 'Content-Type: application/json')

find_engine() {
  curl -sS "${AUTH[@]}" "${API}/${PARENT}/reasoningEngines?pageSize=100" \
    | python -c 'import json,sys; print(next((e["name"] for e in json.load(sys.stdin).get("reasoningEngines", []) if e.get("displayName")==sys.argv[1]), ""))' "${NAME}"
}

ENGINE="$(find_engine)"
if [[ -z "${ENGINE}" ]]; then
  echo ">> creating ${NAME} in ${PARENT}"
  curl -sSf -X POST "${AUTH[@]}" "${API}/${PARENT}/reasoningEngines" \
    -d "{\"displayName\": \"${NAME}\", \"description\": \"Memory Bank of the Langflow low-code workbench (no agent code)\"}" >/dev/null
  for _ in $(seq 1 30); do ENGINE="$(find_engine)"; [[ -n "${ENGINE}" ]] && break; sleep 5; done
fi
[[ -n "${ENGINE}" ]] || { echo "instance was not created" >&2; exit 1; }
echo ">> ${ENGINE}"

if grep -qE '^MEMORY_BANK=' .env; then
  sed -i "s|^MEMORY_BANK=.*|MEMORY_BANK=${ENGINE}|" .env
else
  echo "MEMORY_BANK=${ENGINE}" >> .env
fi
echo ">> MEMORY_BANK written to lowcode/.env (restart langflow: docker compose up -d)"
