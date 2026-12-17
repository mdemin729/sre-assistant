# adk_components — building blocks for ADK agents on Google Cloud

A small library of configurable components that developers compose into their own
agent flow, in code. The idea is the one behind Langflow's components — a block with
settings that you connect to other blocks — but the blocks are ordinary Google ADK
objects, the "canvas" is a Python file of a dozen lines, and everything runs on Google
Cloud with nothing in between.

```python
from adk_components import (
    GitRepositoryToolset, Secret, SlackBot, bigquery_analyst, coordinator, repository_expert,
)

repositories = GitRepositoryToolset(
    repositories=[
        {"name": "shop-app", "url": "https://gitlab.com/acme/shop-app.git", "description": "The online shop."},
        {"name": "adk-python", "url": "https://github.com/google/adk-python.git"},
    ],
    tokens={"gitlab.com": Secret("gitlab-read-token"), "github.com": Secret("github-read-token")},
)

assistant = coordinator(
    name="team_assistant",
    specialists=[
        repository_expert(repositories),
        bigquery_analyst("acme-data.sales", about="orders and revenue of the online shop"),
    ],
)

SlackBot(
    agent=assistant,
    app_token=Secret("slack-bot-app-token"),
    bot_token=Secret("slack-bot-bot-token"),
).run()
```

That is a complete Slack bot. The same flow in this repository:
[`slack_assistant/agent.py`](../slack_assistant/agent.py) and
[`slack_bot/__main__.py`](../slack_bot/__main__.py).

## What Google already ships, and what this adds

Checked against the ADK documentation and the installed package (google-adk 2.16.1) on
2026-12-17; details in [`docs/FINDINGS.md`](../../docs/FINDINGS.md).

| Need | Ready in ADK | Added here |
|---|---|---|
| A unit of reuse for tools | `BaseToolset` — an object with settings that goes into `tools=[...]` | — (the components are `BaseToolset`s) |
| BigQuery | `BigQueryToolset`, works with ADC | safe defaults and a ready analyst agent |
| Secrets | `SecretManagerClient` (a thin client) | `Secret`: a reference in the settings, resolved when needed |
| Slack | `SlackRunner` (Socket Mode through slack-bolt) | `SlackBot`: mentions only, thread history, Slack formatting, tokens by secret name |
| Git repositories | MCP recipes for the GitHub and GitLab APIs; nothing that clones | `GitRepositoryToolset`: clones, submodules, local search |
| One agent in front of several | `AgentTool`, sub-agents, `Workflow` | `coordinator`: writes the routing instruction from the specialists' descriptions |
| Defining an agent without code | Agent Config (YAML) | the toolset can be referenced from YAML, see below |
| A catalogue to pick components from | Agent Registry, API Registry (deployed endpoints, Preview) | — |

So ADK provides the extension points and several of the blocks; what it does not have is
a convention for component settings with secret references, and the two blocks specific
to this project (a git knowledge base, a Slack bot that behaves well in threads).

## The components

Three kinds, from small to large. Use whichever level fits: a toolset in your own
agent, a ready agent as a specialist, or a channel around any agent.

| Component | Kind | Main settings |
|---|---|---|
| `Secret(name, project=, version=, env=)` | setting | name of a secret in Secret Manager |
| `GitRepositoryToolset(repositories, tokens=, cache_dir=)` | toolset | repositories to clone; token secrets by host |
| `bigquery_readonly_toolset(max_gb_scanned=, max_rows=)` | toolset | cost and size limits |
| `repository_expert(repositories, name=, extra_instruction=)` | agent | the toolset; extra guidance |
| `bigquery_analyst(dataset, about=, max_gb_scanned=)` | agent | dataset; what the data is |
| `coordinator(specialists, name=, role=, style=)` | agent | the specialists to route between |
| `SlackBot(agent, app_token=, bot_token=, session_service=)` | channel | the agent; token secrets |
| `gemini(model=, location=)` | model | every agent component takes `model=` |

Every component validates its settings when it is created, so a mistake in a flow
shows up at start, not on the first question.

### Conventions

- **Secrets are references.** A setting that needs a token takes a `Secret`, never a
  string with the value; `SlackBot` refuses a plain string. The value is read from
  Secret Manager with Application Default Credentials at the moment it is needed and
  kept in memory for ten minutes. A flow file therefore contains no secrets, can be
  committed, and runs unchanged on a laptop and in Cloud Run. A deployment grants its
  service account `roles/secretmanager.secretAccessor` on the secrets the flow names.
- **Agents are made by functions.** An ADK agent can have only one parent, so
  `repository_expert(...)` returns a new agent on every call. Toolsets are plain
  objects and can be shared between agents.
- **Agent components take `name`, `description`, `extra_instruction`, `model`.** The
  description is what a coordinator routes by; `extra_instruction` adds team-specific
  guidance without rewriting the instruction.
- **Read-only.** Nothing here writes to a repository or to BigQuery.

### Git repositories

`tokens` maps a host to a secret: one token serves every repository and submodule on
that host. Read-only tokens are enough (GitHub: fine-grained token with "Contents:
read"; GitLab: `read_repository`). Hosts without an entry are cloned anonymously.

```python
GitRepositoryToolset.from_file("repos.json")          # the same settings from JSON
toolset.prefetch()                                    # clone now, not on the first question
```

Clones are shallow, include submodules, and are reused between questions and between
restarts as long as the directory lives. On Cloud Run the file system is memory, so
clones count against the memory limit and are made again after a restart.

### Without Python: Agent Config

ADK can load an agent from YAML, and the YAML can reference a component by its import
path. [`examples/yaml_assistant/root_agent.yaml`](../examples/yaml_assistant/root_agent.yaml):

```yaml
tools:
  - name: adk_components.GitRepositoryToolset
    args:
      repositories:
        - {name: adk-python, url: https://github.com/google/adk-python.git}
      tokens: {github.com: github-read-token}     # a secret name
```

Only toolsets fit into YAML this way; the agent factories and `SlackBot` are Python.

## Adding a component

1. Tools: subclass `BaseToolset`, take the settings in the constructor, return
   `FunctionTool`s from `get_tools` (see `git/toolset.py`). The docstring of each tool
   method is its description for the model.
2. A ready agent: a function that takes the toolset and the common arguments and
   returns an `Agent` (see `git/agent.py`).
3. Anything that needs a credential takes a `Secret`.
4. Export it from `__init__.py` and add a row to the table above.

## What is verified

| Check | Result |
|---|---|
| Git tools on public repositories, path traversal refused | pass (local) |
| Private GitLab repository with a private submodule, token from an environment variable | pass (`tests/gitlab/test.sh`) |
| The same with the token read from Secret Manager | pass (`tests/gitlab/test.sh --secret-manager`) |
| Coordinator routes a BigQuery and a repository question | pass (local) |
| YAML agent with `GitRepositoryToolset` | pass (local) |
| Slack bot assembled from the components, in Cloud Run, tokens read from Secret Manager at start | pass (a direct message that needed both specialists; the figure matched a direct BigQuery query) |

Not covered: GitHub private repositories, a private repository in Cloud Run, a mention in a
channel thread after this refactoring (it was verified before it), any session service other than the in-memory
one in `SlackBot`, packaging as an installable wheel (today the library is a folder
that is copied into the container image next to the flow).
