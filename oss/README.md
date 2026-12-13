# SRE assistant — open-source variant

The same scenario as the root project (a read-only SRE assistant investigating the
`patient` service), rebuilt on open-source components with no dependency on a specific
cloud. The only thing still taken from Google Cloud is the model (Gemini on Vertex AI),
and that sits behind a gateway where it can be swapped by configuration.

The comparison with the Google platform is in [`../docs/COMPARISON.md`](../docs/COMPARISON.md).

## Stack

| Role | Component | Licence | UI |
|---|---|---|---|
| Agent graph editor and runtime | **Langflow** 1.14 | MIT | <http://localhost:7860> |
| Agent traces, sessions, tokens, cost | **Langfuse** 4 (+ ClickHouse, Postgres, Redis, MinIO) | MIT (enterprise features excluded) | <http://localhost:3000> |
| Logs, metrics, service traces | **Grafana + Loki + Prometheus + Tempo** (`grafana/otel-lgtm`) | AGPL-3.0 / Apache-2.0 | <http://localhost:3001> |
| Collector | **Grafana Alloy** | Apache-2.0 | <http://localhost:12345> |
| Model gateway | **LiteLLM** proxy | MIT (enterprise features excluded) | API at <http://localhost:4000> |
| Tools: logs and metrics | **Grafana MCP server** (`mcp-grafana`) | Apache-2.0 | — |
| Tools: runbooks, incident memory | `sre-tools` (own MCP server, ~170 lines, Postgres) | this repo | — |
| System under observation | `patient` + a curl loop as load generator | this repo | <http://localhost:8081> |

```
 browser ── Langflow (graph editor, playground, API)
               │  agent(s)
               ├── LiteLLM ──► Gemini on Vertex AI (ADC, read-only mount)
               ├── mcp-grafana ──► Grafana ──► Loki / Prometheus
               ├── sre-tools ──► runbooks (files), incident memory (Postgres)
               ├── traces ──► Langfuse
               └── OpenTelemetry ──► Tempo / Prometheus
 patient, all containers ── stdout ──► Alloy ──► Loki        /metrics ──► Alloy ──► Prometheus
```

## Run

Requirements: Docker with Compose (about 6 GiB of RAM for the 16 containers), bash,
openssl, Python 3, and `gcloud auth application-default login` done once.

```
bash scripts/init-env.sh      # writes .env with random local secrets (git-ignored)
docker compose up -d --build
bash scripts/setup.sh         # MCP servers + flows in Langflow, model price, dashboard
```

On Windows run the scripts from Git Bash (`..\scripts\sh.cmd` does not apply here).

Logins are printed by `setup.sh`; passwords are in `.env`.

## Try it

```
bash scripts/fault.sh errors                       # break the patient
bash scripts/ask.sh "patient is failing. What is going on?"
bash scripts/fault.sh off
USER_ID=alice bash scripts/ask.sh "fault.sh off fixed it, record the investigation" SESSION_ID
USER_ID=bob   bash scripts/ask.sh "Have we seen incidents on patient before?"
FLOW=sre-team bash scripts/ask.sh "Is patient healthy and have we had incidents?"   # multi-agent graph
```

Or open Langflow, pick a flow and use **Playground**.

## Where to look

| What | Where |
|---|---|
| Agent graphs, node settings, prompts, tools | Langflow > flow `SRE assistant` / `SRE team (multi-agent)` |
| Model providers, MCP servers, API keys | Langflow > Settings |
| Every run: tree of model and tool calls with inputs and outputs | Langfuse > Tracing |
| Conversations grouped by session | Langfuse > Sessions |
| Tokens and cost per call / session / model | Langfuse > trace details, Dashboards |
| Service health, token rate, logs | Grafana > dashboard "SRE assistant (open-source stack)" |
| Ad-hoc log and metric queries | Grafana > Explore (Loki: `{service="patient"} \| json`) |
| HTTP and database spans of Langflow | Grafana > Explore > Tempo |
| Incident memory and its revisions | Postgres `sre` DB: tables `incident_memory`, `incident_memory_revision` |

## Files

```
docker-compose.yml         all services; includes langfuse/docker-compose.yml
langfuse/docker-compose.yml  the upstream Langfuse compose file, vendored unchanged
langflow/*.flow.json       the two agent graphs, exported from the editor
langflow/instruction.md    the single agent's prompt as plain text (for diffing)
litellm/config.yaml        model alias "sre-default" -> Vertex AI Gemini
alloy/config.alloy         log and metric collection
grafana/dashboard.json     the dashboard
sre-tools/                 MCP server: runbooks + incident memory
scripts/                   init-env, setup, ask, fault, export-flow
```

Workflow for changing an agent: edit in the Langflow UI, then
`bash scripts/export-flow.sh` and commit the JSON.

## Limits of this proof of concept

- A development setup: default Grafana login, one Langflow superuser, one fixed API
  key, plain HTTP between containers, `latest` image tags for several services.
- `setup.sh` was run against the live stack (everything "already exists"); importing
  the flows into an empty Langflow with it has not been exercised.
- The graphs were assembled half in the UI, half through the API (see COMPARISON.md).
- Remove everything, including data volumes: `docker compose down -v`.
