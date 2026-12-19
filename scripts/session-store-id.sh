#!/usr/bin/env bash
# Prints the resource ID of the Agent Runtime instance that only holds sessions (for
# code that runs outside Agent Runtime, such as the Slack bot on Cloud Run), creating
# the instance first if it does not exist. Idempotent.
#
# The managed Sessions service stores sessions under an Agent Runtime instance. The
# instance needs no code: an empty one is a session store. A separate one is used on
# purpose: sessions are deleted together with their instance, so a store shared with a
# deployed agent would lose the bot's dialogues when that agent is removed.
#
# Cost: nothing is deployed in it; sessions are billed by use (storage and operations).
#
# Uses the REST API directly: the resource is still called `reasoningEngines`.

QUIET=1 source "$(dirname "$0")/env.sh"

DISPLAY_NAME="${SESSION_STORE_NAME:-slack-bot-sessions}"
API="https://${REGION}-aiplatform.googleapis.com/v1"
PARENT="projects/${PROJECT_ID}/locations/${REGION}"
AUTH="Authorization: Bearer $(gcloud auth print-access-token)"

# Python is used as a JSON parser to avoid depending on jq.
# Prints the id of the instance with that name, or nothing if there is none. A listing
# that fails must stop the script: read as "no such instance" it would create a second,
# empty store and the bot would lose its dialogues. All pages are read for the same reason.
find_id() {
  local token="" page ids=""
  while :; do
    page="$(curl -sS --fail-with-body -G -H "${AUTH}" --data-urlencode "pageSize=100" \
      ${token:+--data-urlencode "pageToken=${token}"} "${API}/${PARENT}/reasoningEngines")" || {
      echo "Could not list the Agent Runtime instances: ${page}" >&2
      return 1
    }
    ids+="$(python -c '
import json, sys
for e in json.load(sys.stdin).get("reasoningEngines", []):
    if e.get("displayName") == sys.argv[1]:
        print(e["name"].split("/")[-1])
' "${DISPLAY_NAME}" <<<"${page}" | tr -d '\r')"$'\n'
    token="$(python -c 'import json, sys; print(json.load(sys.stdin).get("nextPageToken", ""))' <<<"${page}" | tr -d '\r')"
    [[ -n "${token}" ]] || break
  done
  ids="$(grep -v '^$' <<<"${ids}" || true)"
  if [[ "$(grep -c . <<<"${ids}" || true)" -gt 1 ]]; then
    echo "More than one instance named '${DISPLAY_NAME}': $(tr '\n' ' ' <<<"${ids}")" >&2
    return 1
  fi
  echo "${ids}"
}

ID="$(find_id)"
if [[ -z "${ID}" ]]; then
  echo ">> creating the session store '${DISPLAY_NAME}'" >&2
  BODY="$(python -c 'import json,sys; print(json.dumps({"displayName": sys.argv[1], "description": "Holds ADK sessions only; no code is deployed here."}))' "${DISPLAY_NAME}")"
  curl -sS --fail-with-body -X POST -H "${AUTH}" -H "Content-Type: application/json" \
    -d "${BODY}" "${API}/${PARENT}/reasoningEngines" >/dev/null
  # Creation is a long-running operation; the instance is listed once it is done.
  for _ in $(seq 1 30); do
    ID="$(find_id)"
    [[ -n "${ID}" ]] && break
    sleep 5
  done
  [[ -n "${ID}" ]] || { echo "The session store did not appear within 150 seconds" >&2; exit 1; }
fi
echo "${ID}"
