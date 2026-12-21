# adk_components — building blocks for ADK agents on Google Cloud

A small library of configurable components that developers compose into their own
agent flow, in code: a git knowledge base, a BigQuery analyst, a coordinator, a Slack
bot, and `Secret`, a reference to a Secret Manager secret that components take
wherever they need a token.

**How to use it — architecture, every component and its settings, composition
examples, running locally and on Google Cloud — is in [`../README.md`](../README.md).**
This file keeps the design notes: why the library exists next to ADK, and how to extend it.

| File | Component |
|---|---|
| `secrets.py` | `Secret`, `SecretError` |
| `connections.py` | `SlackConnection`, `GitHostConnection`, `Connections` (the named registry) |
| `settings.py` | `Settings`: layered YAML settings with profiles (on `pydantic-settings`), including where sessions are kept (`session_service()`) |
| `models.py` | `gemini`, `default_model` |
| `git/store.py`, `git/toolset.py`, `git/agent.py` | the clone store, `GitRepositoryToolset`, `repository_expert` |
| `bigquery.py` | `bigquery_readonly_toolset`, `bigquery_analyst` |
| `telemetry.py` | `export_traces_to_cloud`: ADK's spans to Cloud Trace from a process of our own |
| `workspace.py` | `workspace_engineer`: the tool that hands a task to the coding agent in the workspace VM (`workspace/`) |
| `charts.py` | `chart_maker`: a chart from data, drawn by Gemini's code execution, returned as an artifact |
| `coordinator.py` | `coordinator`, `CHAT_STYLE` |
| `slack/client.py`, `slack/bot.py` | Slack Socket Mode and Web API client, `SlackBot` |

## What Google already ships, and what this adds

Checked against the ADK documentation and the installed package (google-adk 2.16.1) on
2026-12-17; details in [`docs/FINDINGS.md`](../../docs/FINDINGS.md).

| Need | Ready in ADK | Added here |
|---|---|---|
| A unit of reuse for tools | `BaseToolset` — an object with settings that goes into `tools=[...]` | — (the components are `BaseToolset`s) |
| BigQuery | `BigQueryToolset`, works with ADC | safe defaults and a ready analyst agent |
| Secrets | `SecretManagerClient` (a thin client) | `Secret`: a reference in the settings, resolved when needed |
| Slack | `SlackRunner` (Socket Mode through slack-bolt) | `SlackBot`: mentions only, thread history, Slack formatting, tokens by secret name |
| One object for the settings of an external system | Auth classes for tools (`AuthScheme`, `AuthCredential`), `GcpAuthProviderScheme` for Agent Identity auth providers, Agent Registry for MCP servers and remote agents | `SlackConnection`, `GitHostConnection` and a named registry, for systems that are not MCP servers |
| Settings per environment | Nothing: `.env` files and Agent Config YAML, no profiles | `Settings`: `default.yaml`, a file per profile, `FLOW_...` variables. Uses `pydantic-settings`, the one library here that is not Google's (the owner's decision, 2026-12-18) |
| Git repositories | MCP recipes for the GitHub and GitLab APIs; nothing that clones | `GitRepositoryToolset`: clones, submodules, local search |
| One agent in front of several | `AgentTool`, sub-agents, `Workflow` | `coordinator`: writes the routing instruction from the specialists' descriptions |
| Defining an agent without code | Agent Config (YAML) | the toolset can be referenced from YAML (with `adk run`; `adk web` refuses it) |
| A catalogue to pick components from | Agent Registry, API Registry (deployed endpoints, Preview) | — |

So ADK provides the extension points and several of the blocks; what it does not have is
a convention for component settings with secret references, and the two blocks specific
to this project (a git knowledge base, a Slack bot that behaves well in threads).

## Adding a component

1. Tools: subclass `BaseToolset`, take the settings in the constructor, return
   `FunctionTool`s from `get_tools` (see `git/toolset.py`). The docstring of each tool
   method is its description for the model.
2. A ready agent: a function that takes the toolset and the common arguments and
   returns an `Agent` (see `git/agent.py`).
3. Anything that needs a credential takes a `Secret`.
4. Export it from `__init__.py` and describe it in [`../README.md`](../README.md).

## Packaging

The library is a folder, not an installable package: a flow lives next to it (or sets
`PYTHONPATH`), a Cloud Run image copies it (`agent/Dockerfile`), and an Agent Runtime
deployment adds it with `--extra_packages` (`scripts/52-deploy-example-agent.sh`).
Building a wheel has not been tried.
