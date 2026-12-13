# Findings and deviations from the plan

Everything where the docs disagree with the plan, what turned out to be Preview, and
what is awkward goes here. The final summary is written in stage 8.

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
