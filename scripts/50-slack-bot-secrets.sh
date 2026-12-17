#!/usr/bin/env bash
# Stores the two Slack tokens of the ADK Slack bot in Secret Manager.
#
# Run it yourself in an interactive terminal (from PowerShell: scripts\sh 50-slack-bot-secrets.sh).
# It asks for the tokens (input is not echoed) and adds each as a new version of its
# secret. Nothing is written to a file, printed, or kept in shell history. Press Enter
# to keep a token as it is.
#
# Where the values are (api.slack.com/apps -> the app):
#   app-level token  xapp-...  Basic Information -> App-Level Tokens (scope connections:write)
#   bot token        xoxb-...  OAuth & Permissions -> Bot User OAuth Token
#
# The bot reads them by name at start (adk_components.Secret): locally with your
# gcloud login, in Cloud Run with the service account of the service.
set -euo pipefail
source "$(dirname "$0")/env.sh"

gcloud services enable secretmanager.googleapis.com --project "${PROJECT_ID}" >/dev/null

store() {  # store <secret name> <expected prefix> <prompt>
  local name=$1 prefix=$2 value
  read -rsp "$3 (Enter to keep): " value; echo
  [[ -n "${value}" ]] || { echo ">> ${name}: unchanged"; return; }
  [[ "${value}" == ${prefix}* ]] || { echo "This does not look like a ${prefix}... token; nothing stored." >&2; exit 1; }
  gcloud secrets describe "${name}" --project "${PROJECT_ID}" >/dev/null 2>&1 \
    || gcloud secrets create "${name}" --project "${PROJECT_ID}" --replication-policy=automatic >/dev/null
  printf '%s' "${value}" | gcloud secrets versions add "${name}" --project "${PROJECT_ID}" --data-file=- >/dev/null
  echo ">> ${name}: new version stored"
}

store slack-bot-app-token xapp- "Slack app-level token (xapp-...)"
store slack-bot-bot-token xoxb- "Slack bot token (xoxb-...)"
