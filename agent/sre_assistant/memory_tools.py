"""Long-term memory of past investigations, stored in Agent Platform Memory Bank.

Why custom tools instead of ADK's built-in ones
-----------------------------------------------
ADK ships `PreloadMemoryTool` / `LoadMemoryTool` and a `VertexAiMemoryBankService`
that Agent Runtime wires up automatically. That service always uses the scope
`{"app_name": ..., "user_id": ...}`: memories belong to one *user*. For an SRE
assistant that is the wrong owner: an incident conclusion found by Alice must be
visible to Bob. So these two tools call the Memory Bank API directly and use the scope
`{"service": "<service name>"}`: memories belong to the *service* being investigated.

A scope is just a small string map (max 5 pairs). Memory Bank only ever returns and
consolidates memories whose scope is exactly equal to the requested one, so the scope
is effectively the "partition key" of the memory.

The Memory Bank lives inside the Agent Runtime resource (`reasoningEngines/<id>`), so
there is nothing to create: the agent only needs to know its own resource ID, which
Agent Runtime provides in the GOOGLE_CLOUD_AGENT_ENGINE_ID environment variable.
For local runs put the ID of the deployed agent into `.env` (see `.env.example`);
without it the tools report that memory is not configured.
"""

import os
import re

import agentplatform

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
AGENT_ENGINE_ID = os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID", "")

# Scope values must not contain `*`; keep service names to a conservative alphabet.
_SERVICE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")

_client = None  # created lazily: importing this module must not require credentials


def _memories():
    """Returns the async `memories` API surface of the Agent Platform SDK."""
    global _client
    if _client is None:
        # `.aio` is the asyncio flavour of the client. ADK tools may be `async def`;
        # ADK awaits them, so a slow API call does not block other requests.
        _client = agentplatform.Client(project=PROJECT_ID, location=LOCATION).aio
    return _client.memory_banks.memories


def _check(service: str) -> str | None:
    """Returns an error message, or None if memory can be used for this service."""
    if not AGENT_ENGINE_ID:
        return "Memory Bank is not configured (GOOGLE_CLOUD_AGENT_ENGINE_ID is not set)."
    if not _SERVICE_NAME.match(service):
        return f"Invalid service name: {service!r}."
    return None


async def search_past_incidents(service: str, query: str) -> dict:
    """Searches long-term memory for conclusions of past investigations of a service.

    Call this at the start of an investigation, after looking at live data, to check
    whether a similar problem has been seen before and what helped.

    Args:
        service: Name of the investigated service, e.g. "patient".
        query: Short description of the current symptoms, e.g. "5xx errors on /ok".

    Returns:
        A dict with `incidents`: a list of remembered facts, most similar first, each
        with `fact`, `updated` (when it was last saved) and `memory` (resource name).
    """
    error = _check(service)
    if error:
        return {"error": error}
    try:
        results = await _memories().retrieve(
            name=f"reasoningEngines/{AGENT_ENGINE_ID}",
            scope={"service": service},
            similarity_search_params={"search_query": query, "top_k": 5},
        )
        incidents = []
        async for item in results:
            memory = item.memory
            incidents.append(
                {
                    "fact": memory.fact,
                    "updated": memory.update_time.isoformat() if memory.update_time else None,
                    "memory": memory.name,
                }
            )
        return {"service": service, "incidents": incidents}
    except Exception as e:  # report to the model instead of failing the whole turn
        return {"error": f"Memory search failed: {e}"}


async def save_investigation(service: str, symptoms: str, cause: str, resolution: str) -> dict:
    """Saves the conclusion of a finished investigation to long-term memory.

    Call this once, when the cause of a problem has been established (or the user
    tells you what fixed it). Do not save guesses or routine "everything is healthy"
    checks. Writing to memory is the only thing this agent is allowed to change.

    Args:
        service: Name of the investigated service, e.g. "patient".
        symptoms: What was observed, with numbers and the time range (UTC).
        cause: The established root cause.
        resolution: What fixed it or what was recommended (and whether it was confirmed).

    Returns:
        A dict with `saved`: the list of memory changes, each with `action`
        (CREATED / UPDATED / DELETED) and `memory` (resource name).
    """
    error = _check(service)
    if error:
        return {"error": error}
    fact = (
        f"Incident on service {service}. Symptoms: {symptoms} "
        f"Cause: {cause} Resolution: {resolution}"
    )
    try:
        # `generate` with `direct_memories_source` skips LLM extraction (the fact is
        # already written) but still runs *consolidation*: Memory Bank compares the
        # fact with existing memories of the same scope and decides to create a new
        # memory, update an existing one, or drop a duplicate. Every change produces a
        # memory revision, which is what the audit trail in the console shows.
        operation = await _memories().generate(
            name=f"reasoningEngines/{AGENT_ENGINE_ID}",
            direct_memories_source={"direct_memories": [{"fact": fact}]},
            scope={"service": service},
            config={"wait_for_completion": True},
        )
        saved = []
        response = operation.response
        for generated in (response.generated_memories or []) if response else []:
            saved.append(
                {
                    "action": generated.action.name if generated.action else None,
                    "memory": generated.memory.name if generated.memory else None,
                }
            )
        return {"service": service, "saved": saved}
    except Exception as e:
        return {"error": f"Saving to memory failed: {e}"}
