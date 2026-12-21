# Granted IAM roles

Every role granted by this project's scripts is recorded here: to whom, what, why, and
by which script.

| Principal | Role | Scope | Why | Script |
|---|---|---|---|---|
| `run-builder@…` (service account) | `roles/run.builder` | project | Identity for Cloud Build when deploying Cloud Run from source: read uploaded sources, write build logs, push the image. Used instead of granting roles to the default Compute Engine account. | `05-setup-build-sa.sh` |
| `patient-run@…` (service account) | _none_ | — | Runtime identity of the `patient` service. It only writes to stdout, so it needs no roles. | `10-deploy-patient.sh` |
| `patient-invoker@…` (service account) | `roles/run.invoker` | the `patient` Cloud Run service only | Lets Cloud Scheduler jobs call the private `patient` service with an OIDC token. | `11-setup-load.sh` |
| `web-chat@…` (service account) | `projects/sre-agent-517521/roles/sreAgentInvoker` (custom: `aiplatform.reasoningEngines.get`, `aiplatform.reasoningEngines.query`) | the `sre-assistant` agent resource only (not the project) | Runtime identity of the web chat. It may read and query this one agent; it cannot call models, read logs, or touch other agents. Sessions are created through the agent (`:query`), so no session role is needed. | `30-deploy-web.sh` |
| `slack-bot@…` (service account) | `projects/sre-agent-517521/roles/geminiCaller` (custom: `aiplatform.endpoints.predict`) | project | Runtime identity of the ADK Slack bot. Calling Gemini needs this one permission; `roles/aiplatform.user` would also allow creating agents, endpoints and datasets. | `51-deploy-slack-bot.sh` |
| `slack-bot@…` (service account) | `roles/bigquery.jobUser` | project | The BigQuery analyst runs query jobs, billed to this project. The demo dataset is public, so no data role is needed. The toolset itself refuses anything but SELECT and caps a query at 2 GB. | `51-deploy-slack-bot.sh` |
| `slack-bot@…` (service account) | `roles/telemetry.tracesWriter` | project | Sends the spans of the agents' steps to Cloud Trace (one permission: `telemetry.traces.write`). `roles/cloudtrace.agent` and `roles/telemetry.writer` would also allow other writes. |
| `workspace-agent@…` (service account of the VM `workspace`) | `projects/…/roles/geminiCaller` (custom: `aiplatform.endpoints.predict`) | project | The coding agent on the VM calls Gemini. The agent runs commands that a stranger's text may have talked it into, so this account is what limits the damage: no other project role. |
| `workspace-agent@…` | `roles/storage.objectViewer` | bucket `<project>-workspace` | The VM fetches its bundle (blueprint, skills, runner) at boot. |
| `workspace-agent@…` | `roles/secretmanager.secretAccessor` | each secret named as `token_secret` in `workspace/blueprint.yaml` (none at present) | Read-only tokens for private repositories. |
| `slack-bot@…` | none added | — | The bot calls the workspace runner with an ID token of its own account; the runner (not IAM) checks that the token names this account. |
| `slack-bot@…` (service account) | `roles/aiplatform.sessionUser`, with the condition `api.getAttribute('aiplatform.googleapis.com/sessionUserId', '').startsWith('slack-')` | project | The bot keeps its dialogues in the managed Sessions service (create, read, append, delete). Session roles can only be granted on the project, so the condition narrows the grant to sessions whose owner starts with `slack-`, which is how the bot names the owner; the sessions of `sre-assistant` and the other agents stay out of reach. The bot never lists sessions (`ListSessions` ignores conditions). | `51-deploy-slack-bot.sh` |
| `slack-bot@…` (service account) | `roles/secretmanager.secretAccessor` | the secrets `slack-bot-app-token` and `slack-bot-bot-token` only | The bot reads its two Slack tokens from these secrets at start, by the names given in `agent/slack_bot/__main__.py`. | `51-deploy-slack-bot.sh` |

Humans opening the web chat need `roles/run.invoker` on the `web` Cloud Run service
(a project owner already has it). Not granted by the scripts.

### The agent (Agent Identity)

Principal (read from the resource's `spec.effectiveIdentity`, not a service account):
`principal://agents.global.org-305436289203.system.id.goog/resources/aiplatform/projects/551808408166/locations/us-central1/reasoningEngines/6285882412350046208`

| Role | Scope | Why | Script |
|---|---|---|---|
| `roles/mcp.toolUser` | project | Permission `mcp.tools.call`: required to call any tool on Google's remote MCP servers. | `21-grant-agent-roles.sh` |
| `roles/logging.viewer` | project | Read log entries through the Cloud Logging MCP server (`list_log_entries`). | `21-grant-agent-roles.sh` |
| `roles/monitoring.viewer` | project | Read time series and alert policies through the Cloud Monitoring MCP server. | `21-grant-agent-roles.sh` |
| `roles/aiplatform.agentDefaultAccess`, `roles/aiplatform.agentContextEditor` | — | Not granted by us: every agent identity has them by default (its own logging, metrics, model access, sessions, memories). Stage 5 relies on `agentContextEditor` for Memory Bank reads and writes; nothing extra granted. | — |

The agent has no role that allows changing anything in the project.

### The component-library example agent (Agent Identity)

`example-data-analyst` in Agent Runtime (`agent/examples/data_analyst`); the principal
is read from the resource in the same way.

| Role | Scope | Why | Script |
|---|---|---|---|
| `roles/bigquery.jobUser` | project | The BigQuery analyst runs query jobs, billed to this project. The demo dataset is public; the toolset refuses anything but SELECT and caps a query at 1 GB. | `52-deploy-example-agent.sh` |

## What the human running the scripts needs

Per the quickstart: `roles/aiplatform.user` and `roles/storage.admin` on the project,
plus `roles/serviceusage.serviceUsageAdmin` to enable APIs. A project owner already has
all of these.

## Identities that exist without us granting anything

| Principal | Role | Where it comes from |
|---|---|---|
| `service-551808408166@gcp-sa-aiplatform-re.iam.gserviceaccount.com` | `roles/aiplatform.reasoningEngineServiceAgent` | Default identity of agents in Agent Runtime, created and granted by Google and shared by all agents in the project. Our agent used it in stage 2 and no longer does since stage 4 (Agent Identity). |

## Audit configuration (not a role, but part of the project IAM policy)

`scripts/40-enable-audit-logs.sh` enables Data Access audit logs (ADMIN_READ,
DATA_READ, DATA_WRITE) for `aiplatform.googleapis.com`, `logging.googleapis.com`,
`monitoring.googleapis.com` and `mcp.googleapis.com`. Reading them requires
`roles/logging.privateLogViewer`.
