# SRE assistant — open-source variant

The same scenario as the root project (a read-only SRE assistant investigating the
`patient` service), rebuilt on open-source components with no dependency on a specific
cloud. The only thing still taken from Google Cloud is the model (Gemini on Vertex AI),
and that sits behind a gateway where it can be swapped by configuration.

The comparison with the Google platform is in [`../docs/COMPARISON.md`](../docs/COMPARISON.md).

## Stack

| Role | Component | Licence | UI |
|---|---|---|---|
| End-user chat | `web` (own, ~130 lines, stdlib) | this repo | <http://localhost:8090> |
| Agent graph editor and runtime | **Langflow** 1.14 | MIT | <http://localhost:7860> |
| Agent traces, sessions, tokens, cost | **Langfuse** 4 (+ ClickHouse, Postgres, Redis, MinIO) | MIT (enterprise features excluded) | <http://localhost:3000> |
| Logs, metrics, service traces, alerts | **Grafana + Loki + Prometheus + Tempo** (`grafana/otel-lgtm`) | AGPL-3.0 / Apache-2.0 | <http://localhost:3001> |
| Collector | **Grafana Alloy** | Apache-2.0 | <http://localhost:12345> |
| Model gateway: models, keys, spend | **LiteLLM** proxy (+ Postgres) | MIT (enterprise features excluded) | <http://localhost:4000/ui> |
| Tools: logs and metrics | **Grafana MCP server** (`mcp-grafana`) | Apache-2.0 | — |
| Tools: runbooks, incident memory | `sre-tools` (own MCP server, ~170 lines, Postgres) | this repo | — |
| System under observation | `patient` + a curl loop as load generator | this repo | <http://localhost:8081> |

```
 browser ── web chat ──► Langflow (graph editor, playground, API)
                            │  agent(s)
                            ├── LiteLLM ──► Gemini on Vertex AI (ADC, read-only mount)
                            ├── mcp-grafana ──(Viewer account)──► Grafana ──► Loki / Prometheus
                            ├── sre-tools ──► runbooks (files), incident memory (Postgres)
                            ├── traces ──► Langfuse
                            └── OpenTelemetry ──► Tempo / Prometheus
 patient, all containers ── stdout ──► Alloy ──► Loki        /metrics ──► Alloy ──► Prometheus
```

## How the components connect

The components are not isolated: they form one chain on a shared Docker network, with
Langflow in the middle.

```
web chat :8090 ─┐
ask.sh ─────────┼─► Langflow (agents, graphs)
Playground ─────┘      │
                       ├─► LiteLLM ─► Vertex AI (Gemini, via ADC)
                       ├─► MCP sre-tools ─► Postgres (runbooks, incident memory)
                       ├─► MCP grafana ─► Grafana ─► Loki (logs), Prometheus (metrics)
                       ├─► Langfuse (traces, sessions, tokens, cost)
                       └─► Tempo (the same traces over OpenTelemetry)

loadgen ─► patient ─┐
                    ├─ Alloy tails container logs ─► Loki
LiteLLM ────────────┘  and scrapes patient and LiteLLM metrics ─► Prometheus
```

- **Langflow → LiteLLM.** Agents call the model through the gateway under the alias
  `sre-default`; LiteLLM maps it to `gemini-3.5-flash-lite` on Vertex AI. Changing the
  model or the provider is an edit in `litellm/config.yaml`; the graphs stay untouched.
- **Langflow → Langfuse.** Langflow itself sends a trace of every run (graph nodes, model
  calls, tool calls). It is switched on by the Langfuse keys in Langflow's environment.
- **LiteLLM and Langfuse are not connected directly.** Token counts reach Langfuse inside
  the model response that LiteLLM returns to Langflow. Each computes cost on its own:
  LiteLLM from the prices in its config, Langfuse from the model price defined by
  `scripts/setup.sh`. The totals in the two UIs are close but independent.
- **Langflow → tools over MCP.** `sre-tools` (ours) serves runbooks and the incident
  memory from Postgres. `mcp-grafana` (official) gives the agent log and metric queries;
  it talks to Grafana under a separate read-only (Viewer) account.
- **Telemetry collection.** Alloy tails the logs of all containers into Loki and scrapes
  the metrics of `patient` and LiteLLM into Prometheus. Grafana is the single window onto
  Loki, Prometheus and Tempo, which is why the dashboard shows service metrics next to
  token usage.
- **Web chat** is a thin layer: it forwards the question to the Langflow API and adds the
  user name, which then shows up in the Langfuse session id.
- **Postgres `app-db`** is shared by three consumers: Langflow (flows, messages), the
  incident memory, and LiteLLM (keys, spend log). Langfuse has its own separate storage
  (Postgres, ClickHouse, MinIO, Redis).

If Langfuse or Grafana is down, the agents still answer and only observability is lost
(except the log and metric tool, which goes through Grafana). Without LiteLLM or Langflow
the system does not answer.

## Run

Requirements: Docker with Compose (17 containers, about 6 GiB of RAM), bash, openssl,
Python 3, and `gcloud auth application-default login` done once. On Windows run the
scripts from Git Bash.

```
bash scripts/init-env.sh      # writes .env with random local secrets (git-ignored)
docker compose up -d --build
bash scripts/setup.sh         # Grafana account/dashboard/alert, Langflow MCP servers + graphs, model price
bash scripts/smoke-test.sh    # optional: 24 end-to-end checks, ~5 minutes
```

`setup.sh` prints the URLs and which `.env` variable holds each password.
This sequence was verified from an empty state (no containers, no volumes).

## Review walkthrough

1. **Chat** <http://localhost:8090>: type a user name, ask
   "Have we had incidents on patient before?". Switch the agent selector to the team.
2. Break the service: `bash scripts/fault.sh errors`, wait ~2 minutes, ask
   "patient is failing, what is going on?". Then `bash scripts/fault.sh off` and tell
   the agent "fault.sh off fixed it, record the investigation".
3. **Langflow** <http://localhost:7860>: open `SRE assistant` and
   `SRE team (multi-agent)`. Look at the Agent node (model, instructions), the MCP nodes
   (list of enabled actions), Tool Mode on the specialist agents, the Playground button.
   Settings > MCP Servers and Settings > Model Providers hold the integrations.
4. **Langfuse** <http://localhost:3000>: Sessions (one per conversation, named
   `<user>:<id>`), open one: the tree of model and tool calls with prompts, arguments,
   results, tokens and cost. The end user is in the trace metadata as
   `langflow.tracing_user_id`.
5. **Grafana** <http://localhost:3001/d/sre-assistant>: request rate by status with the
   spike you caused, fault mode, gateway tokens, logs. Alerting > Alert rules: the rule
   "patient: more than 20% of requests fail" fires during the fault. Explore > Tempo:
   Langflow's HTTP and database spans.
6. **LiteLLM** <http://localhost:4000/ui>: the model alias `sre-default`, usage and
   spend per request.

## Scripts

| Script | What it does |
|---|---|
| `init-env.sh` | create or complete `.env` (keeps existing values) |
| `setup.sh` | idempotent configuration of the running stack |
| `smoke-test.sh` | end-to-end checks; exit code 0 when all pass |
| `ask.sh "question" [session]` | ask from the terminal; `USER_ID=alice`, `FLOW=sre-team` |
| `fault.sh errors\|latency\|off` | fault injection in the local patient |
| `export-flow.sh` | save the graphs edited in the UI to `langflow/*.flow.json` |

Changing an agent: edit in the Langflow UI, run `export-flow.sh`, commit the JSON.
`setup.sh` imports a graph only if it does not exist yet.

## Files

```
docker-compose.yml           all services; includes langfuse/docker-compose.yml
langfuse/docker-compose.yml  the upstream Langfuse compose file, vendored unchanged
langflow/*.flow.json         the two agent graphs, exported from the editor
langflow/instruction.md      the single agent's prompt as plain text (for diffing)
litellm/config.yaml          model alias "sre-default" -> Vertex AI Gemini, price
alloy/config.alloy           log and metric collection
grafana/                     dashboard and alert rule
sre-tools/                   MCP server: runbooks + incident memory
web/                         end-user chat
app-db/init.sql              extra databases (incident memory, LiteLLM)
```

## Security posture (it is a proof of concept)

Done: every UI needs a login (Grafana's default admin password and anonymous access
are replaced), secrets are random and local, the agent reads Grafana through a Viewer
account, tools are read-only (`mcp-grafana -disable-write`), ports are bound to
127.0.0.1, image versions are pinned.

Not done: TLS between containers; the web chat trusts the typed user name unless an
authenticating proxy sets `X-Forwarded-Email`; one Langflow superuser and one fixed API
key; no audit log; Langfuse stores prompts and tool results in clear text; the vendored
Langfuse compose file publishes MinIO on port 9090 on all interfaces.

## Known limitations

- Langflow appends the streamed answers of sub-agents to the coordinator's message.
  `web/main.py` and `ask.sh` cut them out again; the Langflow Playground shows them.
- The user shown by Langfuse (`userId`) is the owner of the Langflow API key. The end
  user is in the session id and in trace metadata, not in that field.
- Graphs were assembled half in the UI, half through the API (see COMPARISON.md).
- Remove everything, including data volumes: `docker compose down -v`.
