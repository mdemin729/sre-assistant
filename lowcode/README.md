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
| 2 | Slack, Jira, Google Docs | done: in the cloud Playground the Workspace assistant listed and read Jira issues, found a Slack message and read its thread, and listed, read and summarised a shared Google Doc; all six tools without errors |
| 2b | Slack bot: the agent answers inside Slack (Socket Mode trigger) | verified locally: a direct message to the app in Slack is answered in Slack from BigQuery (`docs/SLACK-BOT.md`); always-on Cloud Run mode written but not deployed |
| 3 | Long-term agent memory in Memory Bank: `Remember` and `Recall` nodes | done |
| 4 | Cloud Run + Cloud SQL + Secret Manager + Identity-Aware Proxy | done: flows verified in the cloud; Google sign-in through IAP opens Langflow with an automatically created user |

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
| Google Docs | own: `Google Docs: List Shared Documents`, `Google Docs: Read Document` | the service account of the workbench, with which the documents are shared. Cloud Run only. The built-in Drive nodes use the `drive.file` scope, which does not reach existing documents |
| Slack | built-in Slack nodes | OAuth "Connection" of the signed-in person; app secrets in Secret Manager; works on the Slack Free plan |
| Jira | built-in Jira nodes | OAuth "Connection" of the signed-in person; app secrets in Secret Manager; works on the Jira Cloud Free plan |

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

## Run on Google Cloud

Standing cost: Cloud SQL `db-f1-micro` with 10 GB, about 10 USD per month while it
runs. Cloud Run scales to zero. Everything else is pay-per-use.

**Stopped on 2026-12-20** (`bash scripts/40-stop.sh`; start again with
`bash scripts/41-start.sh`). Scale to zero only holds while nobody calls the service:
an open browser tab with the flow editor polls Langflow once a minute, which kept one
instance running, and writing about 280,000 database spans a day to Cloud Trace, for
days. Stop the service, or close the tab, when you are done.

```bash
cd lowcode
bash scripts/30-cloud-infra.sh     # APIs, registry, service account and roles, Cloud SQL, secrets
bash scripts/31-build-images.sh    # three images -> Artifact Registry (Cloud Build)
bash scripts/32-deploy.sh          # private Cloud Run service: langflow + litellm + otel
gcloud run services proxy lowcode --region us-central1 --port 7862   # in another terminal
TARGET=cloud bash scripts/setup.sh # import the flows through the proxy
TARGET=cloud bash scripts/ask.sh research-assistant "Top 3 product categories by revenue?"
bash scripts/33-enable-iap.sh      # Google sign-in in front; grants access to your account
```

What is where:

| Piece | Google Cloud resource |
|---|---|
| Langflow, model gateway, collector | Cloud Run service `lowcode`, one instance, three containers, no public access |
| Flows, users, chat history, encrypted credentials | Cloud SQL `lowcode-db`, database `langflow` |
| Database URL, encryption key, admin password, API keys | Secret Manager `lowcode-*`, generated by the script, never written to a file |
| Runtime identity | service account `lowcode-langflow`, roles in `docs/IAM.md` |
| Images | Artifact Registry `lowcode`, tagged with the git commit |
| Logs | Cloud Logging, resource `cloud_run_revision`, service `lowcode` |
| Traces and metrics | Cloud Trace and Cloud Monitoring, through the collector sidecar |
| Sign-in | Identity-Aware Proxy on the service; Langflow reads the signed `x-goog-iap-jwt-assertion` header |

Known limits of this stage:

- IAP's default Google-managed OAuth client admits only members of the project's
  organization. A person with a consumer account (gmail.com) passes Google sign-in and
  then gets "You don't have access", even with `roles/iap.httpsResourceAccessor`.
  External people need a custom OAuth client with the consent screen audience set to
  External (Cloud Run > service > Security > IAP > Edit policy > Configure in IAP).
- With IAP on, `gcloud run services proxy` is redirected to the Google sign-in page like
  any other caller, so `TARGET=cloud` scripts work only before `33-enable-iap.sh` or
  after `gcloud run services update lowcode --region us-central1 --no-iap`.
- A cold start takes about two minutes (Langflow's own boot; it was over four minutes
  while the containers were started one after another). Cloud Run gives up on a waiting
  request sooner than that and answers "Rate exceeded" (429): reload after a minute or
  two. For a demo keep one instance warm: `MIN_INSTANCES=1 bash scripts/32-deploy.sh`
  (billed while idle), and deploy again without it afterwards.
- `gcloud run services replace` applies the whole service description: IAP stays on
  only because the template declares it.
- A person who signs in through IAP gets their own, empty Langflow workspace. The demo
  flows were imported for `admin`; import them from `flows/` by drag and drop.
- Langflow's JSON logs carry `level`, not `severity`, so Cloud Logging shows them
  without a severity.
- The admin password of the cloud instance is in Secret Manager:
  `gcloud secrets versions access latest --secret lowcode-superuser-password`.

## Demo flows

| Flow | Tools | Try |
|---|---|---|
| Data analyst (BigQuery) | describe, run query | "What are the top 5 product categories by revenue?" |
| Repository guide (GitHub) | list files, read file | "What does the repository mdemin729/sre-assistant do?" |
| Document assistant (Google Docs) | list shared documents, read document (Cloud Run only) | "What does the onboarding document say about access requests?" |
| Workspace assistant (Slack + Jira + Google Docs) | Slack search and read thread, Jira search and read issue, Docs list and read (Cloud Run only; needs connections `slack/work` and `jira/work`) | "What did we decide about the release in Slack, and is there a Jira issue for it in project DEMO?" |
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
scripts/setup.sh            imports flows (--replace to overwrite; TARGET=cloud for Cloud Run)
scripts/ask.sh              ask a flow from the command line
scripts/cloud-env.sh        shared names of the cloud resources
scripts/30-cloud-infra.sh   APIs, service account, roles, Cloud SQL, secrets
scripts/31-build-images.sh  images via Cloud Build
scripts/32-deploy.sh        Cloud Run service from cloud/service.template.yaml
scripts/33-enable-iap.sh    Identity-Aware Proxy and who may sign in
scripts/34-oauth-registrations.sh  Slack and Jira app credentials -> Secret Manager (interactive)
cloud/                      Dockerfiles, Cloud Build config, Cloud Run service template
docs/IAM.md                 every role granted and why
docs/ACCOUNTS.md            what the owner creates for Slack, Jira, Google Docs
docs/SLACK-BOT.md           the Slack bot: how it works, what to set up, what it costs
scripts/build-flows.py      regenerates flows/ from the running server's node catalogue
```

## Findings so far

- The Slack and Jira nodes keep several node classes in one source file, like our first
  attempt did. Switching such a node to Tool Mode through the API works only when the
  request carries the node itself (`frontend_node`): Langflow then takes the class name
  from the node's metadata.
- Renaming an agent tool or switching one off by editing the node's tool list through
  the API makes every tool call fail with "Tool settings changed or are unavailable".
  The names stay as Langflow generates them (`build_matches`, `search_issues`, ...).
- A flow cannot be run over the REST API with the browser session of an IAP user: the
  run endpoint wants a Langflow API key. Flows of such a user are run from the Playground.
- A connection is referenced from a node as `<provider>/<handle>`, for example
  `slack/work`, and belongs to the person who made it.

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
