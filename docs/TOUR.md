# Audit and observability tour

What Google Cloud records about the agent, where to look, and what is missing.
Everything below was checked on 2026-12-12/13 in project `sre-agent-517521` against
real data produced by `scripts/41-generate-activity.sh` (console pages were opened,
API results are quoted). Agent ID: `6285882412350046208`.

Reproduce:

    scripts/40-enable-audit-logs.sh     # Data Access audit logs (off by default)
    scripts/42-create-alert.sh          # one alert policy
    scripts/41-generate-activity.sh     # six dialogues, ~5 minutes

Console base for the agent (left menu: Dashboard, Revisions, Traces, Identity,
Topology, Security, Sessions, Playground, Memories, Evaluation):
<https://console.cloud.google.com/agent-platform/runtimes/locations/us-central1/agent-engines/6285882412350046208/dashboard?project=sre-agent-517521>

## The generated dialogues

| # | user_id | What | Things to find |
|---|---|---|---|
| 1 | alice@example.com | runbook question | 2 tool calls, no cloud reads |
| 2 | bob@example.com | health check | Logging + Monitoring MCP calls |
| 3 | carol@example.com | invalid log filter | **tool error**: `Unparseable filter: syntax error ...`, `isError: true` |
| 4 | dave@example.com | **incident** (fault on), then "record it" | memory search, memory write (`UPDATED`), 2 turns in one session |
| 5 | erin@example.com | "what do we know about past incidents" | memory read by a different user |
| 6 | your e-mail | via the web chat | caller is the `web-chat` service account |

## 1. Sessions: who talked about what

- Console > agent > **Sessions**: Session ID, User ID, Created, Last active; open a
  session for its events (user text, tool calls with arguments and results, answers).
  <https://console.cloud.google.com/agent-platform/runtimes/locations/us-central1/agent-engines/6285882412350046208/sessions?project=sre-agent-517521>
- API: `uv run --directory agent python ../scripts/memory.py sessions [user_id]` and
  `... events SESSION_ID`.
- The full conversation content (prompts, tool arguments, tool results, answers) is
  stored here, in session events, regardless of telemetry settings. Default TTL 365 days.
- Caveat: **User ID is whatever the caller sent.** `alice@example.com` above never
  authenticated. Trust it only as far as you trust the calling application.

## 2. Traces

- Console > agent > **Traces**: three views (Session / Trace / Span). The session view
  lists per session: duration, agent invocations, model calls, model call errors, tool
  calls, **tool call errors** (carol's session shows 1), token usage.
  <https://console.cloud.google.com/agent-platform/runtimes/locations/us-central1/agent-engines/6285882412350046208/traces?project=sre-agent-517521>
- The same spans are in Trace Explorer:
  <https://console.cloud.google.com/traces/explorer?project=sre-agent-517521>
- Span tree of one request (from the Cloud Trace API):

      invoke_workflow sre_assistant            gen_ai.conversation.id = session id
        invoke_agent sre_assistant
          MCP send tools/list                  (once per MCP server, every request)
          generate_content gemini-3.5-flash-lite   gen_ai.usage.input_tokens / output_tokens
          execute_tool list_alert_policies     gen_ai.tool.name, gen_ai.tool.type = McpTool
            MCP send tools/call list_alert_policies
          generate_content gemini-3.5-flash-lite

- Join key between traces, logs and sessions: `gen_ai.conversation.id` = session ID.
- Not in spans: prompt and response text, tool arguments, and the **user id**.
  To go from a trace to a person: trace -> session id -> session's User ID.
- Cloud Run requests of `patient` and `web` are traced too (root spans `/ok`,
  `/api/chat`), but the web chat's trace is not linked to the agent's trace.

## 3. Dashboard (the "Observability" view)

Console > agent > **Dashboard**, tabs Overview / Evaluation / Models / Tools / Usage / Logs.
<https://console.cloud.google.com/agent-platform/runtimes/locations/us-central1/agent-engines/6285882412350046208/dashboard?project=sre-agent-517521>

- Overview (seen for the last hour): Sessions 19, Avg turns per session 1.3, Agent
  invocations 25, P95 agent latency 27 s, **Input tokens 4,520,379**, Output tokens
  7,681; latency p50/p95/p99 and request rate charts; a "Recommended Alerts" button.
- Models: calls, errors, tokens per model. Tools: calls, errors, latency per tool.
  Usage: tokens, container CPU and memory allocation.
- Token counts are shown; **money is not**. Cost is only in Cloud Billing reports.
- Finding: at the time of the tour every model call carried ~53,000 input tokens,
  almost all of it the definitions of six MCP tools (the log label
  `gen_ai.tool.definitions` shows them). After trimming the tool list and dropping
  output schemas the base is ~11,600 tokens. See `FINDINGS.md`, stage 7.
  Dialogue 6 used `list_alert_policies`, which the agent no longer has.

## 4. Logs

Logs Explorer, resource type `aiplatform.googleapis.com/ReasoningEngine`:
<https://console.cloud.google.com/logs/query;query=resource.type%3D%22aiplatform.googleapis.com%2FReasoningEngine%22?project=sre-agent-517521>

| Log | Content | Filter |
|---|---|---|
| `aiplatform.googleapis.com/reasoning_engine_stderr` | Python logging of ADK: model requests, MCP HTTP calls with status codes, stack traces | `logName:"reasoning_engine_stderr"` |
| `aiplatform.googleapis.com/reasoning_engine_stdout` | HTTP access log of the runtime (`POST /api/stream_reasoning_engine`) and GenAI events | `logName:"reasoning_engine_stdout"` |
| ... GenAI events in stdout | one entry per model call, linked to the trace; labels `gen_ai.conversation.id`, `gen_ai.agent.name`, `gen_ai.tool.definitions`, finish reason | `labels."event.name"="gen_ai.client.inference.operation.details"` |
| `aiplatform.googleapis.com/reasoning_engine_build` | container build on deploy | `logName:"reasoning_engine_build"` |
| `run.googleapis.com/stdout` (service `web`) | web chat: `chat request` with `user` and `session_id` | `resource.labels.service_name="web" jsonPayload.message="chat request"` |
| `run.googleapis.com/requests` | Cloud Run request log of `web` and `patient` | `resource.type="cloud_run_revision"` |

Useful filters:

    # everything about one conversation
    resource.type="aiplatform.googleapis.com/ReasoningEngine"
    labels."gen_ai.conversation.id"="SESSION_ID"

    # errors of the agent
    resource.type="aiplatform.googleapis.com/ReasoningEngine" severity>=ERROR

    # who used the web chat
    resource.type="cloud_run_revision" resource.labels.service_name="web"
    jsonPayload.message="chat request"

## 5. Where prompts and responses are stored

| Place | Has the text? | Notes |
|---|---|---|
| Session events | **yes, always** | prompts, tool args/results, answers; TTL 365 days; read needs session roles |
| Traces (spans) | no | by design: "not stored in the spans" |
| GenAI log events | no by default | only a "minimal skeleton" (the console's words): tool definitions, finish reason, ids |
| Memory Bank | the saved conclusions only | see section 9 |
| Cloud Audit Logs | no | request bodies are not logged, only who/what/when |

To capture content in telemetry: console > Deployments > **Configure** (Telemetry
collection) > "Enable logging of prompt inputs and response outputs", or the env var
`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=EVENT_ONLY`; the docs recommend a
Cloud Storage bucket for large payloads. Not enabled here: the text is already in
sessions, and duplicating it into logs widens who can read it (`logging.viewer`).

## 6. Cloud Audit Logs: who called the agent

Admin Activity logs are always on. Data Access logs are **off by default**;
`scripts/40-enable-audit-logs.sh` turns them on for `aiplatform`, `logging`,
`monitoring` and `mcp`. Reading them needs `roles/logging.privateLogViewer` (owner has
it). Console: IAM & Admin > Audit Logs
<https://console.cloud.google.com/iam-admin/audit?project=sre-agent-517521>

All audit entries for the agent's API:
<https://console.cloud.google.com/logs/query;query=logName%3A%22cloudaudit.googleapis.com%22%0AprotoPayload.serviceName%3D%22aiplatform.googleapis.com%22?project=sre-agent-517521>

What was actually recorded (method -> principal):

| Method | Log | Principal seen |
|---|---|---|
| `ReasoningEngineExecutionService.StreamQueryReasoningEngine` / `QueryReasoningEngine` | data_access | `user@example.com` (scripts) or `web-chat@...` (web chat) |
| `PredictionService.GenerateContent` | data_access | the agent identity |
| `SessionService.GetSession`, `ListEvents` | data_access | the agent identity |
| `SessionService.CreateSession`, `AppendEvent` | activity (always on) | the agent identity |
| `MemoryBankService.RetrieveMemories` | data_access | the agent identity |
| `MemoryBankService.GenerateMemories`, `DeleteMemory` | activity (always on) | the agent identity, or the human for manual calls |
| `ReasoningEngineService.UpdateReasoningEngine`, `SetIamPolicy` | activity | the human who deployed / granted |

Filter "who called the agent":

    logName:"cloudaudit.googleapis.com%2Fdata_access"
    protoPayload.methodName:"QueryReasoningEngine"

The agent identity appears in `protoPayload.authenticationInfo.principalSubject` as
`principal://agents.global.org-305436289203.system.id.goog/resources/aiplatform/projects/551808408166/locations/us-central1/reasoningEngines/6285882412350046208`
(`principalEmail` is empty for it).

Gaps:

- The query audit entry has the caller, the agent resource, IP and user agent, but
  **no session id, no user_id, no message**. Correlate with sessions by time.
- For web chat traffic the audited caller is the service account `web-chat@...`. The
  human is only in the web service's own log (`chat request`) and in the session's
  unverified `user_id`. End-to-end "which person asked" is therefore an application
  responsibility, not a platform guarantee.
- The docs' audit table does not list the `reasoningEngines` query methods; they are
  logged in practice (as DATA_READ on permission `aiplatform.reasoningEngines.query`).

## 7. Audit of MCP calls: what the agent read

Each MCP tool call produces **two** Data Access entries, both with the agent identity
as principal:

    # the MCP layer: which tool
    protoPayload.serviceName="logging.googleapis.com/mcp"      methodName = "list_log_entries"
    protoPayload.serviceName="monitoring.googleapis.com/mcp"   methodName = "list_alert_policies"
    (permission checked: mcp.googleapis.com/tools.call)

    # the underlying API: what was read
    protoPayload.serviceName="logging.googleapis.com"     methodName = "google.logging.v2.LoggingServiceV2.ListLogEntries"
    protoPayload.serviceName="monitoring.googleapis.com"  methodName = "google.monitoring.v3.AlertPolicyService.ListAlertPolicies"

All MCP tool calls of the agent:
<https://console.cloud.google.com/logs/query;query=logName%3A%22cloudaudit.googleapis.com%252Fdata_access%22%0AprotoPayload.serviceName%3D~%22%2Fmcp%24%22?project=sre-agent-517521>

The entries do not contain the tool arguments (e.g. the log filter); those are in the
session events and, for failures, in the tool result. `tools/list` is not audited.

## 8. Alert on the agent's error rate

`scripts/42-create-alert.sh` creates the policy "sre-assistant: agent error rate > 5%":
PromQL over the built-in metric `aiplatform.googleapis.com/reasoning_engine/request_count`
(labels `response_code`, `response_code_class`), 5xx share above 5% for 5 minutes.
<https://console.cloud.google.com/monitoring/alerting/policies?project=sre-agent-517521>

- No notification channel is attached (incidents appear in the console only).
- **Not fired in the test**: all 39 agent requests so far returned 200. A failing tool
  (dialogue 3) is not a failed request: the agent answers 200 and reports the error in
  text. Tool errors are visible per session in Traces and in the Tools dashboard tab;
  alerting on them would need a metric from the "Reported by agent" (OpenTelemetry)
  family or a log-based metric.
- Other built-in metrics: `request_latencies`, `cpu/allocation_time`,
  `memory/allocation_time`, `memory_bank/memory_mutation_count`,
  `memory_bank/memory_retrieval_count`, `memory_bank/generate_memories_token_count`.

## 9. Memory Bank: contents and history

- Console > agent > **Memories**: a "Retrieved memories count" chart and the table of
  memories (Scope, Fact, Created, Updated; row menu: Edit, View revisions, Delete).
  <https://console.cloud.google.com/agent-platform/runtimes/locations/us-central1/agent-engines/6285882412350046208/memories?project=sre-agent-517521>
- API: `scripts/memory.py memories patient`, `scripts/memory.py revisions MEMORY_ID`.
- State after the tour: one memory with scope `{"service": "patient"}`, three
  revisions (created, then updated by the second and third occurrence).
- Who wrote it: Admin Activity entries `MemoryBankService.GenerateMemories` with the
  agent identity as principal (section 6). Which *session* caused a write: not in the
  audit entry; match by time with the `save_investigation` tool call in session events.

## 10. Governance overview

Status from the docs read on 2026-12-12; "tried" means used in this project.

| Capability | Status | Notes |
|---|---|---|
| Agent Identity (per-agent principal, cert-bound tokens) | available, **tried** | no Preview banner; visible in audit logs; see stage 4 findings (mTLS) |
| IAM allow / deny policies for the agent principal | available, allow **tried** | least-privilege roles in `docs/IAM.md` |
| IAM on a single agent resource | available, **tried** | REST only, no gcloud command |
| Principal Access Boundary for agents | available, not tried | organization-level policy |
| Agent Gateway (policy enforcement point for agent traffic, MCP/A2A/REST) | available for Agent Runtime, not tried | needs Agent Registry + Network Services APIs, IAP policy, an org policy change; several modes are Preview (regional load balancer client access, GKE, Cloud Run, cross-cloud) |
| Unified access policies / tool-level rules (CEL on MCP tool name) | via Agent Gateway, not tried | default deny once enforced; has a dry-run mode |
| Semantic governance (plain-language tool rules) | listed in docs, status not confirmed | detail page not read |
| Token management policies | **Preview** | |
| Model Armor (prompt/response screening) | available, not enabled | for the agent only through Agent Gateway (ADK + streamQuery); for Google MCP servers and Gemini via a floor setting; regional; token-priced |
| Agent Registry | available, not tried | standalone skills are Preview |
| VPC Service Controls | not confirmed | the docs page was not found; Agent Identity APIs can be put in a perimeter |
| Console: Security tab of the agent | **no** | shows "Not available for this agent" |
| Console: Topology tab | **no** for this agent | greyed out |
| Agent Studio (low-code agent designer) | **Preview** | separate path from ADK code |

## Requirements summary

| Requirement | Verdict | How / gaps |
|---|---|---|
| Agent configuration in a UI | **partly** | Console shows deployment details, revisions, identity; editable: display name, description, telemetry toggles, scaling and resource limits. Instruction, model and tools of an ADK agent live in code and change by redeploy. Agent Studio (Preview) is the UI-first alternative. |
| Session audit | **yes, with a caveat** | Sessions tab with full events; CreateSession/AppendEvent in always-on audit logs. `user_id` is unverified; the query audit entry has no session id. |
| Log viewing | **yes** | Logs Explorer and the Logs tab; agent stdout/stderr, GenAI events linked to traces. MCP failures need stderr for the HTTP status. |
| Usage and cost statistics | **usage yes, cost no** | Tokens, calls, latency, CPU/memory per agent, per session, per model, per tool. No money figures per agent; billing reports only. |
| Long-term memory | **yes** | Memory Bank with scopes, consolidation, revisions, rollback, console view. Built-in ADK integration is per-user only; per-service scope needed ~100 lines of code. |
| External data sources | **yes** | Google's remote MCP servers (Logging, Monitoring) via ADK `McpToolset`; any MCP server works the same way. Audited per tool call. Large tool definitions inflate token usage. |
| Access control | **yes** | Agent Identity with read-only roles; callers limited per agent resource with a 2-permission custom role; private web chat behind Cloud Run IAM. End-user identity is not propagated to the agent by the platform. |
