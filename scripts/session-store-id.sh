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
find_id() {
  curl -sS -H "${AUTH}" "${API}/${PARENT}/reasoningEngines" | python -c '
import json, sys
ids = [e["name"].split("/")[-1] for e in json.load(sys.stdin).get("reasoningEngines", []) if e.get("displayName") == sys.argv[1]]
if len(ids) > 1:
    sys.exit(f"More than one instance named {sys.argv[1]!r}: {ids}")
print(ids[0] if ids else "")
' "${DISPLAY_NAME}"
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
