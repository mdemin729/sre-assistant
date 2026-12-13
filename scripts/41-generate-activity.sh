#!/usr/bin/env bash
# Stage 7. Generates a handful of dialogues so that there is something to look at in
# sessions, traces, logs, audit logs and Memory Bank (see docs/TOUR.md).
# Takes about 5 minutes. Safe to re-run; each run adds new sessions.
#
# The user ids are free-form labels (the platform does not verify them); the real
# caller in audit logs is whoever runs this script, or the web chat's service account.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
QUIET=1 source "${SCRIPT_DIR}/env.sh"

ask() {  # ask USER "question" [session] -> prints the answer, remembers the session id
  local out
  out="$(USER_ID="$1" bash "${SCRIPT_DIR}/ask.sh" "$2" "${3:-}" 2>&1)"
  LAST_SESSION="$(grep -o 'session=[0-9]*' <<<"${out}" | head -1 | cut -d= -f2)"
  echo "---- $1 (session ${LAST_SESSION}): $2"
  tail -n 6 <<<"${out}" | cut -c1-300
}

# 1. Runbooks only.
ask alice@example.com "How do I roll back a bad Cloud Run revision? Short answer."

# 2. Healthy state: logs and metrics.
ask bob@example.com "Is patient healthy? Check logs and the request count metric for the last 15 minutes."

# 3. A tool error: an invalid Logging filter makes the MCP server reject the call.
ask carol@example.com 'Call list_log_entries once with this exact filter and report what happens, do not fix it: severity>>ERROR(('

# 4. An incident: errors on, wait for the logs to fill, investigate, fix, record.
bash "${SCRIPT_DIR}/fault.sh" errors
echo ">> waiting 2.5 minutes for failing requests to accumulate"
sleep 150
ask dave@example.com "patient is failing. What is going on and have we seen it before?"
bash "${SCRIPT_DIR}/fault.sh" off
ask dave@example.com "I ran scripts/fault.sh off and it recovered. Record the investigation." "${LAST_SESSION}"

# 5. Memory only, another user.
ask erin@example.com "What do we know about past incidents on patient?"

# 6. Through the web chat: the caller of the agent is the web-chat service account,
#    the user id is the email from the caller's ID token.
WEB_URL="$(gcloud run services describe web --project="${PROJECT_ID}" --region="${REGION}" --format='value(status.url)')"
echo "---- web chat"
curl -sS -X POST "${WEB_URL}/api/chat" -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  -H "Content-Type: application/json" -d '{"message":"Which alert policies exist in this project? One line."}' | cut -c1-300
