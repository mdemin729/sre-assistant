# Sessions and Memory Bank

Both are child resources of the deployed agent
(`projects/.../locations/us-central1/reasoningEngines/<id>`). Nothing is created
separately: Agent Runtime gives every agent a session store and a Memory Bank.

## Sessions (short-term: one conversation)

- Created by `async_create_session`; every turn appends events (user text, tool calls,
  tool results, model text). ADK in Agent Runtime uses Agent Platform Sessions
  automatically, no code in the agent.
- A session has a free-form `user_id`. It is a label set by the caller, not an
  authenticated identity (the authenticated caller is in Cloud Audit Logs, stage 7).
- Sessions expire: default TTL is 365 days.

## Memory Bank (long-term: across conversations and users)

A memory is a text `fact` plus a `scope`. The agent has two tools
(`agent/sre_assistant/memory_tools.py`):

| Tool | Memory Bank call | When |
|---|---|---|
| `search_past_incidents(service, query)` | `memories.retrieve` (similarity search, top 5) | during an investigation |
| `save_investigation(service, symptoms, cause, resolution)` | `memories.generate` with `direct_memories_source` | when the cause is established |

`generate` consolidates: the second occurrence of the same incident updated the
existing memory instead of adding a new one, and left a revision.

### Scope options

A scope is a map of up to 5 string pairs, immutable after creation. Retrieval and
consolidation only see memories whose scope is *exactly equal* to the requested one;
there is no prefix or partial match.

| Scope | Who shares a memory | Fits |
|---|---|---|
| `{"user_id": U}` | one user, all agents using this bank | default of the raw API when generating from a session |
| `{"app_name": A, "user_id": U}` | one user of one app | what ADK's built-in memory service and `PreloadMemoryTool` / `LoadMemoryTool` always use; personal assistants |
| `{"session_id": S}` | one conversation | summaries of long sessions |
| **`{"service": "patient"}`** | **everyone asking about that service** | **this project: incident knowledge belongs to the system, not to the person** |
| `{"service": S, "env": E}`, `{"team": T}` ... | any custom partition | same idea, finer or coarser |

Consequences of the choice made here: Alice's conclusion is found in Bob's session
(verified); there is no per-user isolation of memories, so nothing personal should be
saved; a second service gets a separate, invisible-to-`patient` memory space.
Per-scope access control is possible with IAM Conditions on the memory roles (docs:
Memory Bank > IAM conditions); not used here.

## Where to look

Console (Agent Platform > Deployments > `sre-assistant`):

- **Sessions** tab: list of sessions with user id; open one to see its **Events**.
- **Memories** / Memory bank section: table with Scope, Fact, Created, Updated; the
  row menu has **View revisions** (Created, Expires, Fact) plus Edit and Delete.

API (read-only helper, `agentplatform` SDK):

```
uv run --directory agent python ../scripts/memory.py sessions [user_id]
uv run --directory agent python ../scripts/memory.py events SESSION_ID
uv run --directory agent python ../scripts/memory.py memories [service]
uv run --directory agent python ../scripts/memory.py revisions MEMORY_ID
```

SDK calls behind it: `client.sessions.list`, `client.sessions.events.list`,
`client.memory_banks.memories.list | retrieve`, `client.memory_banks.memories.revisions.list`.
Also available: `memories.rollback(name, target_revision_id)`, `memories.delete`,
`memories.purge(filter='scope.service="patient"', force=True)`.
REST for sessions: `GET https://us-central1-aiplatform.googleapis.com/v1beta1/{agent}/sessions`
and `.../sessions/{id}/events`.
