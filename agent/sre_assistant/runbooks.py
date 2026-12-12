"""Runbook search: plain keyword matching over the markdown files shipped with the agent.

Deliberately simple (no embeddings, no vector store): there are only a few runbooks,
and the point of the demo is the platform, not retrieval quality.
"""

import re
from pathlib import Path

# The runbooks directory sits next to this file, so it is packaged and deployed with the agent.
RUNBOOK_DIR = Path(__file__).parent / "runbooks"

_STOP_WORDS = {"the", "a", "an", "is", "are", "of", "to", "in", "on", "for", "and", "or", "how", "what", "with"}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP_WORDS]


def _title(markdown: str, fallback: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


# --- Tools -----------------------------------------------------------------------------
# ADK turns a plain Python function into a tool. There is no annotation or interface:
#   * the function name becomes the tool name,
#   * the docstring is sent to the model as the tool description (so it is a prompt!),
#   * the type hints become the JSON schema of the arguments,
#   * the returned dict is serialized and handed back to the model.


def search_runbooks(query: str) -> dict:
    """Searches the team's operational runbooks by keywords.

    Use this whenever the user describes a symptom (5xx errors, high latency, a bad
    deploy) or asks how to perform an operational procedure.

    Args:
        query: Keywords describing the symptom or procedure, e.g. "5xx error rate spike".

    Returns:
        A dict with `matches`: runbooks ordered by relevance, each with `name`, `title`,
        `score` and a short `snippet`. Call `read_runbook` with a `name` for the full text.
    """
    words = set(_tokens(query))
    matches = []
    for path in sorted(RUNBOOK_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = _title(text, path.stem)
        body_tokens = _tokens(text)
        # Score: occurrences in the body, plus a bonus for words found in the title or file name.
        score = sum(body_tokens.count(w) for w in words)
        score += 5 * len(words & set(_tokens(title + " " + path.stem)))
        if score == 0:
            continue
        # Snippet: the first non-heading line that mentions any query word.
        snippet = next(
            (ln.strip() for ln in text.splitlines()
             if ln.strip() and not ln.startswith("#") and words & set(_tokens(ln))),
            "",
        )
        matches.append({"name": path.name, "title": title, "score": score, "snippet": snippet[:300]})

    matches.sort(key=lambda m: m["score"], reverse=True)
    return {"status": "success", "query": query, "matches": matches}


def read_runbook(name: str) -> dict:
    """Returns the full markdown text of one runbook.

    Args:
        name: The runbook file name exactly as returned by `search_runbooks`,
            e.g. "5xx-error-rate.md".
    """
    available = sorted(p.name for p in RUNBOOK_DIR.glob("*.md"))
    # Only serve files from the known list: the model chooses `name`, so never trust it as a path.
    if name not in available:
        # Returning an error dict (instead of raising) lets the model read it and recover.
        return {"status": "error", "error": f"Unknown runbook '{name}'", "available": available}
    return {"status": "success", "name": name, "content": (RUNBOOK_DIR / name).read_text(encoding="utf-8")}
