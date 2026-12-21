# Slack bot on ADK

A Slack app answers questions in Slack with an ADK agent: about the team's git
repositories (the knowledge base) and with numbers from BigQuery.

```mermaid
flowchart LR
    slack["Slack"]
    bot["slack_bot<br/>(bot process)"]
    coordinator["slack_assistant<br/>(coordinator agent)"]
    repo["repo_assistant"]
    analyst["data_analyst"]
    git[("git repositories")]
    bq[("BigQuery")]

    bot -- "outbound WebSocket<br/>(Socket Mode)" --> slack
    slack -. "events" .-> bot
    bot -- "runs" --> coordinator
    coordinator -- "calls as a tool" --> repo
    coordinator -- "calls as a tool" --> analyst
    repo -- "clones, searches, reads" --> git
    analyst -- "SELECT queries" --> bq
```

Everything is assembled from the component library in
[`agent/adk_components`](../README.md):

- `agent/slack_bot/__main__.py` is the whole process: the `SlackBot` component, given
  the agent and the names of the two token secrets. The component
  (`adk_components/slack/`) talks to Slack over httpx and websockets (Socket Mode and
  Web API, no Slack SDK) and decides which messages to answer, keeps sessions and runs
  the agent.
- `agent/slack_assistant/` is the agent: the `coordinator` component over two
  specialists that it calls as tools (`AgentTool`). It knows nothing about Slack and
  can be tried in `adk web`.
- `repo_assistant` is the `repository_expert` component over the repositories of
  `agent/config/default.yaml`.
- `data_analyst` uses ADK's built-in BigQuery toolset, read-only, 2 GB scan cap per
  query, dataset `bigquery-public-data.thelook_ecommerce` (setting `bigquery.dataset` in `agent/config`; override: `FLOW_BIGQUERY__DATASET`).

## What it answers to

- a direct message to the app;
- a mention (`@app`) in a channel the app was invited to; the answer goes into a thread.

One Slack thread is one ADK session, shared by everybody who writes in it; direct
messages without a thread share one session per day.

Where the sessions are kept is the `sessions` section of `agent/config` (see
`agent/README.md`, "Sessions"): a local SQLite file (`agent/.adk/sessions.db`) when run
on a laptop, the managed Sessions service of Agent Platform in Cloud Run. Either way a
restart or a new revision keeps the dialogues. In the cloud a session is deleted 30
days after it was created; a thread older than that starts a new session and the bot
reads the thread from Slack again.

## Slack app

What the bot needs from a Slack app: Socket Mode on, an app-level token with
`connections:write`, bot scopes `app_mentions:read`, `chat:write`, `reactions:write`,
`im:history`, to read threads `channels:history`, `groups:history`, `mpim:history`,
and to post charts `files:write`; event subscriptions `app_mention` and `message.im`; the Messages tab
enabled in App Home. The deployed bot uses the app that was first made for the Langflow
bot (`lowcode/docs/SLACK-BOT.md`), which has all of that except `files:write`.

Adding a scope to an existing app: *OAuth & Permissions* -> *Scopes* -> *Bot Token
Scopes* -> *Add an OAuth Scope* -> `files:write`, then the yellow banner *reinstall
your app* -> *Allow*. The bot token normally stays the same (not checked here); if
*OAuth & Permissions* shows a different one, store it again with
`scripts/50-slack-bot-secrets.sh` and restart the bot.

## Charts

Ask for one in words: "a chart of orders per month in 2024". The BigQuery analyst gets
the numbers with SQL and has `chart_maker` draw them (`bigquery.charts: true` in
`agent/config/default.yaml`; see `agent/README.md`). The bot posts the picture inside
its answer. Without `files:write` the answer comes as text, with a line saying that the
picture could not be attached.

### A new app (for a test, or a second workspace)

All of the above is in [`slack-app-manifest.yaml`](slack-app-manifest.yaml):

1. <https://api.slack.com/apps> -> *Create New App* -> *From a manifest* -> pick the
   workspace -> paste the file (change the two names in it first if the workspace
   already has the main app) -> *Create*.
2. *Basic Information* -> *App-Level Tokens* -> *Generate Token and Scopes*: add the
   scope `connections:write`. This is the `xapp-...` token; a manifest cannot make it.
3. *Install App* -> *Install to Workspace*. *OAuth & Permissions* then shows the *Bot
   User OAuth Token*, `xoxb-...`.
4. Store the two tokens (next section). For a second app next to the main one, store
   them under other secret names and point the connection `slack/main` at those names
   in a profile file (`agent/config/<profile>.yaml`, see `agent/README.md`); a bot in
   Cloud Run also needs `roles/secretmanager.secretAccessor` on them
   (`scripts/51-deploy-slack-bot.sh` grants it for the two default names only).
5. In Slack, invite the app to a channel (`/invite @sre-assistant`) or write to it
   directly.

Not checked: this manifest has not been pasted into Slack yet; the field names come
from Slack's manifest reference.

Only one program should hold the app's socket: Slack hands each event to one of the
open connections. Stop the Langflow listener (or pause its trigger) while this bot runs.

## Tokens

Stored in Secret Manager only (`slack-bot-app-token`, `slack-bot-bot-token`):

```bash
bash scripts/50-slack-bot-secrets.sh     # asks for both tokens, input is not echoed
```

The bot reads them itself at start, by name (`Secret("slack-bot-app-token")` in
`__main__.py`): with your gcloud login locally, with its service account in Cloud Run.

## Run locally

```bash
cp agent/slack_assistant/.env.example agent/slack_assistant/.env   # set the project id
uv run --directory agent python -m slack_bot
```

A plain Python process; it needs `git` and `gcloud auth application-default login`.

## Run in Google Cloud

```bash
bash scripts/51-deploy-slack-bot.sh
gcloud run services logs read slack-bot --region us-central1 --limit 30
```

A Cloud Run service `slack-bot` with one instance that is always on (Socket Mode is a
connection the bot holds open): `--min-instances=1 --max-instances=1
--no-cpu-throttling`, 1 vCPU, 1 GiB. It has no public entry (`--no-allow-unauthenticated`,
internal ingress) and only makes outbound calls. The image is `agent/Dockerfile`: Python,
`git`, ADK and the three packages.

**Cost:** about 1.7 USD per day for the instance (instance-based billing: 1 vCPU and
1 GiB around the clock), plus model calls and BigQuery queries. Stop paying:

```bash
gcloud run services delete slack-bot --region us-central1
```

The service account `slack-bot@` may call Gemini, run BigQuery jobs and read its two
secrets (`docs/IAM.md`).

Run the bot in one place at a time: with a local copy also connected, Slack gives each
message to one of the two.

## Where to look at what the bot did

| What | Where |
|---|---|
| Dialogues: messages, tool calls with arguments and results, answers | Console > Agent Platform > the instance `slack-bot-sessions` > Sessions. Session id: `slack-<channel>-<thread>` |
| The path of one question through the agents, with durations and tokens | [Trace Explorer](https://console.cloud.google.com/traces/explorer), *OpenTelemetry service* = `slack-bot`; `gen_ai.conversation.id` is the session id |
| The process: start, each question and answer, errors | Cloud Run > `slack-bot` > Logs |

The Traces tab of the instance `slack-bot-sessions` is not expected to show the bot:
the spans come from Cloud Run, not from that instance (not checked).

## State

| Stage | What | State |
|---|---|---|
| 1 | Slack bot process on ADK | done: answers direct messages in Slack |
| 2 | Coordinator with the repository assistant and the BigQuery analyst | done: both kinds of questions answered in Slack |
| 3 | Always-on deployment to Cloud Run | done: deployed, answers in Slack |

## The engineer

Where a workspace exists ([workspace/README.md](../../workspace/README.md);
`scripts/51-deploy-slack-bot.sh` looks for it), the coordinator also has the tool
`ask_engineer`: a coding agent on a VM that can run commands in clones of the
repositories. The coordinator uses it for tasks that need work rather than a lookup. A
Slack thread is one session of the engineer, under the same id as the bot's own session.
The bot posts when the engineer has answered (up to ten minutes); there is no progress
message in between.

## Known limits

- The list of Slack events already handled is in memory: an event that Slack delivers a
  second time right across a restart would be answered twice.
- The repositories are cloned into the container's file system, which on Cloud Run is
  memory, and are cloned again after every restart. Fine for the two small demo
  repositories; see the plan in `agent/repo_assistant/README.md` for more.
- Private repositories are not configured in the cloud (no token secret is mounted).
- In a thread the bot reads the thread from Slack before answering, so it also knows
  the messages that did not mention it. A small model still needed the latest message
  pointed out explicitly to resolve "my previous question" correctly.
- Answer quality is the model's: in one test the repository answer listed a URI scheme
  ("buffered") that the cited file does not register. The citations make this checkable.
- One instance: a second one would open a second socket and nothing coordinates them.
