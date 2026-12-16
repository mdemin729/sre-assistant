#!/usr/bin/env bash
# Registers the Slack and Jira OAuth apps with the cloud Langflow.
#
# Run it yourself in an interactive terminal:   bash scripts/34-oauth-registrations.sh
# It asks for the client id and client secret of each app (input is not echoed), builds
# Langflow's registration JSON in memory and stores it as a new version of the Secret
# Manager secret lowcode-oauth-registrations. Nothing is written to a file, printed, or
# kept in shell history. Press Enter at a client id to skip that provider.
#
# Afterwards: bash scripts/32-deploy.sh   (the service reads secrets at start)
#
# Where the values are:
#   Slack: api.slack.com/apps -> your app -> Basic Information -> App Credentials
#   Jira:  developer.atlassian.com/console/myapps -> your app -> Settings
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/cloud-env.sh
URL="$(gcloud run services describe "${SERVICE}" --project "${PROJECT}" --region "${REGION}" --format='value(status.url)')"
JIRA_CLOUD_ID="$(grep -E '^LANGFLOW_JIRA_CLOUD_ID=' .env | cut -d= -f2- || true)"

echo "Callback URLs that must be registered in the apps:"
echo "  Slack: ${URL}/api/v1/connections/oauth/slack/callback"
echo "  Jira:  ${URL}/api/v1/connections/oauth/jira/callback"
echo
read -rp  "Slack client id (Enter to skip): " SLACK_ID
if [[ -n "${SLACK_ID}" ]]; then read -rsp "Slack client secret: " SLACK_SECRET; echo; fi
read -rp  "Jira client id (Enter to skip): " JIRA_ID
if [[ -n "${JIRA_ID}" ]]; then read -rsp "Jira client secret: " JIRA_SECRET; echo; fi

export URL JIRA_CLOUD_ID SLACK_ID SLACK_SECRET="${SLACK_SECRET:-}" JIRA_ID JIRA_SECRET="${JIRA_SECRET:-}"
# Scopes are the ones Langflow 1.14's Slack and Jira nodes declare (capabilities.v1.json).
python - <<'PY' | gcloud secrets versions add lowcode-oauth-registrations --project "${PROJECT}" --data-file=- >/dev/null
import json, os
env, url, out = os.environ, os.environ["URL"], {}
if env["SLACK_ID"]:
    base = {"provider": "slack", "client_id": env["SLACK_ID"], "client_secret": env["SLACK_SECRET"],
            "redirect_uri": f"{url}/api/v1/connections/oauth/slack/callback"}
    # Acting as the signed-in person: search, read threads, send, canvases.
    out["slack-user"] = {**base, "profile": "user", "scopes": [
        "search:read", "channels:history", "groups:history", "im:history", "mpim:history", "chat:write", "canvases:write"]}
    # Acting as the app's bot user: post, react, list channel members.
    out["slack-bot"] = {**base, "profile": "bot", "scopes": ["chat:write", "reactions:write", "channels:read"]}
if env["JIRA_ID"]:
    if not env["JIRA_CLOUD_ID"]:
        raise SystemExit("LANGFLOW_JIRA_CLOUD_ID is missing in lowcode/.env")
    out["jira"] = {"provider": "jira", "profile": "user", "client_id": env["JIRA_ID"], "client_secret": env["JIRA_SECRET"],
                   "redirect_uri": f"{url}/api/v1/connections/oauth/jira/callback", "tenant": env["JIRA_CLOUD_ID"],
                   "scopes": ["offline_access", "read:jira-user", "read:jira-work", "write:jira-work"]}
print(json.dumps(out), end="")
PY
echo ">> stored registrations: $( [[ -n "${SLACK_ID}" ]] && echo 'slack-user slack-bot ' )$( [[ -n "${JIRA_ID}" ]] && echo jira )"
echo ">> next: bash scripts/32-deploy.sh"
