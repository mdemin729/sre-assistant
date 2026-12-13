#!/usr/bin/env bash
# Stage 2. Deploys (or updates) the agent in Agent Runtime with `adk deploy agent_engine`.
#
# What the command does: copies agent/sre_assistant into a temp folder, generates a
# Dockerfile, uploads the sources, and Agent Runtime builds and runs the container.
# No staging bucket is needed for this path.
#
# Sizing and scaling come from agent/sre_assistant/.agent_engine_config.json
# (min_instances=0, max_instances=1, 1 vCPU / 2Gi).
#
# Idempotent: --update_if_exists updates the instance with the same display name
# instead of creating a second one.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

DISPLAY_NAME="sre-assistant"

cd "${SCRIPT_DIR}/../agent"

# PYTHONIOENCODING: the CLI prints non-ASCII characters, which fails on a Windows console.
PYTHONIOENCODING=utf-8 uv run adk deploy agent_engine \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --display_name="${DISPLAY_NAME}" \
  --update_if_exists \
  --otel_to_cloud \
  --temp_folder=.deploy-tmp \
  sre_assistant

echo ">> Deployed agents:"
bash "${SCRIPT_DIR}/agent-id.sh" --list
