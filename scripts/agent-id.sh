#!/usr/bin/env bash
# Prints the resource ID of the deployed agent (looked up by display name), so that no
# script has to hard-code it. With --list prints "id  displayName" for all agents.
#
# Uses the REST API directly: the resource is still called `reasoningEngines`.

QUIET=1 source "$(dirname "$0")/env.sh"

DISPLAY_NAME="${AGENT_DISPLAY_NAME:-sre-assistant}"
URL="https://${REGION}-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines"

# Python is used as a JSON parser to avoid depending on jq.
curl -sS -H "Authorization: Bearer $(gcloud auth print-access-token)" "${URL}" \
  | python -c '
import json, sys
name, mode = sys.argv[1], sys.argv[2]
engines = json.load(sys.stdin).get("reasoningEngines", [])
if mode == "--list":
    for e in engines:
        print(e["name"].split("/")[-1], e.get("displayName", ""), sep="  ")
    sys.exit(0)
ids = [e["name"].split("/")[-1] for e in engines if e.get("displayName") == name]
if len(ids) != 1:
    sys.exit(f"Expected exactly one agent named {name!r}, found {len(ids)}")
print(ids[0])
' "${DISPLAY_NAME}" "${1:-}"
