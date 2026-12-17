# Slack bot on ADK

A Slack app answers questions in Slack with an ADK agent: about the team's git
repositories (the knowledge base) and with numbers from BigQuery.

```
Slack ◄── outbound WebSocket (Socket Mode) ── slack_bot ── runs ──► slack_assistant (coordinator)
                                                                      ├─ repo_assistant  git repositories
                                                                      └─ data_analyst    BigQuery
```

- `agent/slack_bot/` is the process that talks to Slack: `slack.py` (Socket Mode and
  Web API over httpx and websockets, no Slack SDK), `secrets.py` (tokens),
  `__main__.py` (which messages to answer, sessions, running the agent).
- `agent/slack_assistant/` is the agent: a coordinator that calls two specialists as
  tools (`AgentTool`). It knows nothing about Slack and can be tried in `adk web`.
- `agent/repo_assistant/` is the repository assistant, reused as it is.
- `data_analyst` uses ADK's built-in BigQuery toolset, read-only, 2 GB scan cap per
  query, dataset `bigquery-public-data.thelook_ecommerce` (override: `BIGQUERY_DATASET`).

## What it answers to

- a direct message to the app;
- a mention (`@app`) in a channel the app was invited to; the answer goes into a thread.

One Slack thread is one ADK session; direct messages without a thread share one session
per day. Sessions are kept in memory: a restart forgets the dialogues.

## Slack app

The same app as for the Langflow bot (`lowcode/docs/SLACK-BOT.md`): Socket Mode on, an
app-level token with `connections:write`, bot scopes `app_mentions:read`, `chat:write`,
`im:history`, `reactions:write`, event subscriptions `app_mention` and `message.im`,
the Messages tab enabled in App Home.

Only one program should hold the app's socket: Slack hands each event to one of the
open connections. Stop the Langflow listener (or pause its trigger) while this bot runs.

## Tokens

Stored in Secret Manager only (`slack-bot-app-token`, `slack-bot-bot-token`):

```bash
bash scripts/50-slack-bot-secrets.sh     # asks for both tokens, input is not echoed
```

Locally the bot reads them with your gcloud login; in Cloud Run they become the
environment variables `SLACK_APP_TOKEN` and `SLACK_BOT_TOKEN`.

## Run locally

```bash
cp agent/slack_assistant/.env.example agent/slack_assistant/.env   # set the project id
uv run --directory agent python -m slack_bot
```

A plain Python process; it needs `git` and `gcloud auth application-default login`.

## State

| Stage | What | State |
|---|---|---|
| 1 | Slack bot process on ADK | written; not yet run against Slack |
| 2 | Coordinator with the repository assistant and the BigQuery analyst | done, tested without Slack |
| 3 | Always-on deployment to Cloud Run (Socket Mode needs a running instance) | |
