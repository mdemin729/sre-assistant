#!/usr/bin/env bash
# Deploys an agent composed from agent/adk_components to Agent Runtime. Idempotent.
#
#   scripts/52-deploy-example-agent.sh                  # agent/examples/data_analyst
#   AGENT_DISPLAY_NAME=example-data-analyst scripts/ask.sh "How many users are from Brasil?"
#
# The point of the script is one flag: --extra_packages. `adk deploy agent_engine`
# uploads the agent's own folder only; the component library is a sibling folder, and
# this flag copies it into the image next to the agent and puts it on PYTHONPATH.
#
# No standing charge: min_instances=0 in the agent's .agent_engine_config.json.
#
# Which components fit Agent Runtime: everything that needs Python only. The image is
# built by Agent Runtime from python:slim and has no `git` binary, so GitRepositoryToolset
# does not work there; SlackBot is a long-running process, not an agent. Both belong in
# Cloud Run (scripts/51-deploy-slack-bot.sh).

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

AGENT_DIR="examples/data_analyst"
DISPLAY_NAME="example-data-analyst"

cd "${SCRIPT_DIR}/../agent"

# PYTHONIOENCODING: the CLI prints non-ASCII characters, which fails on a Windows console.
PYTHONIOENCODING=utf-8 uv run adk deploy agent_engine \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --display_name="${DISPLAY_NAME}" \
  --update_if_exists \
  --otel_to_cloud \
  --temp_folder=.deploy-tmp \
  --extra_packages=adk_components \
  "${AGENT_DIR}"

# The agent's own identity (Agent Identity, see scripts/21-grant-agent-roles.sh) needs
# the right to run BigQuery query jobs in this project. The demo dataset is public.
AGENT_ID="$(AGENT_DISPLAY_NAME="${DISPLAY_NAME}" bash "${SCRIPT_DIR}/agent-id.sh")"
IDENTITY="$(
  curl -sS -H "Authorization: Bearer $(gcloud auth print-access-token)" \
    "https://${REGION}-aiplatform.googleapis.com/v1beta1/projects/${PROJECT_ID}/locations/${REGION}/reasoningEngines/${AGENT_ID}" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["spec"].get("effectiveIdentity",""))'
)"
if [[ "${IDENTITY}" != agents.global.* ]]; then
  echo "The agent does not use Agent Identity (effectiveIdentity='${IDENTITY}')." >&2
  exit 1
fi
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="principal://${IDENTITY}" --role="roles/bigquery.jobUser" --condition=None --quiet >/dev/null
echo ">> ${DISPLAY_NAME} (${AGENT_ID}): roles/bigquery.jobUser granted to its Agent Identity"
echo ">> ask it:  AGENT_DISPLAY_NAME=${DISPLAY_NAME} scripts/ask.sh \"How many users are from Brasil?\""
