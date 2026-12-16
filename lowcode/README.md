# Low-code agent workbench — Langflow on Google Cloud

A third proof of concept in this repository. The question it answers: can people who do
not program build LLM chains and agents over company data in a visual editor, while
Google Cloud does the work around it (identity, model, storage, traces, logs)?

Langflow is the editor and runtime. Everything else is meant to be a Google Cloud
service. Authentication to Google uses Application Default Credentials only: no service
account keys anywhere.

## Status

| Stage | Content | State |
|---|---|---|
| 1 | Local stack; Gemini via ADC; BigQuery and GitHub nodes; three demo flows; telemetry to Cloud Trace / Monitoring | done |
| 2 | Slack, Jira, Google Docs (accounts and OAuth apps are created by the owner: `docs/ACCOUNTS.md`) | waiting for accounts |
| 3 | Long-term agent memory in Memory Bank: `Remember` and `Recall` nodes | done |
| 4 | Cloud Run + Cloud SQL + Secret Manager + Identity-Aware Proxy sign-in | not started (standing cost approved on 2026-12-16) |

## Target architecture

| Concern | Google Cloud service | How |
|---|---|---|
| Runtime | Cloud Run, one instance, 2 GiB | Langflow has no official Cloud Run guide (only a VM); more than one instance needs Redis |
| User sign-in | Identity-Aware Proxy on Cloud Run | Langflow's external authentication validates the proxy's signed JWT and provisions users. Not documented for IAP specifically: to be tested in stage 4 |
| Flows, agents, users, chat history | Cloud SQL for PostgreSQL | It is Langflow's own database (`LANGFLOW_DATABASE_URL`); flows are also exported as JSON to git (`flows/`) |
| Secrets | Secret Manager | Mounted as environment variables, read by Langflow as global variables. Langflow has no direct Secret Manager integration |
| Model | Gemini on Vertex AI | Through a LiteLLM sidecar that uses the service identity. Langflow's Vertex AI node is not in the default image |
| Long-term memory | Memory Bank | A standalone Agent Platform instance without agent code, called over REST by two own nodes |
| Traces, metrics | Cloud Trace, Cloud Monitoring | OTLP from Langflow -> Google-built OpenTelemetry Collector -> Telemetry API |
| Logs | Cloud Logging | JSON lines on stdout (`LANGFLOW_LOG_ENV=container_json`) |

What Cloud Trace receives is service telemetry: flow runs, HTTP requests, SQL
statements. Agent steps, tool calls and model calls are not exported over OTLP by
Langflow; it keeps them in its own database and shows them in its own UI ("Traces").

## Data sources

| Source | Node | Credentials |
|---|---|---|
| BigQuery | own: `BigQuery: Run Query (ADC)`, `BigQuery: Describe (ADC)` | ADC. The built-in BigQuery node requires an uploaded service account key, so it is not used |
| GitHub repository contents | own: `GitHub: List Files`, `GitHub: Read File` | none for public repositories; optional token as an encrypted global variable. The built-in GitHub bundle covers issues and pull requests through a GitHub App, not file contents |
| Long-term memory | own: `Memory Bank: Remember`, `Memory Bank: Recall` | ADC |
| Google Docs | own node planned (stage 2) | service account the documents are shared with. The built-in Drive nodes use the `drive.file` scope, which does not reach existing documents |
| Slack | built-in Slack nodes | OAuth "Connection" (stage 2); works on the Slack Free plan |
| Jira | built-in Jira nodes | OAuth "Connection" (stage 2); works on the Jira Cloud Free plan |

The BigQuery query node is read-only: it dry-runs the statement first, refuses anything
that is not a `SELECT`, and refuses queries that would scan more than 2 GB (both limits
are node settings).

## Run locally

Requirements: Docker with Compose, bash, openssl, gcloud with
`gcloud auth application-default login` done, the BigQuery and Agent Platform APIs
enabled in the project.

```bash
cd lowcode
bash scripts/init-env.sh      # writes .env with random local secrets (git-ignored)
docker compose up -d
bash scripts/20-create-memory-bank.sh   # once: Memory Bank instance, name goes to .env
docker compose up -d          # again, to pass MEMORY_BANK to Langflow
bash scripts/setup.sh         # imports the demo flows
```

Open <http://localhost:7861>, user `admin`, password `LANGFLOW_SUPERUSER_PASSWORD` from
`lowcode/.env`. The `oss/` stack uses port 7860; both can run at the same time.

## Demo flows

| Flow | Tools | Try |
|---|---|---|
| Data analyst (BigQuery) | describe, run query | "What are the top 5 product categories by revenue?" |
| Repository guide (GitHub) | list files, read file | "What does the repository mdemin729/sre-assistant do?" |
| Research assistant | all four + memory | "How many users are in the shop dataset, and which langflow image tag is used in oss/docker-compose.yml of mdemin729/sre-assistant?" |

The default dataset is the public `bigquery-public-data.thelook_ecommerce` (an online
shop). Open a flow, press **Playground**, ask. To build your own: drag a node from the
`google_cloud` or `github_public` group, switch on **Tool Mode** on it, connect its
Toolset output to the Tools input of an Agent.

From the command line:

```bash
curl -s -X POST http://localhost:7861/api/v1/run/data-analyst \
  -H "x-api-key: $LANGFLOW_API_KEY" -H 'Content-Type: application/json' \
  -d '{"input_value": "How many orders were returned, by year?", "input_type": "chat", "output_type": "chat"}'
```

## Long-term memory

Chat history of one conversation is kept by Langflow in its database. Memory that
outlives a conversation is in Memory Bank: say "remember for the team: we report revenue
in thousands of dollars" in one session of the Research assistant, then ask for revenue
in a new session; the agent recalls the rule and applies it. Memories are shared within
a "memory space" (a node setting, `team` by default). Memory Bank merges a new fact with
similar existing ones by itself.

## Files

```
docker-compose.yml          db (Postgres), litellm (model gateway), otel (collector), langflow
components/google_cloud/    BigQuery nodes on ADC, one node per file
components/github_public/   GitHub file nodes, one node per file
flows/                      demo flows as Langflow JSON (import/export format)
litellm/config.yaml         model alias gemini-default -> Gemini on Vertex AI
otel/config.yaml            OTLP in, Google Cloud Telemetry API out
scripts/init-env.sh         local secrets
scripts/20-create-memory-bank.sh  creates the Memory Bank instance (idempotent)
scripts/setup.sh            imports flows (--replace to overwrite)
docs/ACCOUNTS.md            what the owner creates for Slack, Jira, Google Docs
scripts/build-flows.py      regenerates flows/ from the running server's node catalogue
```

## Findings so far

- Langflow evaluates a custom node's source as one standalone module and takes the
  first component class in it. Two nodes in one file silently become the same node (and
  the same agent tool). One node per file, helpers repeated.
- With one tool missing for that reason, the agent did not report a problem: it answered
  from the file list and invented the file's content. Tool wiring has to be tested with
  questions whose answer is known.
- The Telemetry API rejects metrics without a `location` resource attribute; the
  collector adds it.
- Cloud Trace gets a lot of SQL spans from Langflow's own database access. For agent
  behaviour the useful view is Langflow's own trace UI.
