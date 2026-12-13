# Google Cloud platform vs an open-source stack

Two implementations of the same scenario (a read-only SRE assistant for the `patient`
service, with logs, metrics, runbooks and incident memory):

- **Google**: ADK agent on Gemini Enterprise Agent Platform (root of this repo,
  `docs/TOUR.md`, `docs/FINDINGS.md`).
- **OSS**: Langflow + Langfuse + Grafana LGTM + LiteLLM + MCP servers in Docker Compose
  (`oss/`), rebuilt from an empty state and checked by `oss/scripts/smoke-test.sh`
  (24 end-to-end checks).

Both were built and run on 2026-12-12/13; statements below are from what was observed,
and things not tried are marked as such.

## Component mapping

| Concern | Google | OSS |
|---|---|---|
| Agent definition | Python code (ADK) | visual graph in Langflow (JSON in git) |
| Agent runtime | Agent Runtime (managed, scale to zero) | Langflow server (a container you run) |
| Model access | Vertex AI directly | LiteLLM gateway -> Vertex AI (any provider by config) |
| Logs / metrics for the agent's tools | Cloud Logging / Monitoring MCP servers | Grafana MCP server -> Loki / Prometheus |
| Runbooks | ADK function tools | own MCP server (`sre-tools`) |
| Long-term memory | Memory Bank (managed, LLM consolidation, revisions) | Postgres table + full-text search in `sre-tools` (own code) |
| Sessions | Agent Platform Sessions | Langflow message store (Postgres) + Langfuse sessions |
| Agent traces | Cloud Trace + agent Traces tab | Langfuse |
| Logs / metrics / infra traces UI | Logs Explorer, Metrics Explorer, Trace Explorer | Grafana (Loki, Prometheus, Tempo) |
| Audit | Cloud Audit Logs | none equivalent (see below) |
| Identity of the agent | Agent Identity (per-agent principal, IAM) | whatever credentials each tool is given |
| Chat UI | own web chat on Cloud Run | own web chat (`oss/web`) for end users; Langflow Playground for editors |
| Alerting | Cloud Monitoring alert policy | Grafana alert rule (fired during the injected fault) |
| Model management | none needed | LiteLLM admin UI: model aliases, keys, spend per request |

## User interface

| Need | Google console | OSS |
|---|---|---|
| **Build an agent / agent graph visually** | No for ADK agents (code + redeploy). Agent Studio exists but is Preview and a separate path. | **Yes, Langflow**: node canvas, typed ports, tool mode per node, sub-agents as tools, prompt and model edited in place, run a node or the whole graph from the canvas. |
| Add an integration (MCP server) | code | Settings > MCP Servers (URL), then the server appears as a draggable component with a per-tool on/off list |
| Change the model | code + redeploy | dropdown on the Agent node; providers in Settings |
| Try the agent | Playground tab | Playground (chat, sessions, message log) |
| See one run step by step | Traces tab: spans, no prompt text by default | Langfuse: tree / timeline / graph, **with** prompts, tool arguments and results |
| Sessions | Sessions tab with events | Langfuse Sessions (traces grouped), Langflow message log |
| Tokens | dashboard, per session | Langfuse per call / trace / session |
| **Cost in money** | no (billing reports only) | **yes**, per call, once the model price is defined (one API call) |
| Logs | Logs Explorer | Grafana Explore / dashboard (LogQL) |
| Metrics, dashboards, alerts | Monitoring | Grafana + Prometheus; one alert rule, seen firing and recovering |
| One place for everything | one console | four UIs (Langflow, Langfuse, Grafana, LiteLLM), four logins |

### The graph editor in practice (the ComfyUI-like part)

What worked well:

- The single-agent graph (chat input -> agent -> chat output, two MCP toolsets) and the
  multi-agent graph (coordinator with two specialist agents as tools, each with its own
  MCP toolset) are both ordinary canvases; the structure of the system is visible at a
  glance, which the ADK code never shows.
- Registered MCP servers show up as ready-made components; turning "Tool Mode" on
  converts a component (including a whole Agent) into a tool for another agent.
- Model, instructions, max iterations, memory size are fields on the node.
- Every change is saved automatically and can be exported as JSON.

What was awkward:

- **Not everything can be scripted.** Tool mode changes a node's ports through UI
  logic, and there is no documented API to do it. The graphs here were created through
  the API from a starter template, tool mode was switched on in the UI, and the edges
  were added through the API again. Fully manual building works; fully automated does not.
- **Flow JSON is not reviewable**: ~300 KB per graph, because each node embeds its
  component's source code and full field definitions. Diffs in git are noisy; the
  prompt is kept separately in `oss/langflow/instruction.md` for that reason.
- Model providers and MCP servers live in Langflow's settings, not in the flow file,
  so a flow alone is not a complete definition of the agent.
- Secure defaults needed several environment variables before a local gateway could be
  used (`LANGFLOW_SSRF_ALLOWED_HOSTS`, `LANGFLOW_PROVIDER_CREDENTIAL_ALLOWED_HOSTS`
  with an explicit `http://`, a Fernet-format `LANGFLOW_SECRET_KEY`). Each failed with
  a clear error message, which is more than can be said for some of the Google errors.
- In a multi-agent run Langflow appends the streamed answers of sub-agents to the
  coordinator's message (its source code says suppressing this is "a separate change,
  tracked on its own"). The web chat and `ask.sh` cut them out using the tool-call
  records in the same message; the built-in Playground shows them.

## What the platform gives vs what had to be assembled

| Topic | Google | OSS |
|---|---|---|
| Time to a working agent with tools | hours, most of it on platform quirks (mTLS for Agent Identity, global-only model, renames) | hours, most of it on wiring containers and security defaults |
| Things to operate | none (managed) | 17 containers, ~6 GiB RAM idle on this machine; 4 stateful stores (2x Postgres, ClickHouse, MinIO) plus Redis; upgrades and backups are yours |
| Scale to zero | yes | no; a host runs all the time |
| Portability | Google only | any Docker host / Kubernetes; model provider swappable in `litellm/config.yaml` |
| Prompt and response capture | off by default, opt-in | on by default in Langfuse (masking is an enterprise feature) |
| Memory | managed, with consolidation and revision history | whatever you write; here ~60 lines of SQL without an LLM |
| Agent identity and least privilege | strong: per-agent principal, IAM roles, visible in audit logs | by hand: the agent's Grafana MCP server logs in with a Viewer account and has write tools disabled; nothing ties that identity to one agent or shows it in an audit trail |
| Who called the agent | Cloud Audit Logs (after enabling Data Access logs) | Langflow run endpoint is behind an API key; Langfuse `userId` is the key's owner. The end user travels in the request's `user_id` (trace metadata `langflow.tracing_user_id`) and in the session id (`alice:...`). As on Google, it is only as trustworthy as the caller: here an authenticating proxy in front of the web chat. |
| Audit of tool calls | audit log entries per MCP call, tamper-resistant | visible in Langfuse traces (with arguments, which Google's audit lacks) but not an audit log; Langfuse audit logs are an enterprise feature |
| Access control in the UIs | IAM | Langflow users and API keys; Langfuse project roles are an enterprise feature; Grafana roles |
| Governance (gateway policies, Model Armor) | available / partly Preview, not tried | LiteLLM (now with its database) offers keys, budgets and guardrails; only spend tracking was exercised |

## Tokens and cost of the same question

"patient is failing, what is going on and have we seen it before?" during an injected fault:

| | Google (after trimming the tool list) | OSS single agent | OSS multi-agent |
|---|---|---|---|
| Model calls | 3-5 | 8 | 17 |
| Input tokens | ~110,000 | 57,600 | 56,300 |
| Output tokens | ~500 | 650 | 1,300 |
| Model cost | ~$0.035 | $0.010 (from Langfuse) | $0.018 (from Langfuse) |
| Tokens before any tool result | 11,600 (53,400 before trimming) | ~5,200 | — |

Same model and list prices on both sides. The difference is prompt size: Grafana's MCP
tool definitions are much smaller than Google's, and the Loki/Prometheus results were
smaller than the Cloud Logging/Monitoring ones. The OSS figures come straight from the
tracing UI; the Google ones had to be read from span attributes.

Infrastructure cost is the opposite picture: Google idles at cents per day; the OSS
stack needs a machine with ~8 GiB of RAM running permanently.

## Things that went wrong on the OSS side

1. Langfuse 4 no longer serves the old read API (`/api/public/traces`); queries go
   through `/api/public/v2/observations`.
2. Token counts were zero until the gateway was told to include usage in streamed
   responses (`always_include_stream_usage`), because agent frameworks stream.
3. The MCP Python SDK is at 2.x: `FastMCP` is now `MCPServer`, and servers reject
   requests whose Host header is not allow-listed.
4. LiteLLM serves metrics at `/metrics/` (trailing slash), not `/metrics`.
5. Docker was not running on the machine; Rancher Desktop was started for the PoC.
   The `grafana/otel-lgtm` image ships with `admin/admin` and anonymous admin access;
   both are overridden in `docker-compose.yml`.
6. The agent called an active fault "currently failing" a few minutes after it had
   been switched off, because it looked at a 15-30 minute window: same model looseness
   as on the Google side.
7. `redis:7` and MinIO come with the Langfuse compose file; their licences (source-
   available / AGPL) should be checked before calling the whole stack "open source"
   in a strict sense. Grafana, Loki and Tempo are AGPL-3.0.

## Verdict

- If the priority is **a UI for building and changing agents and agent graphs, seeing
  prompts and tool calls, and cost per conversation**, the OSS stack is clearly ahead
  today: Langflow and Langfuse cover exactly the gaps listed for the Google console.
- If the priority is **operations, identity and audit** (no servers, per-agent
  identity, IAM, audit logs), Google is clearly ahead; the OSS stack leaves all of
  that to you.
- The two are not exclusive: LiteLLM, Langfuse (it accepts OpenTelemetry) and MCP
  servers can be put around an ADK agent too, and a Langflow flow can call Vertex AI.
  The realistic hybrid is: OSS for authoring and agent observability, the cloud for
  model serving and for running the containers.
