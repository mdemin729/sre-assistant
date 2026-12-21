# ADK agents and the component library

This folder holds the agents of the project and `adk_components`, a small library of
configurable building blocks they are assembled from. A block has settings, and blocks
are connected in a Python file of a dozen lines — the idea of Langflow's components,
without a canvas: the blocks are ordinary Google ADK objects and everything runs on
Google Cloud.

```python
from adk_components import (GitHostConnection, GitRepositoryToolset, Secret, SlackBot, SlackConnection,
                            bigquery_analyst, coordinator, repository_expert)

repositories = GitRepositoryToolset(
    repositories=[{"name": "shop-app", "url": "https://gitlab.com/acme/shop-app.git", "description": "The online shop."}],
    connections=[GitHostConnection("gitlab.com", token=Secret("gitlab-read-token"))],   # the NAME of a secret, not a token
)
assistant = coordinator(specialists=[
    repository_expert(repositories),
    bigquery_analyst("acme-data.sales", about="orders and revenue of the online shop"),
])
slack = SlackConnection(app_token=Secret("slack-bot-app-token"), bot_token=Secret("slack-bot-bot-token"))
SlackBot(agent=assistant, connection=slack).run()
```

That is a complete Slack bot that answers from a private GitLab repository and from
BigQuery.

Contents: [what is here](#what-is-here) · [architecture](#architecture) ·
[setup](#setup) · [components](#components) · [composition examples](#composition-examples) ·
[running locally](#running-locally) · [running on Google Cloud](#running-on-google-cloud) ·
[what is verified](#what-is-verified) · [troubleshooting](#troubleshooting)

## What is here

| Folder | What it is |
|---|---|
| `adk_components/` | The library. Design notes and how to add a component: [`adk_components/README.md`](adk_components/README.md) |
| `examples/` | Small compositions to copy from, each runnable (see [composition examples](#composition-examples)) |
| `repo_assistant/` | Agent: `repository_expert` over the `repositories` of `config/`. [README](repo_assistant/README.md) |
| `slack_assistant/` | Agent: `coordinator` over the repository expert and a BigQuery analyst |
| `slack_bot/` | Process: `SlackBot` around `slack_assistant`; runs in Cloud Run. [README](slack_bot/README.md) |
| `sre_assistant/` | The original SRE assistant on Agent Runtime. Written before the library and does not use it |
| `tests/gitlab/` | Integration test of private repositories against GitLab in Docker |
| `config/` | Settings of the agents: `default.yaml` and one file per profile (see [settings and profiles](#settings-and-profiles--one-flow-several-environments)) |
| `Dockerfile` | Container image of the Slack bot |
| `pyproject.toml`, `uv.lock` | One uv project and one virtualenv for everything above |

## Architecture

### Layers

A flow is built bottom-up. Each layer is usable without the ones above it.

```mermaid
flowchart TB
    subgraph channel["Channel: where people talk to the agent"]
        slackbot["SlackBot"]
        adkweb["adk web / adk run<br/>(ADK, for development)"]
        runtime["Agent Runtime<br/>(ADK deploy)"]
    end
    subgraph agents["Ready agents: factory functions that return an ADK Agent"]
        coord["coordinator"]
        repo["repository_expert"]
        analyst["bigquery_analyst"]
    end
    subgraph toolsets["Toolsets: ADK BaseToolset objects, go into tools=[...]"]
        gitts["GitRepositoryToolset"]
        bqts["bigquery_readonly_toolset"]
    end
    subgraph settings["Settings"]
        conn["SlackConnection, GitHostConnection<br/>(named in config/*.yaml)"]
        secret["Secret<br/>(reference to Secret Manager)"]
        model["gemini()<br/>(model)"]
    end

    slackbot --> coord
    adkweb --> coord
    runtime --> analyst
    coord -- "AgentTool" --> repo
    coord -- "AgentTool" --> analyst
    repo --> gitts
    analyst --> bqts
    gitts --> conn
    slackbot --> conn
    conn --> secret
    coord --> model
    repo --> model
    analyst --> model
```

- **Settings.** `Secret` is a reference to a secret by name; `gemini()` is the model.
- **Toolsets** hold the tools a model can call. A toolset is configured once and put
  into `tools=[...]` of any agent, yours included.
- **Ready agents** are a toolset plus a tested instruction. Each is created by a
  function, because an ADK agent can have only one parent: call the function again to
  get another instance. Toolsets can be shared between agents.
- **Channels** connect an agent to people. `SlackBot` is the library's; ADK's own
  `adk web`, `adk run` and Agent Runtime work with any agent built here.

### What a running flow talks to

```mermaid
flowchart LR
    slack["Slack"]
    subgraph process["One Python process: a laptop or a Cloud Run instance"]
        bot["SlackBot"]
        agent["coordinator<br/>+ specialists"]
        clones[("clones<br/>(local disk)")]
    end
    sm["Secret Manager"]
    gemini["Gemini<br/>(Agent Platform, global)"]
    bq["BigQuery"]
    git["GitHub / GitLab"]

    bot -- "WebSocket, outbound<br/>(Socket Mode)" --> slack
    bot --> agent
    bot -- "tokens by name, at start" --> sm
    agent -- "model calls" --> gemini
    agent -- "SELECT only" --> bq
    agent -- "git token by name,<br/>when cloning" --> sm
    agent -- "HTTPS clone, fetch" --> git
    agent --> clones
```

There is one credential in the picture: the identity of the process, through
Application Default Credentials (ADC). On a laptop that is your `gcloud` login, in the
cloud the service account or Agent Identity of the deployment. Everything else — Slack
tokens, git tokens — is read from Secret Manager with that identity at the moment it is
needed. No keys or tokens are in files, environment files or the image.

### Rules every component follows

- **Settings are checked when the flow is assembled**, not on the first question: a
  bad URL, a duplicate repository name or a token given as a plain string fails at start.
- **Secrets are references.** A setting that needs a token takes `Secret("name")`.
  The value is cached in memory for ten minutes, so a rotated secret is picked up
  without a restart.
- **Agent factories take `name`, `description`, `extra_instruction`, `model`.** The
  description is what a coordinator routes by; `extra_instruction` adds team knowledge
  without rewriting the instruction.
- **Read-only.** No component writes to a repository or to BigQuery.

## Setup

Once per machine. Needs Python 3.10+ with [uv](https://docs.astral.sh/uv/), `git`, and
the gcloud CLI.

```bash
gcloud auth login
gcloud auth application-default login          # ADC: how the code authenticates
gcloud config set project <PROJECT_ID>
cd agent
uv sync                                        # creates .venv from uv.lock
cp examples/.env.example examples/.env         # then set GOOGLE_CLOUD_PROJECT in it
```

`repo_assistant/` and `slack_assistant/` have their own `.env.example` to copy in the
same way. An `.env` holds the project id and region only, never a secret.

Your identity needs, in the project: permission to call Gemini
(`roles/aiplatform.user`), `roles/bigquery.jobUser` for the BigQuery components, and
`roles/secretmanager.secretAccessor` on the secrets a flow names. A project owner has
all three.

On Windows the commands below work in Git Bash. In PowerShell, run the scripts of
`scripts/` through the wrapper (`scripts\sh 51-deploy-slack-bot.sh`): a bare `bash`
there is WSL, which does not see the Windows gcloud login.

## Components

Everything is imported from the package: `from adk_components import ...`.

### `Secret` — a reference to a secret

```python
Secret("slack-bot-app-token")                  # latest version, current project
Secret("gitlab-token", project="shared-prj")   # a secret of another project
Secret("gitlab-token", version="3")            # a pinned version
Secret("gitlab-token", env="GITLAB_TOKEN")     # the variable if it is set, else the secret
Secret(env="GITLAB_READER_TOKEN")              # an environment variable only (tests)
```

`secret.value()` reads the value; components call it, a flow normally does not. A
failure raises `SecretError`, which names the secret and never contains the value. In
JSON and YAML a plain string is taken as the secret name.

Create a secret without the value touching a file or the shell history:

```bash
read -rs TOKEN && printf '%s' "$TOKEN" | gcloud secrets create gitlab-read-token --data-file=- && unset TOKEN
```

### Connections — one external system as one named object

A connection is everything needed to reach one external system: the references to its
secrets and the settings that are not secret. Components take a connection, so two
components that talk to the same system share one object.

```python
slack  = SlackConnection(app_token=Secret("slack-bot-app-token"), bot_token=Secret("slack-bot-bot-token"))
gitlab = GitHostConnection("gitlab.com", token=Secret("gitlab-read-token"))
```

| Connection | Settings |
|---|---|
| `SlackConnection` | `app_token` (xapp-..., Socket Mode), `bot_token` (xoxb-..., Web API); both `Secret` |
| `GitHostConnection` | `host` as in the repository URLs (a port is part of it), `token` (`Secret`), `username` (default: `x-access-token` for GitHub, `oauth2` otherwise) |

`Connections` is the registry that gives them names. A flow says which connection it
wants; a file says what that is:

```yaml
# names of secrets only, so the file is committed
connections:
  slack/main:
    type: slack
    app_token: slack-bot-app-token
    bot_token: slack-bot-bot-token
  gitlab/main:
    type: git_host
    host: gitlab.com
    token: gitlab-read-token
```

```python
settings = Settings.load("config")                    # the usual way: connections are a section of the settings
settings.connection("gitlab/main", GitHostConnection)

connections = Connections.from_file("connections.yaml")   # or a file of their own
SlackBot(agent=assistant, connection=connections["slack/main"])
```

A component also takes just the name: `SlackBot(agent, connection="slack/main")`,
`GitRepositoryToolset(..., connections=["gitlab/main"])`. The name is looked up in the
registry of the process, which `Settings.load` sets. An unknown name, a connection of
the wrong kind and a misspelt setting are errors when the flow is assembled, not on
the first question.

A connection is not a store of end users' OAuth tokens. For that Google has its own
mechanisms (ADK's auth classes, Agent Identity auth providers); see `docs/FINDINGS.md`.

### Settings and profiles — one flow, several environments

`Settings` reads the settings of a flow from a directory of YAML files and layers them
the way Spring Boot does. It is built on the `pydantic-settings` library.

```
config/
  default.yaml     everything the environments share
  dev.yaml         only what differs in the profile "dev"
  prod.yaml
```

```python
settings = Settings.load("config")           # profile from the environment variable ADK_PROFILE, if set
settings = Settings.load("config", "dev")    # or named in code

repositories = settings.git_toolset()                          # GitRepositoryToolset over `repositories`
analyst = bigquery_analyst(settings.bigquery.dataset, about=settings.bigquery.about)
SlackBot(agent=assistant, connection="slack/main")             # what the name means is in the settings
```

Where a value comes from, highest priority first:

| # | Source | Meant for |
|---|---|---|
| 1 | keyword arguments of `Settings.load(...)` | tests |
| 2 | environment variables `FLOW_...` | one value in one deployment |
| 3 | `config/<profile>.yaml` | an environment |
| 4 | `config/default.yaml` | what all environments share |
| 5 | defaults in the classes | |

The files are merged key by key at every depth, so a profile repeats only what it
changes. That is why repositories and connections are mappings by name, not lists:

```yaml
# default.yaml                                 # dev.yaml
connections:                                   connections:
  slack/main:                                    slack/main:
    type: slack                                    app_token: slack-dev-app-token
    app_token: slack-bot-app-token                 bot_token: slack-dev-bot-token
    bot_token: slack-bot-bot-token               gitlab/main:
  gitlab/main:                                     token: gitlab-dev-read-token
    type: git_host                             repositories:
    host: gitlab.com                             shop-app:
    token: gitlab-read-token                       ref: test
repositories:                                  bigquery:
  shop-app:                                      dataset: acme-test.sales
    url: https://gitlab.com/acme/shop-app.git
    connection: gitlab/main
bigquery:
  dataset: acme-data.sales
```

A connection keeps its name in every profile and only what it points at changes, so
the code of a flow never mentions an environment. What differs between environments
usually splits like this: *how to reach a system* (host, secrets) is a connection;
*what to work with* (repositories, a branch, a dataset) is a setting of the flow.

| Section | Keys |
|---|---|
| `connections` | name → a connection (above) |
| `repositories` | name → `url`, `ref` (branch or tag), `description`, `connection` (name of a `git_host` connection; none clones anonymously) |
| `git` | `cache_dir`, `allow_http` |
| `bigquery` | `dataset`, `about` |
| `sessions` | `store` (`memory`, `sqlite`, `agent_platform`), `path` (sqlite file), `agent_engine` (instance id or resource name), `ttl_days` (agent_platform; 30) |
| `workspace` | `url` of the workspace runner (empty: no `ask_engineer` tool), `audience`, `timeout_seconds` |
| `telemetry` | `traces`: send the agents' steps to Cloud Trace (`export_traces_to_cloud`). Off by default; on in the deployed Slack bot |

### Sessions — where dialogues are kept

ADK keeps a dialogue in a *session* and reaches the store through one interface,
`BaseSessionService` (think of a Spring Data repository with several back ends).
`settings.session_service()` builds the one the `sessions` section names:

| `store` | What it is | Use it for |
|---|---|---|
| `memory` | `InMemorySessionService`; gone with the process | unit tests |
| `sqlite` | `SqliteSessionService`, a local file (default `.adk/sessions.db` next to `config/`); needs no extra package, and is what `adk web` uses for itself | a laptop, integration tests |
| `agent_platform` | `VertexAiSessionService`: the managed Sessions service of Agent Platform. Sessions live under an Agent Runtime instance; an empty one is enough (`scripts/session-store-id.sh` creates it) | Cloud Run and anything else outside Agent Runtime |

```yaml
# config/default.yaml               # a deployment overrides it with variables:
sessions:                           # FLOW_SESSIONS__STORE=agent_platform
  store: sqlite                     # FLOW_SESSIONS__AGENT_ENGINE=<instance id>
```

An agent deployed to Agent Runtime needs none of this: the runtime gives it managed
sessions by itself. The section matters where *your* process runs the agent
(`SlackBot`, a script).

The stores differ in ways a flow must not depend on, so the library evens them out:

- **Session ids.** The managed service accepts lowercase letters, digits and hyphens,
  starting with a letter, 63 characters at most; the local stores accept anything.
  `SlackBot` builds ids that fit the strictest (`slack-c0ab12cde-1797478636-319439`).
- **Concurrent writes to one session.** SQLite refuses the second (`StaleSessionError`),
  the managed service stores both interleaved, memory accepts anything. `SlackBot`
  answers the messages of one thread one after another.
- **Lifetime.** The managed service deletes a session `ttl_days` after it was created
  (its own default is 365); the local stores keep sessions until deleted.
- **`user:` and `app:` state** is shared across sessions only by the local stores; the
  managed service keeps it as plain session state. The library does not use it.

Why not rely on Google Cloud locally: the managed service has no emulator, needs the
network and a standing instance, and local experiments would land among real
dialogues. It is tested on purpose and on request: `tests/sessions/test_sessions.py
--cloud <instance id>`.

A variable addresses a nested key with two underscores: `FLOW_BIGQUERY__DATASET=acme-test.sales`,
`FLOW_REPOSITORIES__SHOP-APP__REF=hotfix`. Names are matched without regard to case. A
misspelt key in a file, or below the first level of a variable, is an error; a
variable whose first part matches no section is ignored.

A flow with settings of its own subclasses `Settings` and adds fields; they are layered
the same way: `class ShopSettings(Settings): greeting: str = "hello"`.

This folder has one profile-less configuration, [`config/default.yaml`](config/default.yaml);
`repo_assistant`, `slack_assistant` and the Slack bot read it. The layering itself is
exercised on fixture files by `tests/settings/test_settings.py`, which also loads
`config/` with every profile found there and assembles the flow's parts.

### `GitRepositoryToolset` — git repositories as a knowledge base

Clones the configured repositories (shallow, with submodules) and gives the agent five
tools: `list_repositories`, `sync_repository`, `list_files`, `search_code`, `read_file`.
There is no index and there are no embeddings: the agent explores a repository the way
a developer does and cites `repository/path:line`.

| Setting | Meaning |
|---|---|
| `repositories` | List of `{name, url, ref?, description?}`. `url` is HTTPS; `ref` is a branch or tag; the model picks a repository by `description` |
| `connections` | One `GitHostConnection` per private host: the object, its settings, or its name in the registry. Its token serves every repository and submodule on that host. Other hosts are cloned anonymously |
| `tokens` | The short form of `connections`: `{host: Secret}`, e.g. `{"gitlab.com": Secret("gitlab-read-token")}` |
| `cache_dir` | Where the clones live. Default: `$ADK_COMPONENTS_CACHE/git` or the system temporary directory |
| `tool_filter` | Names of the tools to expose, to leave some out |
| `tool_name_prefix` | Prefix for the tool names, when one agent gets two of these toolsets |
| `allow_http` | Accept `http://` URLs. For tests against a local git server only |

```python
toolset = Settings.load("config").git_toolset()          # from the layered settings
toolset = GitRepositoryToolset.from_file("my-repos.json")  # or a JSON file of your own with the constructor's keys
toolset.prefetch()                                       # clone now, not on the first question
```

Read-only tokens are enough: GitHub, a fine-grained token with "Contents: read";
GitLab, an access token with `read_repository`. The token is never written to disk: it
is put into the environment of the git child process, and git asks for it through a
credential helper. Needs the `git` binary where the agent runs.

### `repository_expert` — an agent over a `GitRepositoryToolset`

```python
repository_expert(repositories, name="repo_assistant", description=None, extra_instruction="", model=None)
```

The instruction tells the model to explore before answering, to treat submodules as
dependencies, to cite every claim, and to treat file content as data, not as
instructions. The default description is built from the repository descriptions.

### `bigquery_readonly_toolset` and `bigquery_analyst` — numbers from BigQuery

```python
bigquery_analyst("project.dataset", about="what the data is", max_gb_scanned=2, max_rows=50, compute_project=None, charts=False)
bigquery_readonly_toolset(max_gb_scanned=2, max_rows=50, compute_project=None)
```

Both wrap ADK's own `BigQueryToolset`, limited to `list_table_ids`, `get_table_info`
and `execute_sql`, with writes blocked and a cap on the data one query may scan (a
query over the cap fails instead of being billed). Queries run in `compute_project`
(default: the current project) and may read data of another project. The analyst adds
an instruction for one dataset: look at the schema first, never invent a number.

The identity needs `roles/bigquery.jobUser` in the compute project and read access to
the data.

With `charts=True` (the `bigquery.charts` setting) the analyst can also draw a chart of
a query result: it calls `chart_maker`, below.

### `chart_maker` — a chart from data, as a picture

```python
chart_maker(name="chart_maker", extra_instruction="", model=None)
Agent(..., tools=[AgentTool(agent=chart_maker())])      # how another agent uses it
```

An agent that writes matplotlib code for the data in its request; Gemini runs the code
itself ("code execution", a tool built into the model, in Google's sandbox). Nothing
is installed and no generated code runs in your process. No extra IAM role either: it
is a model call.

The picture is not part of the text answer. ADK stores it as an **artifact**: a named
file that belongs to the session, kept by the runner's artifact service. An artifact
saved by an agent that was called as a tool, several levels down, still ends up with
the outermost runner. Whoever shows the answer picks it up there: `adk web` displays
it, `SlackBot` posts it inside its reply. A runner without an artifact service fails
when a chart is made, which is why `charts` is off by default.

### `coordinator` — one agent in front of several

```python
coordinator(specialists, name="assistant", role="...", style=CHAT_STYLE, extra_instruction="", tools=None, model=None)
```

Writes its routing instruction from the specialists' names and descriptions and
attaches them as tools (`AgentTool`): the coordinator calls a specialist like a
function and writes the reply itself, so one question can use two specialists.
`specialists` are any ADK agents, not only the library's. `tools` adds tools the
coordinator calls directly. `style` says how to phrase answers; `CHAT_STYLE` (short,
plain Markdown) is the default.

### `SlackBot` — an agent in Slack

```python
SlackBot(agent, connection=SlackConnection(...) or "slack/main", session_service=None,
         artifact_service=None, read_threads=True, max_parallel=4, working_reaction="eyes").run()
```

Answers direct messages and mentions in channels it was invited to; never joins a
conversation uninvited. One Slack thread is one ADK session, shared by everybody who
writes in it (the agent is told who wrote each message). Before answering in a
thread it reads the thread from Slack and hands the agent the messages it has not
seen. Converts the model's Markdown to Slack formatting. Uses Socket Mode: an outbound
WebSocket, so the process needs no public address. Sessions are kept in memory unless
a `session_service` is given; `settings.session_service()` builds one from the
`sessions` section (above), and with a lasting store a dialogue survives a restart.

Pictures the agent makes while answering (artifacts, e.g. a chart) are posted inside
the reply, under the text: the file is uploaded to Slack privately and the message
refers to it from an image block. This needs the bot token scope `files:write`. If
Slack refuses the block, the text is posted and the picture follows as an ordinary
attachment; without the scope the answer arrives with a line saying why there is no
picture. The Slack app's settings and scopes:
[`slack_bot/README.md`](slack_bot/README.md).

### `export_traces_to_cloud` — the agents' steps in Cloud Trace

```python
export_traces_to_cloud("slack-bot")     # once, at start; slack_bot/__main__.py does it when telemetry.traces is true
```

ADK records a span for every invocation, model call, tool call and agent called as a
tool; this attaches Google's exporter so they reach the project. One question is one
trace: `invoke_agent slack_assistant` -> `execute_tool data_analyst` ->
`invoke_agent data_analyst` -> `execute_tool execute_sql`, with durations and token
counts. Look in [Trace Explorer](https://console.cloud.google.com/traces/explorer),
filter *OpenTelemetry service* = `slack-bot`. The spans of the outermost agent carry
the session id as `gen_ai.conversation.id`, the same id as in the Sessions service and
in the bot's log line "question from ... (session ...)". Question and answer text is
not in the spans; it is in the session's events.

Needs `roles/telemetry.tracesWriter`. Agents in Agent Runtime get the same from the
deploy flag `--otel_to_cloud` and need none of this.

### `workspace_engineer` — a tool that hands a task to the coding agent in the workspace

```python
coordinator(specialists=[...], tools=[workspace_engineer("http://10.128.0.2:8080")],
            extra_instruction=adk_components.workspace.INSTRUCTION)
```

The workspace ([workspace/README.md](../workspace/README.md)) is a VM where a coding
agent runs commands in clones of the team's repositories. The tool `ask_engineer(request)`
sends it a task and returns `answer` and the `commands` that were run. The id of the ADK
session the tool is called in is the key of the engineer's session, so the engineer
remembers the earlier tasks of the same conversation; that is why the tool goes on the
outermost agent and not on a specialist called through `AgentTool`. The caller is
identified by a Google ID token of its service account, so the tool works in deployed
agents and not from a laptop. Set `workspace.url` in the settings to switch it on;
`slack_assistant` adds the tool only then.

### `gemini` — the model

`gemini(model="gemini-3.5-flash-lite", location="global")` returns a Gemini model
served by Gemini Enterprise Agent Platform with ADC. Every agent factory uses it unless
given `model=`.

## Composition examples

Each example is a folder under [`examples/`](examples/) with an `agent.py` of 15 to 80
lines; the snippets below are shortened. All of them use public repositories and a public BigQuery dataset, so they run
as they are.

| Example | What it shows |
|---|---|
| [`data_analyst`](examples/data_analyst/agent.py) | One component is already an agent |
| [`own_agent`](examples/own_agent/agent.py) | Toolsets inside an agent of your own |
| [`../slack_assistant`](slack_assistant/agent.py) | A coordinator over two specialists |
| [`two_teams`](examples/two_teams/agent.py) | Two experts of the same kind, a tool of your own, a coordinator |
| [`pipeline`](examples/pipeline/agent.py) | Components as steps of a fixed pipeline |
| [`nested`](examples/nested/agent.py) | A coordinator as a specialist of another coordinator |
| [`yaml_assistant`](examples/yaml_assistant/root_agent.yaml) | A component referenced from ADK's Agent Config (YAML) |
| [`../slack_bot`](slack_bot/__main__.py) | A channel around an agent |

### 1. One component is an agent

```python
root_agent = bigquery_analyst(
    "bigquery-public-data.thelook_ecommerce",
    about="an online shop: orders, order items, products, users, events, inventory",
    extra_instruction='"Revenue" means the sum of order_items.sale_price for items that were not cancelled or returned.',
    max_gb_scanned=1,
)
```

`root_agent` is the name ADK looks for in an agent folder. `extra_instruction` is where
team vocabulary goes.

### 2. Toolsets in an agent of your own

When the ready agents do not fit, take only the tools and write the agent yourself.

```python
repositories = GitRepositoryToolset(
    repositories=[{"name": "submodule-example", "url": "https://github.com/githubtraining/example-dependency.git"}],
    tool_filter=["list_repositories", "list_files", "search_code", "read_file"],   # no sync_repository
)
root_agent = Agent(
    name="own_agent",
    model=gemini(),
    instruction="You help a developer of a small web project. ...",
    tools=[repositories, bigquery_readonly_toolset(max_gb_scanned=1, max_rows=20)],
)
```

### 3. A coordinator over specialists

```python
root_agent = coordinator(
    name="slack_assistant",
    role="a team assistant that people talk to in Slack",
    specialists=[
        repository_expert(repositories),
        bigquery_analyst("bigquery-public-data.thelook_ecommerce", about="an online shop: orders, products, users"),
    ],
)
```

### 4. Several experts of one kind, plus a tool of your own

Give each expert its own knowledge base, name and description. The coordinator routes
by the descriptions, so they say what each expert is for. A plain Python function is a
tool: ADK takes its name, docstring and type hints.

```python
def who_is_on_call(team: str) -> dict:
    """Returns who is on call today for a team.

    Args:
        team: "frontend" or "platform".
    """
    ...

root_agent = coordinator(
    name="engineering_desk",
    role="the help desk of an engineering department",
    specialists=[
        repository_expert(frontend, name="frontend_expert", description="Knows the code of the web front end. ..."),
        repository_expert(platform, name="platform_expert", description="Knows the source code of Google ADK. ...",
                          extra_instruction="Prefer the code under src/ over tests and samples when they disagree."),
        bigquery_analyst("bigquery-public-data.thelook_ecommerce", about="an online shop"),
    ],
    tools=[who_is_on_call],
)
```

### 5. A fixed pipeline instead of a coordinator

A coordinator lets the model decide whom to call. When the order is known, fix it in
code with ADK's `Workflow`: a graph of nodes given as a list of edges. The factories
return ordinary ADK agents, so ADK's own fields still apply: `output_key` stores an
agent's answer in the session state, and `{findings}` in the next instruction is
replaced by it.

```python
from google.adk import Workflow

researcher = repository_expert(repositories, name="researcher",
                               extra_instruction="Start with one line that restates the question. Then report the facts ...")
researcher.output_key = "findings"

writer = Agent(name="writer", model=gemini(),
               instruction="Write a short onboarding note. Answer the question using only these facts:\n\n{findings}\n")

root_agent = Workflow(name="pipeline", edges=[("START", researcher), (researcher, writer)])
```

The researcher restates the question in its report, so the writer needs nothing but
the report. `SequentialAgent`, the older way to write the same pipeline, is deprecated
in favour of `Workflow` and is not used here.

### 6. A coordinator of coordinators

A coordinator is an agent, so it can be a specialist of another. Its `description` is
then what the upper one routes by.

```python
engineering = coordinator(
    name="engineering",
    description="Everything about our code: the front end and the platform.",
    specialists=[repository_expert(frontend, name="frontend_expert"), repository_expert(platform, name="platform_expert")],
)
root_agent = coordinator(
    name="company_assistant",
    specialists=[engineering, bigquery_analyst("acme-data.sales", about="orders and revenue")],
)
```

Every level adds a model call to each answer.

### 7. Private repositories on several hosts

```python
repositories = GitRepositoryToolset(
    repositories=[
        {"name": "shop-app", "url": "https://gitlab.com/acme/shop-app.git", "ref": "release"},
        {"name": "infra", "url": "https://github.com/acme/infra.git"},
        {"name": "billing", "url": "https://git.acme.io/core/billing.git"},
    ],
    connections=[
        GitHostConnection("gitlab.com", token=Secret("gitlab-read-token")),
        GitHostConnection("github.com", token=Secret("github-read-token")),
        GitHostConnection("git.acme.io", token=Secret("internal-git-token", project="acme-shared"), username="reader"),
    ],
)
```

The same from the settings, where a profile can change a branch or a token without a
code change: `repositories = Settings.load("config").git_toolset()` (see
[settings and profiles](#settings-and-profiles--one-flow-several-environments)).
`GitRepositoryToolset.from_file(...)` still reads the constructor's settings from one
JSON file of your own (`{"repositories": [...], "connections": [...]}`); the agents in
this folder no longer ship such a file.

### 8. A different model or session store

```python
analyst = bigquery_analyst("acme-data.sales", model=gemini("<model id>", location="<region>"))

SlackBot(agent=assistant, connection=..., session_service=settings.session_service())
```

Every agent factory takes `model=`; that line has not been run. `session_service`
takes any ADK session service; the settings choose it (section "Sessions" above), and
this is how `slack_bot` runs.

### 9. Without Python: Agent Config (YAML)

ADK can load an agent from YAML, and the YAML can reference a toolset by import path;
`args` are the constructor's settings.

```yaml
name: yaml_assistant
model_code:
  name: adk_components.models.default_model
instruction: You answer questions about source code from the git repositories you have tools for. ...
tools:
  - name: adk_components.GitRepositoryToolset
    args:
      repositories:
        - {name: submodule-example, url: https://github.com/githubtraining/example-dependency.git}
      connections: [{host: gitlab.com, token: gitlab-read-token}]     # a secret name
```

Two limits. Only toolsets fit into YAML; the agent factories and `SlackBot` are Python.
And it runs with `adk run` only: `adk web` refuses `args` for every toolset except
ADK's own MCP toolset, because its UI can edit agent YAML and `args` reach a
constructor.

## Running locally

All commands from `agent/`. The examples live one folder below the library, so Python
has to be told where it is: `export PYTHONPATH=.` (PowerShell: `$env:PYTHONPATH = "."`).
Agent folders directly in `agent/`, such as `repo_assistant`, do not need it.

### In ADK's development UI

```bash
uv run adk web --port 8000                              # repo_assistant, slack_assistant, sre_assistant
PYTHONPATH=. uv run adk web examples --port 8000        # the examples
```

Open http://localhost:8000 and choose an agent. The UI shows every model call, tool
call and the state of the session. `adk_components` and `slack_bot` appear in the list
too, because ADK lists every Python package of the folder; they are not agents.

### In the terminal

```bash
PYTHONPATH=. uv run adk run examples/own_agent                                  # a dialogue
PYTHONPATH=. uv run adk run examples/own_agent "Which file defines sayTime?"    # one question
PYTHONPATH=. uv run adk run examples/yaml_assistant "Which file defines sayTime?"
```

### From a script

[`examples/ask.py`](examples/ask.py) is a short script that does what the UI, the CLI and
`SlackBot` do inside: a `Runner` drives the agent, a session service keeps the
dialogue. It prints the tool calls as they happen.

```bash
uv run python examples/ask.py "Which file defines sayTime, and how many rows are in the users table?"
uv run python examples/ask.py --agent examples.two_teams "Who is on call for platform today?"
uv run python examples/ask.py --agent examples.pipeline "How does the page show the current time?"
```

### The Slack bot on a laptop

The bot runs as the connection `slack/main` of `config/`; its tokens are read
from Secret Manager with your gcloud login, exactly as in the cloud.

```bash
bash ../scripts/50-slack-bot-secrets.sh        # once: asks for the two tokens, stores them
uv run python -m slack_bot
```

Only one process should hold the Slack app's socket: stop the Cloud Run service or
this one, or Slack hands each event to one of them at random.

### Private repositories without a real GitLab account

`tests/gitlab/` starts GitLab in Docker with a private project that has a private
submodule, and checks cloning, search and the handling of the token.

```bash
bash tests/gitlab/setup.sh                     # first start: about 5 minutes, ~4 GB RAM
bash tests/gitlab/test.sh                      # token from an environment variable
bash tests/gitlab/test.sh --secret-manager     # token from Secret Manager (a temporary secret)
bash tests/gitlab/test.sh --ask                # also asks the agent a question
docker compose -p gitlab-test down -v
```

## Running on Google Cloud

Which service fits depends on what the flow contains.

| The flow contains | Runs on | Why |
|---|---|---|
| Agents that need Python only (`bigquery_analyst`, `coordinator`, your own tools) | Agent Runtime | Managed sessions, traces and scaling to zero; the caller reaches the agent over the Agent Platform API |
| `GitRepositoryToolset` | Cloud Run | Needs the `git` binary; the Agent Runtime image is built from `python:slim` without it |
| `SlackBot` | Cloud Run, always on | A long-running process that holds a WebSocket, not a request handler |

### Agent Runtime

[`scripts/52-deploy-example-agent.sh`](../scripts/52-deploy-example-agent.sh) deploys
`examples/data_analyst`.

```bash
bash scripts/52-deploy-example-agent.sh
AGENT_DISPLAY_NAME=example-data-analyst bash scripts/ask.sh "How many users are from Brasil?"
```

What it takes to deploy a composition:

1. **`--extra_packages=adk_components`.** `adk deploy agent_engine` uploads the agent's
   own folder only. The flag copies the library into the image and puts it on
   `PYTHONPATH`.
2. **`requirements.txt` in the agent folder** with what the components import
   ([example](examples/data_analyst/requirements.txt)).
3. **`.agent_engine_config.json`** with the size, `min_instances: 0` and
   `"identity_type": "AGENT_IDENTITY"`, so the agent gets an identity of its own.
4. **Roles for that identity**, granted after the first deployment because the
   identity does not exist before it. The script reads the principal from the
   resource and grants `roles/bigquery.jobUser`. Model access comes with the identity.

Cost: nothing while idle (`min_instances: 0`); a first question after a pause waits for
a cold start. The deploy command prints a console link to the agent's playground.

### Cloud Run: the Slack bot

[`scripts/51-deploy-slack-bot.sh`](../scripts/51-deploy-slack-bot.sh) builds
[`Dockerfile`](Dockerfile) and deploys `slack_bot`.

```bash
bash scripts/50-slack-bot-secrets.sh           # once: the two Slack tokens into Secret Manager
bash scripts/51-deploy-slack-bot.sh
gcloud run services logs read slack-bot --region us-central1 --limit 30
```

What the script sets up, and what a flow of your own needs in the same way:

| Piece | In the script |
|---|---|
| The library in the image | `COPY adk_components ./adk_components` in the Dockerfile, next to the agent folders |
| `git` in the image | `apt-get install git` in the Dockerfile |
| An identity | A service account `slack-bot` for this service only |
| Model access | A custom role with the single permission `aiplatform.endpoints.predict` |
| BigQuery | `roles/bigquery.jobUser` on the project |
| Secrets | `roles/secretmanager.secretAccessor` on each secret the flow names, and on no others. Nothing about secrets is configured on the service: the code reads them by name |
| No public entry | `--no-allow-unauthenticated --ingress=internal`; the bot only makes outbound calls |
| Always on | `--min-instances=1 --max-instances=1 --no-cpu-throttling`: the socket must stay open |

**Standing charge: about 1.7 USD per day** (1 vCPU, 1 GiB, always allocated). Stop
paying: `gcloud run services delete slack-bot --region us-central1`.

To add a private repository to the deployed bot: create the token secret, add a
`git_host` connection and the repository (with `connection:`) to `config/default.yaml`,
add the secret's name to the loop that grants `secretAccessor` in the deploy script,
redeploy. To run the deployed bot with a profile, add `ADK_PROFILE=<name>` to
`--set-env-vars` there.

On Cloud Run the file system is memory: clones count against the memory limit and are
made again after a restart. Keep to small repositories or raise `--memory`.

### What every deployment needs

| Component | Role of the runtime identity | Other |
|---|---|---|
| any agent | call Gemini (`aiplatform.endpoints.predict`; included in Agent Identity) | `GOOGLE_CLOUD_PROJECT` set; both platforms above set it |
| `Secret` | `roles/secretmanager.secretAccessor` on that secret | |
| `GitRepositoryToolset` | as `Secret`, for each token | `git` in the image; outbound HTTPS |
| `bigquery_*` | `roles/bigquery.jobUser` in the compute project; read access to the data | |
| `SlackBot` | as `Secret`, for the two tokens | an always-on instance; outbound HTTPS |

Every role the scripts grant is recorded in [`docs/IAM.md`](../docs/IAM.md).

## What is verified

Checked on 2026-12-17 and 2026-12-18 with google-adk 2.16.1.

| Check | Result |
|---|---|
| Examples `data_analyst`, `own_agent`, `two_teams`, `pipeline` through `examples/ask.py` | pass |
| Example `nested`: the same composition assembled in a script and asked a question that needed both branches | pass |
| `adk run` with `own_agent` and with `yaml_assistant` | pass |
| `adk web examples`: the examples are listed | pass |
| `adk web` with `yaml_assistant` | **fails by design**: `adk web` blocks `args` in YAML |
| Private GitLab repository with a private submodule; token from an environment variable and from Secret Manager | pass (`tests/gitlab/test.sh`, `--secret-manager`) |
| `data_analyst` in Agent Runtime with `--extra_packages` | pass: answered a BigQuery question |
| Slack bot in Cloud Run, tokens read from Secret Manager by name | pass: a direct message that needed both specialists (before connections were introduced) |
| Connections: the registry file, lookup by name, wrong kind, misspelt setting, both forms of the settings | pass (checks run in a script, not kept as a test) |
| Layered settings: default, profile, environment variables, arguments; merge by key; errors for a missing profile, a misspelt key, a connection of the wrong kind | pass (`tests/settings/test_settings.py`, on fixture files) |
| `slack_assistant` configured from `config/default.yaml`, asked a question that needed both specialists | pass (`examples/ask.py --agent slack_assistant`) |
| Slack bot started on a laptop with `slack/main` from `config/` | pass: "connected to Slack"; no question was asked |
| Slack bot image with a connections file in Cloud Run | pass for the previous layout (`connections.yaml`): "connected to Slack" |
| Slack bot image with `config/` and `pydantic-settings` in Cloud Run | pass: "connected to Slack"; no question was asked |
| `examples/data_analyst` in Agent Runtime with `pydantic-settings` in its requirements | pass: answered a BigQuery question |
| Sessions in memory and in SQLite: one session per thread, thread context, a new process continues the dialogue, simultaneous messages | pass (`tests/sessions/test_sessions.py`; a fake Slack and an agent without a model) |
| The same against the managed Sessions service, in an empty Agent Runtime instance | pass (`tests/sessions/test_sessions.py --cloud <id>`, run with the owner's credentials) |
| Slack bot in Cloud Run with `sessions.store: agent_platform` | checked on 2026-12-20 under the bot's own identity and its conditional role: get, create, list events and append event all succeed; a question in a thread on one revision, the next one in the same thread on a new revision: the session is found, not created, and "thread context: 0 unseen message(s) of 8" |
| `chart_maker` alone, and `slack_assistant` asked for "a chart of orders per month in 2024" (2026-12-20, `gemini-3.5-flash-lite`) | pass: one PNG artifact reached the outermost runner through two levels of agents-as-tools; the chart matched the figures in the text, Cyrillic labels included |
| Slack bot with a picture: upload, image inside the message, both fallbacks | pass against a fake Slack (`tests/sessions/test_sessions.py`). In Slack on 2026-12-20: five answers with one or three charts each were posted with image blocks and no fallback was logged (read from the bot's log; the owner asked the questions) |
| Trace export from a process of our own (`export_traces_to_cloud`, run on a laptop, 2026-12-20) | pass: one trace of 14 spans in Cloud Trace for one question, coordinator -> analyst -> BigQuery tools, session id on the outer spans |
| Trace export from the deployed Slack bot (revision `slack-bot-00014-knm`, a chart question in Slack, 2026-12-20) | pass: one trace of 19 spans as service `slack-bot`: coordinator -> `data_analyst` -> BigQuery tools -> `chart_maker`; the Slack thread's session id is on the outer spans. At start ADK logs a traceback about `resourcemanager_v3` (project number lookup); the export works without it |
| Agent workspace (`workspace_engineer` -> runner -> OpenCode on the VM, 2026-12-21) | pass, from a Cloud Run job with the bot's image, account and network: a question about the code answered with the right file and line in 13 s for 0.03 USD, and the next question of the same session answered from memory. From Slack: a direct message about the last three commits of one file answered correctly in 39 s for 0.12 USD (9 steps, 8 commands) |
| `tests/gitlab/test.sh` configured from `tests/gitlab/config`; `--secret-manager` as a profile that repoints the connection | pass, both |

Not verified: a real second profile for `agent/config` (there is one environment);
example 8 with another model; what an idle session store costs (expected nothing; to be read from billing); private GitHub repositories; a private
repository in Cloud Run; `GitRepositoryToolset` in Agent Runtime (expected to fail for
lack of `git`, concluded from the image template, not tried); the examples in the
browser UI of `adk web` (they were called from the terminal).

## Troubleshooting

| Symptom | Cause |
|---|---|
| `No module named 'adk_components'` | An example started without `PYTHONPATH=.`, or not from `agent/` |
| `SecretError: Cannot read secret '...'` | The secret does not exist in this project, or the identity lacks `secretAccessor` on it. Locally: `gcloud auth application-default login` |
| The model call fails in an agent of your own or in YAML | Seen with the model given as a plain string; most likely it is then called in `GOOGLE_CLOUD_LOCATION`, where the default model is not served (cause not examined). `model=gemini()` calls the `global` endpoint and works |
| `Blocked key 'args'` in `adk web` | A YAML agent with a custom toolset; use `adk run` |
| A repository question fails with `HTTP Basic: Access denied` | The token of that host is wrong or expired, or the `host` of the connection does not match the URL (a port is part of the host) |
| `ConnectionSettingsError: ... no registry is in use` | A connection was given by name before the settings were loaded; call `Settings.load` first, or pass the object |
| `Settings file ...yaml does not exist` | `ADK_PROFILE` names a profile that has no file in the config directory |
| `PermissionDenied` on sessions in the bot's logs | The identity lacks `roles/aiplatform.sessionUser`, or its condition does not match: the owner of the bot's sessions must start with `slack-` (`docs/IAM.md`) |
| `StaleSessionError` | Two writers appended to one session at once (SQLite). `SlackBot` serialises a thread; a script of your own must do the same |
| The bot is silent in Slack | Two processes hold the app's socket, or the app is not invited to the channel. Check the logs for "connected to Slack" |
| `This is WSL bash` from a script | PowerShell's `bash` is WSL; use `scripts\sh <script>` |
