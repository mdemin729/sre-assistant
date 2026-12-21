# SRE assistant on Gemini Enterprise Agent Platform — working rules

A demo project to evaluate the Google Cloud platform *around* an agent (deployment,
sessions, traces, audit, memory, MCP). The scenario is described in `README.md`.

Owner: Maksim, senior developer (Java/Scala/C#), only superficially familiar with Python.

## Language

- **Chat with the owner: Russian.**
- **Everything in the repository: English** — code, comments, docs, commit messages.
- Project code is Python (agent, patient, web). Infra scripts are bash calling gcloud.

## Principle

Google Cloud does as much of the work as possible. No third-party services. Libraries
only from Google (ADK, Agent Platform SDK) plus their transitive dependencies. No
LangChain, Langfuse, custom stores, etc.

One library is allowed by name: `pydantic-settings`, for the layered settings of
`agent/adk_components` (owner's decision, 2026-12-18).

One tool is allowed by name: OpenCode, the coding agent inside the agent workspace
(`workspace/`), with Gemini models through Vertex AI (owner's decision, 2026-12-21).
The Python on that VM uses the standard library and PyYAML only.

Exception: `oss/` is a second, deliberately different proof of concept (same scenario
on an open-source, cloud-agnostic stack: Langflow, Langfuse, Grafana, LiteLLM). The
"Google only" principle and rules 1, 4-8 do not apply inside `oss/`; rule 2 (no keys or
secrets in files or git) and the language rule do. See `oss/README.md` and
`docs/COMPARISON.md`.

Second exception: `lowcode/` is a third proof of concept (Langflow as a low-code editor,
Google Cloud around it). Langflow and LiteLLM are allowed there; rules 2, 3, 7 and the
language rule apply in full. See `lowcode/README.md`.

## Rules

1. **Do not rely on memory about Google products.** Check the current documentation
   (links below) before each stage. If the docs disagree with the plan, the docs win;
   record the discrepancy in `docs/FINDINGS.md`.
2. **Authentication only via gcloud and ADC.** Never create service account keys, never
   write tokens or secrets to files or git.
3. **Before the first mutating command** show `gcloud config list` and
   `gcloud projects describe <id>` and wait for confirmation. All commands run only in
   that project. (Confirmed on 2026-12-12: `sre-agent-517521`.)
4. **Least privilege.** Separate service accounts (or Agent Identity) for the agent and
   the web chat: read-only logs/metrics and agent invocation only. Record every granted
   role in `docs/IAM.md` with the reason.
5. **Infrastructure as scripts.** Everything done through gcloud lives in idempotent
   scripts under `scripts/` (`00-enable-apis.sh`, `10-deploy-patient.sh`, ...). No
   Terraform. Shared variables are in `scripts/env.sh`.
6. **Stop after each stage:** what was done, how to verify by hand, what to look at in
   the console (direct links). Continue after the owner says "дальше".
7. **Cost.** A cheap current Gemini model from the docs, minimal Cloud Run sizes,
   scale-to-zero. Warn before creating anything with a standing charge.
8. **Preview / unavailable in region / needs separate enablement** — do not work around
   it with third-party tools: record in `docs/FINDINGS.md` and ask.
9. **Simple, readable code**, with comments where ADK behaviour is non-obvious to
   someone with a Java background. Commit after each stage.
10. The agent is **read-only**: it never fixes or changes anything in the project.
11. Never run `scripts/99-teardown.sh` without an explicit command.

## Documentation

- https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/runtime/quickstart-adk
- https://adk.dev/deploy/agent-runtime/deploy/
- https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/observability/overview
- https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/observability/traces
- https://docs.cloud.google.com/logging/docs/use-logging-mcp
- https://docs.cloud.google.com/monitoring/docs/use-monitoring-mcp
- Locations: https://docs.cloud.google.com/gemini/platform/resources/agent-locations
- Sessions: https://docs.cloud.google.com/gemini/platform/scale/sessions
- Memory Bank: https://docs.cloud.google.com/gemini/platform/scale/memory-bank
- Agent Identity: https://docs.cloud.google.com/gemini/platform/scale/runtime/agent-identity
- ADK: https://adk.dev/get-started/python/ , https://adk.dev/runtime/web-interface/

## Stages

0 preparation · 1 local agent · 2 deploy to Agent Runtime · 3 patient and load ·
4 Logging/Monitoring MCP · 5 Sessions and Memory Bank · 6 web chat ·
7 audit and observability tour (`docs/TOUR.md`) · 8 wrap-up and teardown.

Current progress is tracked in `README.md` ("Status").
