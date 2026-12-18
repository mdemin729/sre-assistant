# Container image of the Slack bot (agent/slack_bot) with the agents it runs.
# Built by scripts/51-deploy-slack-bot.sh; the other agents in this folder do not use it.
FROM python:3.12-slim
# git: the repository assistant clones its knowledge base with the git command line.
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY slack_bot/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY adk_components ./adk_components
COPY connections.yaml ./connections.yaml
COPY repo_assistant ./repo_assistant
COPY slack_assistant ./slack_assistant
COPY slack_bot ./slack_bot
# Clones go to the container's file system. On Cloud Run that is memory: they count
# against the memory limit and are cloned again after a restart (docs/FINDINGS.md).
ENV PYTHONUNBUFFERED=1 REPO_ASSISTANT_CACHE=/tmp/repo-cache
CMD ["python", "-m", "slack_bot"]
