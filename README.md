# SRE assistant on Gemini Enterprise Agent Platform

A demo project to evaluate what Google Cloud offers for agentic systems. The agent
itself is not the point; the platform around it is: deployment to a managed runtime,
sessions, traces and logs, audit, long-term memory, and data sources connected via MCP.

The repository has grown beyond the first scenario. It now holds:

| What | Where | In short |
|---|---|---|
| SRE assistant (the original scenario) | `agent/sre_assistant/`, `patient/`, `web/`, `scripts/` | ADK agent on Agent Runtime, described in the sections below |
| Repository assistant | `agent/repo_assistant/` | ADK agent that answers questions about git repositories (GitHub, GitLab), submodules included |
| Slack bot on ADK | `agent/slack_bot/`, `agent/slack_assistant/` | A Slack app that answers from the repositories and from BigQuery; runs in Cloud Run |
| Open-source variant | `oss/` | The SRE scenario without the Google platform |
| Low-code variant | `lowcode/` | Langflow as a visual editor with Google Cloud around it |

Each of them has its own README with details; this file covers the SRE assistant and
points to the rest.

## Scenario

A chat where you ask about the state of a demo service, and the agent answers using
real logs and metrics from the same project.

| Component | Where | What it does |
|---|---|---|
| `patient/` | Cloud Run | HTTP service with `/ok`, `/slow`, `/error` and `POST /fault?mode=errors\|latency\|off`; writes JSON logs |
| Load generator | Cloud Scheduler | Hits the patient's endpoints once a minute |
| `agent/sre_assistant/` | Agent Runtime | ADK agent (Python): Cloud Logging MCP, Cloud Monitoring MCP, runbook search, Sessions, Memory Bank. Read-only |
| `web/` | Cloud Run (private) | One HTML page + a backend proxying to the agent; opened via `gcloud run services proxy` |
| `scripts/ask.sh` | local | Asks the agent through the REST API with `curl` |

Demo flow: turn on the `errors` fault → ask "what is going on with patient?" → the
agent finds the 5xx spike, checks the runbook, suggests actions → turn the fault off,
ask it to save the conclusion → in a new session ask "have we seen similar incidents?"
and get the answer from Memory Bank.

## Layout

```
agent/      ADK agents and what runs them (one uv project, one virtualenv; see agent/README.md):
              sre_assistant/    the SRE assistant and its runbooks
              adk_components/   library of reusable components the three agents below are built from
              repo_assistant/   the repository assistant
              slack_assistant/  coordinator agent for Slack (repositories + BigQuery)
              slack_bot/        the process that connects the coordinator to Slack
              examples/         small compositions of the components, each runnable
              tests/gitlab/     GitLab in Docker for the private-repository test
              Dockerfile        container image of the Slack bot
patient/    the patient service
web/        the web chat
scripts/    idempotent gcloud scripts (00-..., 10-..., 50-..., 99-teardown.sh)
docs/       FINDINGS.md (observations), IAM.md (granted roles), TOUR.md (the tour),
            MEMORY.md (Memory Bank), COMPARISON.md (Google vs open-source variant)
oss/        the open-source variant (Docker Compose)
lowcode/    the low-code variant (Langflow, local and on Cloud Run)
```

## Setup

All scripts source `scripts/env.sh`. The project comes from `gcloud config`, the
region defaults to `us-central1`. Scripts are bash.

**On Windows** do not type `bash scripts/...` in PowerShell: a bare `bash` there is WSL,
a separate Linux machine with its own empty gcloud configuration. Use the wrapper, which
runs the script with Git Bash:

```powershell
scripts\sh 00-enable-apis.sh
scripts\sh ask.sh "What should I check when 5xx spikes?"
```

In a Git Bash window (or on Linux/macOS) call the scripts directly:

```bash
gcloud auth login
gcloud auth application-default login
gcloud config set project <PROJECT_ID>
gcloud auth application-default set-quota-project <PROJECT_ID>
bash scripts/00-enable-apis.sh
```

## Run the agents locally

```bash
cd agent
cp sre_assistant/.env.example sre_assistant/.env   # then set your project id
uv sync
uv run adk web --port 8000                         # open http://localhost:8000
```

`adk web` must be started from `agent/` (the parent of the agent packages). The page
offers three agents: `sre_assistant`, `repo_assistant` and `slack_assistant`; each needs
its own `.env` copied from its `.env.example`. The repository assistant also needs `git`.

## Deploy and call the agent

```bash
bash scripts/20-deploy-agent.sh                      # create or update (about 6 minutes)
bash scripts/21-grant-agent-roles.sh                 # read-only roles for the agent's identity
bash scripts/ask.sh "What should I check when 5xx spikes?"          # REST + curl
bash scripts/ask.sh "And how do I roll back?" <SESSION_ID>          # continue a session
uv run --directory agent python ../scripts/ask_sdk.py "..."         # Python SDK
```

## Patient and fault injection

```bash
bash scripts/10-deploy-patient.sh     # Cloud Run service
bash scripts/11-setup-load.sh         # Cloud Scheduler jobs (traffic once a minute)
bash scripts/fault.sh errors          # or: latency | off | (no argument = show mode)
```

## Web chat

A private Cloud Run service (`web/`): one HTML page and a small Python backend that
forwards messages to the agent with the Agent Platform SDK. Deploy and open:

    scripts/30-deploy-web.sh
    gcloud run services proxy web --region us-central1 --port 8080

then browse http://localhost:8080. The proxy attaches your Google ID token; the backend
reads your email from it and uses it as the session `user_id`.

## Sessions and memory

The agent remembers investigation conclusions per service (scope `service=patient`),
not per user. Details, scope options and where to look: `docs/MEMORY.md`.

    uv run --directory agent python ../scripts/memory.py memories patient

## Repository assistant

Answers questions about the code of the repositories listed in
`agent/config/default.yaml`: clones them (shallow, with submodules), then lists,
searches and reads files, and cites `repository/path:line`. Private repositories use a
read-only token taken from an environment variable. It runs locally; details, the plan
and the integration test with GitLab in Docker are in `agent/repo_assistant/README.md`.

## Component library

`agent/adk_components/` is a small library of configurable building blocks for ADK
agents on Google Cloud: a git knowledge base (`GitRepositoryToolset`), a BigQuery
analyst, a coordinator, a Slack bot, and `Secret`, a reference to a Secret Manager
secret that the components take wherever they need a token. The repository assistant
and the Slack bot are compositions of them, a dozen lines each.

The guide is `agent/README.md`: architecture, every component and its settings, nine
composition examples (runnable ones in `agent/examples/`), running locally (`adk web`,
`adk run`, a script, the Slack bot) and on Google Cloud (Agent Runtime with
`scripts/52-deploy-example-agent.sh`, Cloud Run with `scripts/51-deploy-slack-bot.sh`).
What ADK already provides and what the library adds: `agent/adk_components/README.md`.

## Slack bot on ADK

A Slack app (Socket Mode) that answers direct messages and mentions with a coordinator
agent over two specialists: the repository assistant and a BigQuery analyst. Details in
`agent/slack_bot/README.md`.

```bash
bash scripts/50-slack-bot-secrets.sh    # the two Slack tokens go to Secret Manager
bash scripts/51-deploy-slack-bot.sh     # Cloud Run service `slack-bot`, always on
```

## Results and cleanup

- `docs/FINDINGS.md` — summary, what works and what does not, approximate cost.
- `docs/TOUR.md` — where to look at sessions, traces, logs, audit, memory.
- `docs/IAM.md` — every granted role.
- `scripts/99-teardown.sh <PROJECT_ID>` deletes everything the scripts created in the
  project: the SRE assistant scenario, the Slack bot (`slack-bot` service, its secrets,
  account and role) and the low-code variant (Cloud Run `lowcode`, Cloud SQL
  `lowcode-db` with all flows and chat history, secrets, Memory Bank instance, images).
  Destructive; it refuses to run without the project ID as an argument, and it has
  never been run. Not covered: the OAuth client made by hand for Identity-Aware Proxy,
  and anything outside Google Cloud.

What costs money while it exists, and how to stop only that:

| Resource | Standing charge | Remove |
|---|---|---|
| Cloud Run service `slack-bot` (always on) | about 1.7 USD per day | `gcloud run services delete slack-bot --region us-central1` |
| Cloud SQL instance `lowcode-db` | about 10 USD per month | `gcloud sql instances delete lowcode-db`, or pause it: `gcloud sql instances patch lowcode-db --activation-policy=NEVER` |
| Local Docker stacks `oss`, `lowcode`, `gitlab-test` | none | `docker compose -p <name> down -v` |

## Open-source variant

`oss/` rebuilds the same scenario without the Google platform (Langflow graph editor,
Langfuse, Grafana, LiteLLM, MCP servers, Docker Compose). `docs/COMPARISON.md` compares
the two. See `oss/README.md`.

## Low-code variant

`lowcode/` uses Langflow as a visual editor for people who do not program, with Google
Cloud around it: Cloud Run, Cloud SQL, Secret Manager, Identity-Aware Proxy, Gemini,
Memory Bank, Cloud Trace. Data sources: BigQuery, GitHub, Google Docs, Slack, Jira. See
`lowcode/README.md`.

## Status

- [x] Stage 0. Preparation — project `sre-agent-517521`, region `us-central1`, APIs enabled
- [x] Stage 1. Local agent with runbook search
- [x] Stage 2. Deploy to Agent Runtime — `scripts/20-deploy-agent.sh`, `scripts/ask.sh`, `scripts/ask_sdk.py`
- [x] Stage 3. Patient and load — `scripts/10-deploy-patient.sh`, `scripts/11-setup-load.sh`, `scripts/fault.sh`
- [x] Stage 4. Logging / Monitoring MCP — Agent Identity with viewer roles, `scripts/21-grant-agent-roles.sh`
- [x] Stage 5. Sessions and Memory Bank — memory scoped by service, `docs/MEMORY.md`, `scripts/memory.py`
- [x] Stage 6. Web chat — private Cloud Run service `web`, `scripts/30-deploy-web.sh`
- [x] Stage 7. Audit and observability tour — `docs/TOUR.md`, `scripts/40-enable-audit-logs.sh`, `41-generate-activity.sh`, `42-create-alert.sh`
- [x] Stage 8. Wrap-up — summary and cost in `docs/FINDINGS.md`; `scripts/99-teardown.sh` written, NOT run
- [x] Open-source variant — `oss/`, comparison in `docs/COMPARISON.md`
- [x] Low-code variant (Langflow on Google Cloud) — `lowcode/`, stages 1-4 done and running on Cloud Run; its Slack bot was verified locally only
- [ ] Repository assistant (a second ADK agent: git repositories with submodules as a knowledge base) — `agent/repo_assistant/`, stages 1-2 of 6 done (local; public and private repositories, tested against GitLab in Docker)
- [x] Slack bot on ADK (Socket Mode; coordinator agent over the repository assistant and a BigQuery analyst) — `agent/slack_bot/`, `agent/slack_assistant/`; runs in Cloud Run (`scripts/51-deploy-slack-bot.sh`, always-on, about 1.7 USD/day) and answers in Slack
- [x] Component library for ADK agents (`Secret`, named connections, layered settings with profiles, git knowledge base, BigQuery analyst, coordinator, Slack bot) — `agent/adk_components/`, guide in `agent/README.md`; the repository assistant and the Slack bot are compositions of it; one example (`agent/examples/data_analyst`) runs in Agent Runtime, scaled to zero
- [x] Agent workspace (a VM with a coding agent, OpenCode on Gemini, that the Slack bot hands tasks to; one Slack thread is one session; machine described by a blueprint file) — `workspace/`, `scripts/60-deploy-workspace.sh`, tool `workspace_engineer` in `agent/adk_components/`; always-on, about 1 USD/day; verified from the bot's identity and from Slack (a direct message to the bot)
