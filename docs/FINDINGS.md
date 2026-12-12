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
