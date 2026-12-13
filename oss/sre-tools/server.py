"""MCP server with the agent's own tools: runbooks and long-term incident memory.

The same four tools the Google variant has as ADK function tools, exposed over the
Model Context Protocol instead, so that any MCP-capable agent runtime (Langflow here)
can use them without custom code inside the runtime.

    search_runbooks / read_runbook         markdown files from /runbooks
    search_past_incidents / save_investigation
                                           Postgres, one row per incident memory plus a
                                           revision per change (history is kept)

Memory is scoped by service, not by user, exactly as in the Google variant: an
incident conclusion saved in one person's session is found in everybody's.
Search is PostgreSQL full-text search; there is no LLM in the memory path.
"""

import os
import re
from pathlib import Path

import psycopg
from mcp.server.mcpserver import MCPServer  # MCP SDK 2.x (called FastMCP in 1.x)
from mcp.server.transport_security import TransportSecuritySettings

RUNBOOK_DIR = Path(os.environ.get("RUNBOOK_DIR", "/runbooks"))
DATABASE_URL = os.environ["DATABASE_URL"]

mcp = MCPServer("sre-tools")

SCHEMA = """
CREATE TABLE IF NOT EXISTS incident_memory (
    id          BIGSERIAL PRIMARY KEY,
    service     TEXT NOT NULL,
    fact        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS incident_memory_revision (
    id          BIGSERIAL PRIMARY KEY,
    memory_id   BIGINT NOT NULL REFERENCES incident_memory(id) ON DELETE CASCADE,
    fact        TEXT NOT NULL,
    saved_by    TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def db() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, autocommit=True)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))


def _runbooks() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(RUNBOOK_DIR.glob("*.md"))}


@mcp.tool()
def search_runbooks(query: str) -> dict:
    """Searches the team's operational runbooks by keywords.

    Use this whenever the user describes a symptom (5xx errors, high latency, a bad
    deploy) or asks how to perform an operational procedure.

    Args:
        query: Keywords describing the symptom or procedure, e.g. "5xx error rate spike".
    """
    wanted = _words(query)
    matches = []
    for name, text in _runbooks().items():
        title = text.splitlines()[0].lstrip("# ").strip()
        score = len(wanted & _words(text)) + 2 * len(wanted & _words(title + " " + name))
        if score:
            matches.append({"name": name, "title": title, "score": score})
    matches.sort(key=lambda m: -m["score"])
    return {"query": query, "matches": matches[:3]}


@mcp.tool()
def read_runbook(name: str) -> dict:
    """Returns the full markdown text of one runbook.

    Args:
        name: The runbook file name exactly as returned by search_runbooks,
            e.g. "5xx-error-rate.md".
    """
    runbooks = _runbooks()  # an allow-list: only names that really exist are readable
    if name not in runbooks:
        return {"error": f"Unknown runbook {name!r}", "available": list(runbooks)}
    return {"name": name, "content": runbooks[name]}


@mcp.tool()
def search_past_incidents(service: str, query: str) -> dict:
    """Searches long-term memory for conclusions of past investigations of a service.

    Call this during an investigation to check whether a similar problem has been seen
    before and what helped.

    Args:
        service: Name of the investigated service, e.g. "patient".
        query: Short description of the current symptoms, e.g. "5xx errors on /ok".
    """
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id, fact, updated_at,
                   ts_rank(to_tsvector('english', fact),
                           websearch_to_tsquery('english', %(q)s)) AS rank
            FROM incident_memory
            WHERE service = %(service)s
            ORDER BY rank DESC, updated_at DESC
            LIMIT 5
            """,
            {"service": service, "q": " OR ".join(sorted(_words(query))) or query},
        ).fetchall()
    return {
        "service": service,
        "incidents": [
            {"memory_id": r[0], "fact": r[1], "updated": r[2].isoformat()} for r in rows
        ],
    }


@mcp.tool()
def save_investigation(
    service: str, symptoms: str, cause: str, resolution: str, saved_by: str = ""
) -> dict:
    """Saves the conclusion of a finished investigation to long-term memory.

    Call this once, when the cause of a problem has been established (or the user tells
    you what fixed it). Do not save guesses or routine "everything is healthy" checks.

    Args:
        service: Name of the investigated service, e.g. "patient".
        symptoms: What was observed, with numbers and the time range (UTC).
        cause: The established root cause.
        resolution: What fixed it or what was recommended (and whether it was confirmed).
        saved_by: Who asked to record it (user name or id), if known.
    """
    fact = f"Symptoms: {symptoms} Cause: {cause} Resolution: {resolution}"
    with db() as conn:
        # "Consolidation" without an LLM: an incident with the same cause for the same
        # service updates the existing memory instead of adding a duplicate.
        row = conn.execute(
            """
            SELECT id FROM incident_memory
            WHERE service = %s
              AND ts_rank(to_tsvector('english', fact), plainto_tsquery('english', %s)) > 0
            ORDER BY updated_at DESC LIMIT 1
            """,
            (service, cause),
        ).fetchone()
        if row:
            memory_id, action = row[0], "UPDATED"
            conn.execute(
                "UPDATE incident_memory SET fact = %s, updated_at = now() WHERE id = %s",
                (fact, memory_id),
            )
        else:
            action = "CREATED"
            memory_id = conn.execute(
                "INSERT INTO incident_memory (service, fact) VALUES (%s, %s) RETURNING id",
                (service, fact),
            ).fetchone()[0]
        conn.execute(
            "INSERT INTO incident_memory_revision (memory_id, fact, saved_by) VALUES (%s, %s, %s)",
            (memory_id, fact, saved_by or None),
        )
    return {"service": service, "action": action, "memory_id": memory_id}


if __name__ == "__main__":
    with db() as conn:
        conn.execute(SCHEMA)
    # Streamable HTTP: the current MCP transport; the endpoint is /mcp.
    # The SDK checks the Host header (DNS-rebinding protection) and by default accepts
    # only loopback names; other containers call this server as "sre-tools:8000".
    mcp.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=8000,
        stateless_http=True,
        transport_security=TransportSecuritySettings(allowed_hosts=["sre-tools:8000", "localhost:8000"]),
    )
