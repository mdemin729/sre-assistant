# Agent workspace: a coding agent on a VM, driven from Slack

A virtual machine where a coding agent ([OpenCode](https://opencode.ai) with a Gemini
model on Vertex AI) works in clones of the team's repositories, with the team's skills
and instructions. The Slack bot hands it tasks; one Slack thread is one session of the
agent. The aim is to take the support engineer out of the chain *client -> Slack bot ->
support engineer* for the tasks a written-down skill can do.

The idea is the one behind [Devin's blueprints](https://docs.devin.ai/onboard-devin/environment/blueprint-reference):
the machine is described in a file in git and built from it, so what a developer has on
a laptop (skills, rules, clones) moves to the workspace by editing files. This is the
smallest version of that idea, not a copy of the product.

```mermaid
flowchart LR
    U[Person in Slack] --> B[slack-bot<br/>Cloud Run]
    B -->|"ask_engineer(request)<br/>ID token, private network"| R[runner<br/>port 8080]
    subgraph VM["VM workspace (e2-medium)"]
        R -->|"sudo -u agent: opencode run --session"| O[OpenCode]
        O --> W["~/repos: clones<br/>~/.config/opencode: skills, rules"]
        R --> S["/var/lib/workspace-runner:<br/>thread -> session, spend, limits"]
    end
    O -->|"VM's service account"| G[Gemini on Vertex AI]
    BK[(bucket: bundle.tgz)] -->|at boot| VM
```

## What is here

| Path | What |
| --- | --- |
| `blueprint.yaml` | What the machine is made of: model, limits, repositories, setup commands, knowledge |
| `home/AGENTS.md` | Rules the agent follows in every session |
| `home/skills/<name>/SKILL.md` | The skills. A skill written for Claude Code works unchanged |
| `runner/runner.py` | The HTTP service on the VM that hands requests to the agent (standard library only) |
| `runner/blueprint.py` | Checks `blueprint.yaml` and applies it on the VM |
| `vm/startup.sh` | Runs at every boot of the VM: installs, fetches the bundle, applies, starts the runner |
| `vm/workspace-agent` | The helper through which the runner starts and stops the agent as another user |
| `tests/` | Checks of the blueprint and the runner, with a script in place of OpenCode |
| `../scripts/60-deploy-workspace.sh` | Creates or updates everything in Google Cloud |
| `../agent/adk_components/workspace.py` | `workspace_engineer`: the tool the Slack bot calls |

## The blueprint

```yaml
agent:
  model: google-vertex/gemini-3.5-flash     # `opencode models google-vertex` lists them
limits:
  request_usd: 1.00       # one request is stopped when its model calls cost more
  daily_usd: 10.00        # no new requests after this much in one UTC day
  timeout_seconds: 600    # one request is stopped after this long
  parallel: 2             # requests of different sessions at the same time
repositories:             # cloned into ~/repos/<name>, updated at every boot
  - url: https://github.com/acme/billing.git
    ref: main                   # optional: a branch, a tag or a commit
    name: billing               # optional: the folder; the last part of the URL by default
    token_secret: github-token  # optional: a Secret Manager secret with a READ-ONLY token
initialize: |             # as root, when this text changes: tools, system packages
  apt-get install -y --no-install-recommends ripgrep jq
maintenance: |            # as the agent's user in ~/repos at every boot: dependencies
  npm --prefix billing ci
knowledge:                # not executed: becomes ~/repos/AGENTS.md
  - name: billing
    contents: |
      Tests: `npm test`. Never touch `migrations/`.
```

Compared with Devin's format: `initialize`, `maintenance` and `knowledge` mean the same;
repositories are listed in the file (Devin takes them from its UI); `agent` and `limits`
are ours; `runs-on`, `uses` (GitHub Actions as steps), `includes`, `post-build`, the
`clone` options and snapshots are not there. Every boot applies the blueprint to the same
disk instead of building an image: one machine, no snapshot to keep.

## Moving a developer's setup here

1. A skill: copy its folder (`~/.claude/skills/<name>/` or `.claude/skills/<name>/`) into
   `home/skills/`. OpenCode reads the same `SKILL.md` format; only `description` matters
   to it. A skill that calls tools the VM does not have needs them in `initialize`.
2. Rules that apply everywhere (your `~/.claude/CLAUDE.md`): into `home/AGENTS.md`.
3. What you know about a repository: a `knowledge` item, or better an `AGENTS.md` (or
   `CLAUDE.md`, which OpenCode reads when there is no `AGENTS.md`) in the repository.
4. The repository itself: a line under `repositories`.
5. `scripts/60-deploy-workspace.sh`. It uploads the folder and restarts the VM, which
   takes about two minutes; sessions are kept.

## Deploy

```bash
PROJECT_ID=sre-agent-517521 scripts/60-deploy-workspace.sh   # the VM; starts the standing charge
PROJECT_ID=sre-agent-517521 scripts/51-deploy-slack-bot.sh   # the bot finds the VM and gets the tool
```

Name the project: the scripts otherwise take it from the active gcloud configuration,
which on a machine with several projects may be another one.

The boot log, with a line per step and the result of one test question to the agent:

```bash
gcloud compute instances get-serial-port-output workspace --zone us-central1-a | grep "workspace: "
```

The runner's log, one line per request (never its text): the same output, `grep runner`,
or Logs Explorer with `resource.type="gce_instance"` (the serial console is copied there).

### Asking the runner by hand

The runner serves only the Slack bot's service account, so a check needs that identity.
A one-off Cloud Run job with the bot's image and account does it (this is how the
workspace was verified):

```bash
IMAGE=$(gcloud run services describe slack-bot --region us-central1 --format='value(spec.template.spec.containers[0].image)')
gcloud run jobs deploy workspace-check --region us-central1 --image "$IMAGE" \
  --service-account slack-bot@$PROJECT_ID.iam.gserviceaccount.com \
  --network=default --subnet=default --vpc-egress=private-ranges-only --max-retries=0 \
  --command=python --args='^;;^-c;;import asyncio,types;from adk_components import workspace_engineer;print(asyncio.run(workspace_engineer("http://10.128.0.2:8080")("Which repositories do you have?",types.SimpleNamespace(session=types.SimpleNamespace(id="check-1")))))'
gcloud run jobs execute workspace-check --region us-central1 --wait
gcloud run jobs delete workspace-check --region us-central1
```

Without a token only the health check answers: `gcloud compute start-iap-tunnel workspace
8080 --local-host-port=localhost:18080 --zone us-central1-a`, then
`curl localhost:18080/healthz`.

## The runner's interface

```text
POST /v1/sessions/<key>/messages      Authorization: Bearer <Google ID token, audience workspace-runner>
{"text": "..."}
-> 200 {"answer": "...", "session": "ses_...", "cost_usd": 0.03, "steps": 3,
        "commands": ["bash: rg ..."], "stopped": null | "timeout" | "cost" | "error", "error": null}
-> 400 bad key or text, 401 no valid token, 429 the day's budget is spent,
   503 busy: the conversation's previous request is still running, or every slot is taken
```

`<key>` is lower-case letters, digits and `-`. The bot sends the id of its own session of
the Slack thread, so the thread, the bot's session in the Sessions service and the
agent's session on the VM line up by one name.

## What it costs

Machine: e2-medium about 24.5 USD a month and the 30 GB disk 3 (Cloud Billing catalog),
plus an external address whose price was not looked up: **about 1 USD a day**, whatever
the number of requests. A stopped VM costs the disk.

Model: measured on the first requests, a lookup in a repository cost 0.03 USD (3 steps,
13 seconds) and a follow-up in the same session 0.006. A real investigation is tens of
steps; `limits` caps a request at 1 USD and a day at 10.

### VM or Cloud Run

Cloud Run prices from its pricing page, VM prices from the Cloud Billing catalog
(us-central1, December 2026). Assumed, not measured: a request keeps 2 vCPU and 4 GiB
busy for 6 minutes, including the start of the instance.

| Requests a day | Cloud Run, a month | VM e2-medium + disk, a month |
| --- | --- | --- |
| 10 | about 5 USD | about 27.5 USD |
| 30 | about 14 USD | about 27.5 USD |
| 60 | about 28 USD | about 27.5 USD |
| 100 | about 47 USD | about 27.5 USD |

Below about 60 requests a day Cloud Run is cheaper; above, the VM. What Cloud Run would
need that the VM gives for free: the sessions (OpenCode's data directory) copied to a
bucket after every request and back before the next, and the repositories either baked
into the image at build time (the nearest thing to Devin's snapshot) or cloned at every
cold start. Not built: the VM was chosen to start simple.

## Security

The text of a request comes from outside the team and reaches an agent with a shell.
Rules in `home/AGENTS.md` ask the agent to behave; what actually limits it:

- The VM's service account `workspace-agent` may call models, read the bundle bucket and
  read the token secrets the blueprint names. It has no other role in the project.
- Two users on the machine. The runner (`runner`) keeps its books in
  `/var/lib/workspace-runner`, which the agent (`agent`) cannot read or write; it starts
  and stops the agent through `vm/workspace-agent`, the one command sudo lets it run as
  `agent`. The agent has no sudo.
- The agent's home is a list of what may be there, rebuilt at every boot and owned by
  root: its OpenCode configuration, rules, skills and the knowledge file are read-only to
  it, and so is every other place OpenCode would read instructions from (`~/.claude`,
  `~/.agents`, an `opencode.json` next to the clones). The agent writes only in its
  clones, `~/scratch` and OpenCode's own data. Checked on the VM: each of those writes
  answers "Permission denied".
- When no request is being answered, every process of the agent's user is ended, so a
  command that a request left running does not outlive it for long.
- Repository tokens are read-only, and the agent cannot push without one.
- The VM takes no connections from the internet: one firewall rule opens port 8080 to
  the project's own subnet and to IAP tunnels, and the runner serves only callers whose
  Google ID token names the Slack bot's service account.
- A request's text is passed on standard input, never as a command-line argument.

Known and accepted for a proof of concept: all sessions share one user and one disk, so
one thread's agent can read another's scratch files and OpenCode's stored sessions, and
can change files inside a clone (an `AGENTS.md` in a repository is read when the agent
works there) until the next boot; the agent can reach the internet
(it needs the git hosts and Vertex AI), so a request can make it send what it can read;
the bot talks to the runner over HTTP inside the project's network; the default network
of the project still has `default-allow-ssh`.

## Not built

- Progress in Slack while the agent works: the bot posts when the answer is there.
- Files or pictures back from the agent.
- Starting the VM on demand and stopping it when idle.
- Traces of the agent's own steps in Cloud Trace (the bot's trace shows the call of
  `ask_engineer` and how long it took; the steps are in the runner's reply as `commands`).
- A way for the agent to change anything: by design it only reads.

## Tests

```bash
cd agent && uv run python ../workspace/tests/test_workspace.py          # blueprint and runner
cd agent && uv run python tests/workspace/test_workspace_tool.py        # the bot's tool
```
