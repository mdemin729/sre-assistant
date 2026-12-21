# Findings and deviations from the plan

Everything where the docs disagree with the plan, what turned out to be Preview, and
what is awkward goes here. The summary comes first, per-stage details follow.

## Summary (stage 8)

The goal was to judge the platform around the agent. Verdict per topic; details are in
the per-stage sections below and in `docs/TOUR.md`.

| Topic | Verdict |
|---|---|
| Managed deployment | Works: one CLI command, scale to zero, in-place updates keep the resource ID. ~6 minutes per deploy. |
| Sessions | Work out of the box with ADK, visible in console and API. `user_id` is unverified. |
| Traces, dashboard | Work out of the box after `--otel_to_cloud`; tokens, latency, tool errors per session. No prompt text by default. |
| Audit | Good once Data Access logs are enabled (off by default): caller of the agent, every model call, every MCP tool call under the agent's own identity. No session/user in the audit entry. |
| Long-term memory | Works, with revisions and console view. Built-in ADK integration is per-user; per-service scope needed custom tools. |
| MCP data sources | Work with read-only roles. Needed undocumented knowledge (mTLS host for Agent Identity) and prompt-size care. |
| Access control | Strong for the agent (Agent Identity, least privilege) and for callers (IAM on one agent). End-user identity is not propagated. |
| Agent configuration in a UI | Mostly no for ADK agents: code + redeploy. |
| Cost visibility | Tokens yes, money no. |

### What cost the most time

1. Agent Identity + Google MCP servers: 401 until the `*.mtls.googleapis.com` hosts
   were used; found in an ADK source comment, not in the docs (stage 4).
2. The model is only served from `global` for this project while everything else is
   regional (stage 1).
3. Renames in flight: Vertex AI Agent Engine -> Agent Runtime, `vertexai` ->
   `agentplatform`, docs moving between `/gemini/platform/` and
   `/gemini-enterprise-agent-platform/`; pages and commands (e.g.
   `gcloud beta ai reasoning-engines`) that do not exist yet.
4. Prompt size: 53,000 tokens per model call from MCP tool definitions until trimmed
   (stage 7).

### Preview / not available (nothing was worked around)

Agent Studio (Preview); token management policies (Preview); several Agent Gateway
modes (Preview); Security and Topology tabs of the agent in the console (not
available for this agent). Agent Gateway, Model Armor, Principal Access Boundary and
Agent Registry are available but were not set up (org-level prerequisites).

### Approximate cost

Prices read on 2026-12-12 from the Google Cloud pricing pages (USD):

| Item | Price |
|---|---|
| Gemini 3.5 Flash-Lite, global | $0.30 / 1M input tokens ($0.03 cached), $2.50 / 1M output tokens |
| Agent Runtime compute | $0.085 / vCPU-hour, $0.009 / GiB-hour; "idle time ... between turns is not billed" |
| Sessions, Memory Bank | $0.30 / GiB-month storage; $0.085 per 3M reads / per 1M writes; generation tokens billed as model tokens |
| Cloud Run (us-central1) | $0.000024 / vCPU-second, $0.0000025 / GiB-second; free per month: 180,000 vCPU-s, 360,000 GiB-s, 2M requests (per billing account) |
| Cloud Scheduler | $0.10 per job per 31 days |
| Cloud Logging | $0.50 / GiB after 50 GiB per project per month |
| Cloud Trace | $0.20 / 1M spans after 2.5M per billing account per month |

Not verified: the price of an alert policy, any free allotment of Scheduler jobs, and
whether Agent Runtime bills instance time beyond request processing.

Estimate for this project as deployed:

| Component | Per day |
|---|---|
| Standing: 3 Scheduler jobs | ~$0.01 |
| Standing: `patient` handling ~3,000 scheduled requests | $0 inside the Cloud Run free tier, otherwise up to ~$0.10 |
| Standing: agent, web chat (scaled to zero), logs, traces, alert | ~$0 at this volume |
| **Idle total** | **about $0.01 - $0.10 per day** |
| One investigation question (3 model calls, ~110,000 input tokens with tool results) | ~$0.035 model + ~$0.001 runtime |
| One runbook-only question (~40,000 input tokens) | ~$0.012 |
| 20 investigation questions a day | ~$0.70 |

So a day of light use is **under $1**, dominated by input tokens. For reference, the
hour of stage 7 testing before the prompt was trimmed used 4.5M input tokens, about
$1.36. These are estimates from list prices and measured token counts, not from a
billing report; check Billing > Reports after a day for the real figure.

### Teardown

`scripts/99-teardown.sh <PROJECT_ID>` deletes everything created here (written, syntax
checked, never executed). The simplest complete cleanup is deleting the project.

## Stage 0 (docs read on 2026-12-12)

### Discrepancies and open questions

1. **The MCP servers require admin roles according to the docs.** "Use the Cloud Logging
   MCP server" and "Use the Cloud Monitoring MCP server" list `roles/mcp.toolUser` plus
   `roles/logging.admin` / `roles/monitoring.admin` as required. That contradicts the
   read-only requirement. All tools on both servers are read tools (`list_log_entries`,
   `list_timeseries`, `list_alert_policies`, ...), so in stage 4 we test whether
   `roles/logging.viewer` / `roles/monitoring.viewer` are enough. Record the result here.
2. **REST method.** The ADK docs show `...reasoningEngines/ID:query`; the streaming
   `:streamQuery` is not mentioned on the pages read. Clarify in stage 2 for `ask.sh`.
3. **Agent Identity is enabled through `v1beta1`**
   (`http_options=dict(api_version="v1beta1")`), and the docs call `v1beta1` the channel
   for Preview features. Yet the quickstart uses `identity_type=AGENT_IDENTITY` with no
   Preview label. Without the flag Agent Runtime runs as a service account. Decide
   (Agent Identity vs service account) in stage 4 — ask the owner.
4. **uv is not mentioned in the docs** — only `pip` and `venv`. We use `uv` as a more
   convenient drop-in (same packages: `google-adk`,
   `google-cloud-aiplatform[agent_engines,adk]>=1.112`).
5. **Old names are still around.** The API resource is still `reasoningEngines`, the
   command is `adk deploy agent_engine`, env vars are `GOOGLE_CLOUD_AGENT_ENGINE_*`, and
   the locations link on adk.dev points to `agent-builder/locations`.

### Confirmed

- `us-central1` supports Agent Runtime, Sessions and Memory Bank (and Agent Gateway).
- The Logging (`https://logging.googleapis.com/mcp`) and Monitoring
  (`https://monitoring.googleapis.com/mcp`) MCP servers are enabled together with their
  API; there is no separate step. Auth is OAuth 2.0 + IAM.
- Agent telemetry: `GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true`; prompt and response
  text is separate: `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`.
- Python 3.10+ (3.11.15 locally).
- The project sits inside an organization, so org policies may apply and the Agent
  Identity trust domain will be the `org-...` form.

## Stage 1 (docs read on 2026-12-12)

1. **Model: `gemini-3.5-flash-lite`.** Examples in the docs disagree
   (`gemini-3.5-flash`, `gemini-flash-latest`, `gemini-2.5-flash`). The ADK docs warn
   that the `gemini-flash-latest` alias "may not work" on a regional endpoint, and
   `gemini-2.5-flash-lite` was retired on 2026-10-20. `gemini-3.5-flash-lite` is the
   newest Flash-Lite with a documented model ID. **Prices not verified:** the pricing
   page could not be read automatically — check by hand before stage 8.
   **Models are not served from `us-central1` for this (new) project.** Tested
   2026-12-12: `gemini-3.5-flash-lite`, `gemini-3.5-flash` and `gemini-3.1-flash-lite`
   all return `404 NOT_FOUND` on the `us-central1` endpoint and work on `global`. So the
   model location is `global` while Agent Runtime, Sessions and Memory Bank stay in
   `us-central1`. Open question for stage 2: Agent Runtime sets `GOOGLE_CLOUD_LOCATION`
   itself, so the model location may need to be set explicitly in code.
2. **Env var renamed.** `GOOGLE_GENAI_USE_VERTEXAI` is now `GOOGLE_GENAI_USE_ENTERPRISE`
   (the old name still works on older ADK versions).
3. **Layout deviation from the plan.** Runbooks live in `agent/sre_assistant/runbooks/`
   rather than `agent/runbooks/`: `adk web` treats every sub-directory of its working
   directory as an agent, so the agent has to be a package one level below `agent/`,
   and the runbooks must be inside that package to be shipped with it.
4. **The dev UI docs are thin.** The `adk web` page lists features (chat, sessions,
   state, event history) but does not document the individual tabs.

## Stage 2 (docs read on 2026-12-12)

### Ways to deploy an ADK agent to Agent Runtime

- **`adk deploy agent_engine`** (used here): one CLI command; packages the agent folder,
  generates a Dockerfile and lets Agent Runtime build it. No staging bucket. Best fit
  for a single agent and a scripted, repeatable deploy.
- **Agent Platform SDK** (`client.runtimes.create(...)`): the same thing from Python,
  with every option exposed — from a pickled object (needs a Cloud Storage bucket; meant
  for notebooks), from source files, from a Git repo (Developer Connect), from a
  Dockerfile or from a ready container image. The docs recommend the source-file
  variant for CI/CD.
- **agents-cli / Agent Starter Pack**: scaffolds a whole project around the agent with
  Terraform and CI/CD pipelines. Aimed at production set-ups; overkill for this demo.
  There is no "deploy from the console" path.

### Discrepancies

1. **The SDK was renamed again and the docs lag behind.** The quickstart installs
   `google-cloud-aiplatform[agent_engines,adk]` and calls
   `vertexai.Client(...).agent_engines.create`. ADK 2.16 actually requires the
   `google-cloud-agentplatform>=2.2` package (`import agentplatform`,
   `client.runtimes.*`) and fails without it. It is not pulled in by `google-adk`.
2. **`--staging_bucket` is deprecated** ("no longer required or used"), although the
   quickstart still requires a bucket. So are `--env_file`, `--requirements_file`,
   `--adk_app`, `--trace_to_cloud` (use `--otel_to_cloud`).
3. **REST:** both methods exist. `:query` for plain calls (create a session),
   `:streamQuery?alt=sse` for asking the agent. The curl example in the docs has a
   trailing comma and is invalid JSON.
4. **`client.runtimes.list()` returns objects without the callable methods**
   (`async_stream_query` etc.); they are attached only by `client.runtimes.get(name=...)`.
5. **The console URL printed by the CLI is the old one** (`/vertex-ai/agents/agent-engines/...`);
   the docs call the page "Deployments" at `/agent-platform/runtimes`.
6. **Model location in the cloud** — solved in code:
   `Gemini(model=..., client_kwargs={"enterprise": True, "location": "global"})`, so
   `GOOGLE_CLOUD_LOCATION` stays `us-central1` for the runtime, sessions and memory.

### Observed

- Deployment took about 6 minutes.
- Sessions work out of the box: the deployed agent keeps the dialogue by `session_id`
  with no configuration (ADK connects to Agent Platform Sessions automatically).
- The created resource already has a `memoryBankConfig` block — Memory Bank is attached
  by default (to be used in stage 5).
- Identity: without extra flags the agent runs as the shared service agent
  `service-PROJECT_NUMBER@gcp-sa-aiplatform-re.iam.gserviceaccount.com`. To be replaced
  in stage 4.
- Defaults are generous: `min_instances=1`, `max_instances=100`, 4 vCPU / 4Gi. We set
  0 / 1 / 1 vCPU / 2Gi in `.agent_engine_config.json`. The docs say idle time is
  currently not billed even with `min_instances > 0`, "subject to change".
- Telemetry: `--otel_to_cloud` sets `GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true` and
  `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false` (prompt/response text is not captured by
  default; revisit in stage 7).
- **Prices still not verified** (runtime vCPU/GiB-hours, sessions, memory): the pricing
  pages could not be read automatically.
- **The console needs an API the docs never mention.** Opening the deployed agent in the
  console shows "API is not enabled: apphub.googleapis.com" (App Hub). None of the
  quickstart / deploy pages list it. Added to `scripts/00-enable-apis.sh`.

## Stage 3

- **`gcloud run deploy --source` fails in a fresh project.** Cloud Build runs as the
  default Compute Engine service account, which has no roles in a new project inside an
  organization (`storage.objects.get denied`). Fixed with a dedicated build account
  (`run-builder`, `roles/run.builder`) passed via `--build-service-account`.
- **New service accounts are not usable immediately.** Deploying right after
  `service-accounts create` fails with `iam.serviceaccounts.actAs denied`; the scripts
  wait 15 seconds after creating one.
- **The patient is private** (`--no-allow-unauthenticated`); Cloud Scheduler calls it
  with an OIDC token of `patient-invoker`, and `scripts/fault.sh` with the caller's own
  identity token.
- **The fault mode is in-memory**, which is why the service is capped at one instance.
  It resets to `off` if the instance restarts (the once-a-minute traffic keeps it alive).
- **Cloud Run prints two URLs** for the same service (`patient-<number>.us-central1.run.app`
  and `patient-<hash>-uc.a.run.app`); both work.
- **Load:** `/ok` and `/slow` every minute, `/error` every 10 minutes — three Cloud
  Scheduler jobs, which is exactly the free allowance per billing account.

## Stage 4 (docs read on 2026-12-12)

Decision: the agent uses **Agent Identity** (owner's choice), not a service account.

### What worked

- **Viewer roles are enough for the MCP servers.** The docs require `roles/logging.admin`
  and `roles/monitoring.admin`; the agent works with `roles/mcp.toolUser` +
  `roles/logging.viewer` + `roles/monitoring.viewer`. (Not tested: whether
  `roles/mcp.toolUser` can be dropped too.) Every tool on both servers is marked read-only.
- **An existing agent can be switched to Agent Identity in place** — the docs do not say
  so. Adding `"identity_type": "AGENT_IDENTITY"` to `.agent_engine_config.json` and
  redeploying kept the same resource ID; `spec.effectiveIdentity` changed from the
  shared service agent to `agents.global.org-<ORG>.system.id.goog/resources/aiplatform/...`.
- The MCP servers need no enabling beyond their APIs, and `tools/list` needs no auth.

### Problems

1. **Agent Identity + MCP fails with 401 out of the box, and no doc explains why.**
   Agent Identity tokens are bound to the agent's X.509 certificate and are accepted
   only over mutual TLS on the `*.mtls.googleapis.com` hosts. ADK does set up the mTLS
   channel automatically for `McpToolset`, but keeps talking to the plain host
   (`logging.googleapis.com`), where the bound token is rejected with
   `401 Unauthorized`. The fix is to use `https://logging.mtls.googleapis.com/mcp` and
   `https://monitoring.mtls.googleapis.com/mcp` when running in Agent Runtime
   (see `cloud_tools.py`). The docs only mention `*.googleapis.com/mcp`; the mTLS host
   rule was found in an ADK source comment. The documented alternative is to opt out of
   token binding, which the docs "strongly discourage" — not used.
2. **Errors are opaque.** The model (and the event stream) only sees
   `MCP tool execution failed: Server returned an error response`; the HTTP status is
   only in the agent's logs in Cloud Logging. Without roles and with the wrong host the
   symptom is identical.
3. **No ADK sample for Google's own MCP servers.** Neither adk.dev nor the Logging /
   Monitoring pages show how to authenticate `McpToolset` with ADC; we use
   `header_provider` to attach a fresh token.
4. **`x-goog-user-project`** is needed with user credentials locally but must not be
   sent by the agent identity (it would need `serviceusage.serviceUsageConsumer`).
5. **Project ID vs number.** In Agent Runtime `GOOGLE_CLOUD_PROJECT` is the project
   *number*; locally it is the ID. Both work in resource names.
6. **The agent identity's v1beta1 fields** (`identityType`, the identity principal) are
   only returned by the `v1beta1` API. Agent Identity itself is not labelled Preview
   on the pages read.
7. **`google-adk[mcp]`** must be listed in the agent's own `requirements.txt`; the
   file ADK generates by default has no MCP client.

### Model quality note

`gemini-3.5-flash-lite` finds the fault and the right runbook, but is loose with
numbers ("100% of requests fail" from a sample of log entries). Good enough for the
demo; a larger model would be the first thing to change for real use.

## Stage 5 — Sessions and Memory Bank

1. **ADK's built-in memory is user-scoped only.** `VertexAiMemoryBankService` (wired
   automatically in Agent Runtime) hard-codes the scope `{app_name, user_id}`; the docs
   show no way to change it. A per-service scope therefore needs custom tools calling
   `client.memory_banks.memories.*` directly (`memory_tools.py`). See `docs/MEMORY.md`.
2. **No new IAM roles were needed.** The agent identity's default
   `roles/aiplatform.agentContextEditor` covers reading and writing its own Memory Bank
   and sessions. The SDK calls also work over the agent's mTLS-bound credentials with
   no special handling (unlike MCP in stage 4).
3. **Consolidation merges repeated incidents.** Saving the second occurrence of the same
   fault produced `UPDATED` on the existing memory (one memory, two revisions) rather
   than a second memory. Good against duplicates, but the per-occurrence history lives
   only in revisions (kept 365 days by default). `memories.create` would keep one
   memory per incident; not used.
4. **Default memory topics are about users** (preferences, personal info). They did not
   interfere, because `direct_memories_source` skips extraction; generating memories
   from whole sessions would need custom topics for incident knowledge.
5. **Docs vs SDK:** the docs show `memories.delete(..., config={"wait_for_completion": True})`;
   SDK 2.x rejects that config key (`extra_forbidden`). Plain `delete(name=...)` works.
6. **`google-cloud-agentplatform` must be in the agent's `requirements.txt`** once the
   agent code imports it.
7. **Not found in the docs read:** Memory Bank / Sessions pricing and GA/Preview status,
   REST paths for memories. Prices remain to be checked by hand (stage 8).
8. The session `user_id` is whatever the caller sends (`alice@example.com` in tests);
   it is not verified against the caller's identity.

## Stage 6 — Web chat

1. **No "caller email" header on Cloud Run.** A private service gets the caller's ID
   token in `Authorization` (forwarded to the container; verified in practice), and the
   app must decode it itself. A ready-made identity header needs IAP, which was not
   used. `web/main.py` reads `email` from the token payload without re-verifying the
   signature, relying on Cloud Run's own check in front of the container.
2. **The end-user identity reaches the agent only as `user_id`.** The docs show no
   other field (labels, metadata) for it, and the platform does not verify it. In audit
   logs the caller of the agent is the web chat's service account; the human appears
   only in the session's `user_id` and in the web service's own request/application
   logs. To be revisited in the stage 7 tour.
3. **IAM on a single agent works, but not through gcloud.** The Agent Identity page
   shows `gcloud beta ai reasoning-engines add-iam-policy-binding`; gcloud 594 has no
   `reasoning-engines` group. The REST methods `:getIamPolicy` / `:setIamPolicy` on the
   resource work (v1 and v1beta1), so `30-deploy-web.sh` uses curl.
4. **No narrow predefined "invoke agent" role.** The smallest predefined role with
   `aiplatform.reasoningEngines.query` is `roles/aiplatform.user` (far broader). A
   custom role with `reasoningEngines.get` + `reasoningEngines.query` bound on the
   agent resource is enough for the SDK, including session creation and streaming.
5. **IAM propagation:** the first query ~1 minute after binding failed with 403, then
   worked without changes.
6. **gcloud installs components on demand:** probing `gcloud beta ...` installed the
   `beta` component, and `gcloud run services proxy` installs `cloud-run-proxy` on
   first use (local machine only, nothing in the project).

## Stage 7 — Audit and observability

Details and links: `docs/TOUR.md`. The findings that matter:

1. **Token usage was dominated by MCP tool definitions; fixed.** Every model call sent
   ~53,400 input tokens (dashboard: 4.5M input vs 7.7k output tokens in an hour of
   testing). Measured cause: the definitions of the six Google MCP tools, 155,000
   characters in total, more than half of it the tools' *output* schemas
   (`list_alert_policies` alone 58,000). Fix in `cloud_tools.py`: keep one tool per
   server (`list_log_entries`, `list_timeseries`) and do not send output schemas.
   Result: **11,600 input tokens** for the first model call of a request. Later calls
   in the same request still grow with the size of tool results (a page of log entries
   plus time series brought the second call to ~49,000), so `pageSize` matters too.
   Also `tools/list` is called on both MCP servers on every request.
2. **Data Access audit logs are off by default** and are required for "who called the
   agent" and "what the agent read". Enabled by `40-enable-audit-logs.sh`.
3. **Query audit entries carry no session id or user id**; with the web chat the
   audited caller is a service account. Person-level attribution rests on the
   application passing an honest `user_id`.
4. **MCP calls are audited twice** (MCP layer with the tool name, underlying API with
   the method), both under the agent identity. Arguments are not in the audit log.
5. **A failed tool call is not a failed request**, so the request-count based error
   alert does not see it. The alert was created but never fired (no 5xx occurred).
6. **Prompt/response text is not in traces or logs by default**, but always in session
   events.
7. **Docs vs reality:** the audit-logging table omits the `reasoningEngines` query
   methods (they are logged); the docs' `OTEL_...CAPTURE_MESSAGE_CONTENT` guidance
   differs between pages (`EVENT_ONLY` vs "don't set to true"); the agent logs
   `Skipping GoogleGenAiSdkInstrumentor` because the instrumentor supports
   `google-genai<3` while 3.9.0 is installed (ADK's own spans still work).
8. **Since stage 5 the tool error text is visible to the model** when the MCP server
   returns a tool-level error (`isError: true`, e.g. an unparseable filter); only
   transport-level failures (401) are opaque.
9. **Console gaps:** Security tab "Not available for this agent", Topology greyed out.
10. Prices were verified in stage 8 (see the summary at the top).

## Repository assistant — stage 0 (docs read on 2026-12-16)

Where a git-backed agent can keep several gigabytes of clones:

1. **Cloud Run's container file system is memory.** "It is an in-memory file system, so
   writing to it uses the instance's memory", nothing persists when the instance stops,
   and the size cannot be capped (container contract). The memory limit is 32 GiB per
   instance. So clones kept in the container cost RAM and are lost on scale-to-zero.
2. **No disk-backed ephemeral volume for services** was found in the docs: the volume
   types are in-memory, Cloud Storage and NFS.
3. **Cloud Storage volume (FUSE)**: no file locking, "not a fully POSIX-compliant file
   system", speed bound by network. Not a place to run `git` in; fine as a store of
   snapshots that an instance copies to its own file system.
4. **NFS volume (Filestore)**: supported, mounted without locking, needs a VPC, has a
   standing charge. Kept for the "many gigabytes" stage.
5. **ADK on Cloud Run**: `adk deploy cloud_run`, or a FastAPI app from
   `get_fast_api_app` with a Dockerfile (needed here: the image must contain `git`).
   `--session_service_uri agentengine://<id>` keeps sessions in Agent Platform; without
   it sessions are in memory and are lost with the instance.
6. **git drops `-c key=value` settings when it clones a submodule** (found while
   building, not in the Google docs): the settings that must also hold for submodules
   are passed through `GIT_CONFIG_GLOBAL` and `GIT_ALLOW_PROTOCOL` instead.

## Component library (docs and package read on 2026-12-17, google-adk 2.16.1)

What ADK offers for reusable, configurable components, and where `agent/adk_components`
had to add its own code:

1. **`BaseToolset` is the unit of reuse** (adk.dev/tools-custom): an object with
   constructor settings that goes into `tools=[...]`. The library's git component is one.
2. **Slack: `google.adk.integrations.slack.SlackRunner` exists** (extra `google-adk[slack]`,
   slack-bolt, Socket Mode only). Read in the source, not run: it answers every reply in
   every thread it can see whether or not the app is mentioned, sends the model's text
   parts as they come (Markdown unconverted), does not read thread history, and its doc
   example takes the tokens from environment variables. The bot written in the previous
   stage does those things, so the library keeps it. Worth re-checking in later releases.
3. **Secret Manager: `SecretManagerClient().get_secret(resource_name)`** is a thin
   client (needs `google-cloud-secret-manager`); there is no way to declare "this
   setting comes from that secret". The library's `Secret` is that declaration and
   calls this client.
4. **Git repositories: only API-based MCP recipes** (GitHub's remote MCP server; GitLab's
   needs Premium/Ultimate with Duo). Nothing clones a repository for local search.
5. **Agent Config (YAML) can reference a custom toolset** by import path with free-form
   `args`; ADK calls the class's `from_config`. Verified with
   `agent/examples/yaml_assistant` through `adk run`. **`adk web` refuses it**: with the
   web UI on, the loader blocks the `args` key for every tool except ADK's MCP toolset
   (`_BLOCKED_YAML_KEYS` in `config_agent_utils.py`, switched on in `cli/fast_api.py`),
   "because it can execute arbitrary code". So a custom toolset in YAML is a
   command-line option only. A plain `model: gemini-3.5-flash-lite` line failed
   there while `model_code` pointing at a model object configured for the `global`
   endpoint worked; the cause (most likely the region taken from
   `GOOGLE_CLOUD_LOCATION`) was not examined further.
6. **Catalogues exist only for deployed things** (Agent Registry, API Registry, Skill
   Registry: all Preview) or whole samples (Agent Garden, agents-cli templates). None is
   a library of in-code components, and the docs give no convention for packaging one.
7. **`Runner(plugins=...)` is deprecated** in favour of `App(plugins=[...])`; the library
   does not use plugins yet.
8. **A library that is a sibling folder reaches Agent Runtime through `--extra_packages`**
   (`adk deploy agent_engine --extra_packages=adk_components <agent folder>`): a folder
   with an `__init__.py` is copied to `/app/<name>` and `/app` is put on `PYTHONPATH`.
   Verified with `agent/examples/data_analyst` (`scripts/52-deploy-example-agent.sh`):
   the deployed agent answered a BigQuery question. Without the flag only the agent's
   own folder is uploaded.
9. **The Agent Runtime image has no `git`**: the CLI generates the Dockerfile from
   `python:<version>-slim` (read in `google/adk/cli/deployers/_dockerfile_template.py`)
   and gives no hook for system packages, so `GitRepositoryToolset` cannot run there.
   Not tried in the cloud; concluded from the template. Agents that use it go to Cloud
   Run with their own Dockerfile (`agent/Dockerfile`).
10. **`SequentialAgent`, `ParallelAgent` and `LoopAgent` are deprecated in favour of
    `Workflow`** (`from google.adk import Workflow`; marked `@deprecated` in the package).
    `agent/examples/pipeline` uses `Workflow(edges=[("START", a), (a, b)])`; `output_key`
    and `{key}` placeholders work between its LLM-agent nodes as before. The package
    notes one gap: a `Workflow` cannot yet be a sub-agent of an `LlmAgent`.

## Connections (docs read on 2026-12-18, google-adk 2.16.1)

Question: Langflow has named "connections" (secrets, non-secret settings and live OAuth
state in one object that a flow refers to by a handle). What is the counterpart on
Google Cloud, and what should the component library add? Documentation facts below
were collected by reading the docs once; the ADK classes were read in the installed
package and not run.

1. **ADK has auth classes but no shared named object.** `AuthScheme`, `AuthCredential`
   and `AuthConfig` describe how one tool authenticates; credentials live in a
   credential service (memory or session state). Nothing names a connection so that
   two components can share it.
2. **Agent Identity auth providers are the closest counterpart for OAuth.**
   `google.adk.integrations.agent_identity.GcpAuthProviderScheme(name, scopes,
   continue_uri)` refers to a cloud resource that holds the OAuth client and the
   users' tokens. The client under it is `v1alpha`. Launch stage and price were not
   found in the docs; not tried.
3. **Agent Registry** catalogues MCP servers and remote agents and binds them to auth
   providers. It does not cover systems that are not MCP servers (Slack Socket Mode, a
   git host).
4. **Integration Connectors do not fit**: a connection is a billed node (the price
   list read gives about 0.70 USD per hour for a third-party connector, about 511 USD
   a month for an idle Slack connection).
5. **Parameter Manager could hold the registry** (YAML or JSON up to 1 MiB, version
   alias `latest`, role `roles/parametermanager.parameterAccessor`), but the pages read
   state neither its launch stage nor its price, and they contradict each other on
   whether a role can be granted on a single parameter. Not used; open question.
6. **Decision.** The library adds typed connections (`SlackConnection`,
   `GitHostConnection`) and a registry that is a section of the flow's settings
   (`agent/config/*.yaml`, item 7). The files hold secret names only. OAuth on
   behalf of users is left to items 2 and 3 and is not built: no token store, no
   refresh logic, no consent screen of our own.
7. **Settings per environment: nothing in ADK, so `pydantic-settings` was added**
   (2.16.4, package inspected on 2026-12-18; the owner's decision, the one library in
   the Google variant that is not Google's). `YamlConfigSettingsSource` takes a list of
   files and merges them at every depth with `deep_merge=True`; sources are ordered in
   `settings_customise_sources`. Behaviour found by test: an environment variable
   whose first part matches no field is ignored even with `extra="forbid"`, while a
   misspelt nested key is an error; variable names are matched case-insensitively.

## Session storage (docs and package read on 2026-12-18, google-adk 2.16.1)

1. **What ADK ships.** `InMemorySessionService`, `SqliteSessionService` (needs only
   `aiosqlite`, a core dependency of ADK; the default of `adk web` and `adk run`, file
   `<agent>/.adk/session.db`), `VertexAiSessionService` (the managed Sessions service;
   needs `google-cloud-agentplatform`), `DatabaseSessionService` (needs the `db` extra:
   SQLAlchemy and an async driver, not installed) and an undocumented-for-Python
   `FirestoreSessionService`. `adk deploy agent_engine` wires the managed service by
   itself; `adk deploy cloud_run` defaults to memory.
2. **Chosen: managed Sessions in the cloud, SQLite locally.** Sessions are GA,
   available in us-central1, and the docs name Cloud Run as a caller. Cloud SQL would
   add a standing charge of 9-17 USD a month and two packages; Firestore is free at
   this size but its Python integration is undocumented.
3. **An empty Agent Runtime instance is a session store.** Created with one POST to
   `reasoningEngines` with a display name and no code (`scripts/session-store-id.sh`).
   Price read: storage 0.30 USD per GiB-month plus operations; the pricing page could
   not be opened in full, so "an idle instance costs nothing" is expected, not
   confirmed.
4. **Session ids are restricted**: up to 63 characters of lowercase letters, digits
   and hyphens, starting with a letter. ADK's own check is looser than the API's. A
   Slack timestamp has a dot, so the bot normalises its ids.
5. **A session belongs to one user id**; reading it with another fails. The bot
   therefore owns a thread's session as the channel (`slack-<channel>`), not as the
   person, and tells the agent who wrote each message.
6. **No protection against concurrent appends** in the managed service (SQLite raises
   `StaleSessionError`); the bot serialises the messages of one thread.
7. **Lifetime is set per session at creation** (`ttl`, default 365 days) and the
   Runner's own auto-create passes none, so the settings wrap the service to add it.
8. **IAM.** `roles/aiplatform.user` does not cover sessions; `sessionUser` does.
   Roles are project-wide; the documented way to narrow them is a condition on
   `aiplatform.googleapis.com/sessionUserId`. `ListSessions` ignores conditions.
9. **No emulator.** The managed service is tested against the real project, on
   request (`tests/sessions/test_sessions.py --cloud`). Verified there with the
   owner's credentials: custom ids, state deltas, a new process continuing the
   dialogue, deletion. `user:`/`app:` state is not shared across sessions by this
   service (read in source), unlike the local stores.

## Charts (docs, package and probes on 2026-12-20, google-adk 2.16.1)

1. **Chosen: Gemini's built-in code execution** (`BuiltInCodeExecutor`). The model
   writes matplotlib code and runs it in Google's sandbox; nothing is installed and no
   resource is created. Alternatives not taken: the Agent Platform Code Execution
   sandbox (`AgentEngineSandboxCodeExecutor`: a sandbox resource per session, for
   state between runs that a chart does not need) and matplotlib in our own process
   (not a Google library, and generated code would run next to the tokens).
2. **The default model can do it.** `gemini-3.5-flash-lite` on the `global` endpoint
   drew a chart and returned it as an inline PNG (probe, not read in the docs).
3. **ADK turns the picture into an artifact** and replaces it in the text with "Saved
   as artifact: <name>". A runner without an artifact service raises "Artifact service
   is not initialized" at that moment, so charts are opt-in (`charts=True`).
4. **Artifacts travel up through agents-as-tools.** `AgentTool` gives the called agent
   an artifact service that forwards to the caller; after two levels the file is in
   the outermost runner and its name is in `actions.artifact_delta` of an event there.
5. **Plan disagreed with the probe.** The plan assumed Gemini refuses code execution
   next to ordinary tools in one agent. A probe with one function tool and the default
   model worked. `chart_maker` stays a separate agent anyway (one job per instruction,
   reusable), and that probe saved the same chart twice (shown and written to a file),
   which the instruction now forbids and the bot de-duplicates.
6. **Slack.** `files.upload` is deprecated (sunset was scheduled for 2025-11-12); the
   replacement is `files.getUploadURLExternal` + upload + `files.completeUploadExternal`,
   scope `files:write`. A picture inside a message is an `image` block with
   `slack_file: {id}`; the docs say the poster must have access to the file and do not
   say whether a private, just-uploaded file works, so the bot retries on
   `invalid_blocks` and falls back to an attachment. In Slack on 2026-12-20 the image
   block with a private, just-uploaded file was accepted every time (five answers,
   up to three pictures each); the fallback was never needed.

## Traces from a process of our own (package read and probe on 2026-12-20, google-adk 2.16.1)

1. **ADK instruments itself; only the exporter is missing.** `--otel_to_cloud` exists
   for Agent Runtime and for `adk web`/`adk api_server`; a process that builds its own
   `Runner` calls `google.adk.telemetry.google_cloud.get_gcp_exporters` and
   `...setup.maybe_set_otel_providers` (wrapped in `export_traces_to_cloud`).
2. **Two more packages**, both optional dependencies of ADK itself
   (`google-adk[gcp]`): `opentelemetry-exporter-otlp-proto-http` (without it ADK logs a
   warning and exports nothing) and `opentelemetry-resourcedetector-gcp`.
3. **Role**: `roles/telemetry.tracesWriter`, a single permission. The spans go to
   `telemetry.googleapis.com/v1/traces` (OTLP), not to the older Cloud Trace API.
4. **An agent called as a tool has its own session id.** `AgentTool` runs the called
   agent in a session of its own, so only the spans of the outermost agent carry the
   stored session id in `gen_ai.conversation.id`; the inner ones are found through the
   trace, not through that attribute.
5. **An idle Langflow was not idle.** The low-code service (scale to zero) ran for
   days because an open editor tab polled it every minute; see `lowcode/README.md`.

## Agent workspace: OpenCode with Gemini on a VM (docs read and probes on 2026-12-21, opencode-ai 1.19.6)

1. **The documentation describes a version that is not published.** opencode.ai/docs
   describes "V2" (`permissions` as a list of rules, `update`, `steps`), while the
   `latest` tag of the npm package `opencode-ai` is 1.19.6 with the older format
   (`permission` as a map, `autoupdate`). The workspace pins 1.19.6 and was written
   against what that version does (`opencode run --help` and probes), not the docs.
2. **`opencode run` reads standard input.** Without `< /dev/null` or a piped request it
   waits for ever. The runner uses that: the request goes in on standard input, so no
   text from outside is ever a command-line argument.
3. **The JSON events carry the cost.** `--format json` prints one event per line;
   `step_finish` has `cost` in dollars and a `reason` (`stop` on the last step). The
   runner adds the costs up and enforces the limits of the blueprint with them.
4. **OpenCode's own step limit fails with Gemini.** With `agent.build.steps` set,
   OpenCode asks for a summary on the last step with a request that ends in a model
   turn; Vertex AI answers 400 "Requests ending with a model turn are not supported".
   So the limit is the runner's: time and cost per request.
5. **`gemini-3.5-flash-lite` once wrote a tool call as text** (`[tool_call: bash for
   'echo ...']`) instead of making it; `gemini-3.5-flash` did not in the same check. The
   blueprint names `gemini-3.5-flash` (five times the input price).
6. **Application Default Credentials work from the metadata server.** The provider
   `google-vertex` needs `GOOGLE_CLOUD_PROJECT` and, for these models,
   `GOOGLE_CLOUD_LOCATION=global`; on the VM the attached service account with the single
   permission `aiplatform.endpoints.predict` is enough.
7. **Checking a private service as another identity.** The owner's account may not mint
   an ID token for `slack-bot@` (`IAM_PERMISSION_DENIED` on impersonation), and granting
   that only for a test was not worth it. A one-off Cloud Run job with the bot's image,
   account and network did the check instead (`workspace/README.md`).
8. **The scripts take the project from the active gcloud configuration**, and on this
   machine that had become another project: the first run of
   `scripts/60-deploy-workspace.sh` created the workspace there. It was deleted again
   (the custom role `geminiCaller` stays in that project, soft-deletable). Name the
   project: `PROJECT_ID=sre-agent-517521 scripts/...`.
9. **IAM policy reads are rate-limited.** Running two deploy scripts back to back got
   429 from `getIamPolicy`; a minute later the same script passed.
10. **The agent answered an English question in Russian** until `home/AGENTS.md` said
    "Answer in the language of the request". Why Russian was not found out.
11. **An unknown session is reported as plain text.** `opencode run --session <id>`
    for an id it does not have prints `Error: Session not found` and exits with 1,
    without a JSON event. The runner starts a new session only on that text; any other
    error (a model that is briefly unavailable) keeps the session of the thread.
12. **OpenCode works with a configuration folder it cannot write.** On a developer's
    machine it keeps `package.json` and `node_modules` in `~/.config/opencode`; on the VM
    that folder, the home above it and `~/repos` belong to root, and `opencode run`
    still answers (the boot self-test goes that way).
13. **A run can end without an answer and without an error.** Asked to run seven
    commands as a "permissions test", `gemini-3.5-flash` wrote what it was about to do
    and the run ended with exit code 0 and no tool call. The runner reports that as an
    error together with the text; the same commands as one `bash -c` line were run.
