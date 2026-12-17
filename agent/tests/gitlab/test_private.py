"""Checks of the repository assistant against private repositories on the test GitLab.

Plain asserts, no test framework: run it through test.sh, which sets the environment.
"""

import asyncio
import os
import shutil
import sys
from pathlib import Path

from repo_assistant import repo_store, repo_tools

REPO = "shop-app"
TOKEN = os.environ["GITLAB_READER_TOKEN"]


def check(name: str, condition: bool, detail: object = "") -> None:
    print(("PASS  " if condition else "FAIL  ") + name + (f"  {detail}" if detail and not condition else ""))
    if not condition:
        sys.exit(1)


def reset_cache() -> None:
    shutil.rmtree(repo_store.CACHE_DIR, ignore_errors=True)


# 1. Without a token the private repository must not be readable.
del os.environ["GITLAB_READER_TOKEN"]
result = repo_tools.sync_repository(REPO)
check("no token: refused before calling git", result["status"] == "error" and "GITLAB_READER_TOKEN" in result["error_message"], result)

os.environ["GITLAB_READER_TOKEN"] = "glpat-not-a-real-token"
result = repo_tools.sync_repository(REPO)
check("wrong token: clone fails", result["status"] == "error", result)
check("wrong token: nothing left in the cache", not repo_store.is_cloned(REPO))
reset_cache()

# 2. With the read-only token: clone, including the private submodule.
os.environ["GITLAB_READER_TOKEN"] = TOKEN
result = repo_tools.sync_repository(REPO)
check("read-only token: clone succeeds", result["status"] == "success", result)
check("private submodule is checked out", [s["path"] for s in result.get("submodules", [])] == ["vendor/pricing-lib"], result)

result = repo_tools.search_code(REPO, "LOYALTY_DISCOUNTS")
files = {m["file"] for m in result.get("matches", [])}
check("search reaches into the submodule", "vendor/pricing-lib/pricing/discounts.py" in files, result)

result = repo_tools.read_file(REPO, "vendor/pricing-lib/pricing/discounts.py")
check("a submodule file can be read", '"gold": 0.175' in result.get("content", ""), result)

result = repo_tools.sync_repository(REPO, refresh=True)
check("refresh of an existing clone", result["status"] == "success", result)

# 3. The token must not be stored anywhere in the cache.
leaks = []
for path in Path(repo_store.CACHE_DIR).rglob("*"):
    if path.is_file() and path.stat().st_size < 5_000_000 and TOKEN.encode() in path.read_bytes():
        leaks.append(str(path))
check("token is not written to disk", not leaks, leaks)

# 4. Optional: the whole agent, model included.
if "--ask" in sys.argv:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parents[2] / "repo_assistant" / ".env")
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    from repo_assistant.agent import root_agent

    async def ask(question: str) -> str:
        runner = InMemoryRunner(agent=root_agent, app_name="repo_assistant")
        session = await runner.session_service.create_session(app_name="repo_assistant", user_id="test")
        message = types.Content(role="user", parts=[types.Part(text=question)])
        answer = ""
        async for event in runner.run_async(user_id="test", session_id=session.id, new_message=message):
            for part in (event.content.parts if event.content else None) or []:
                if part.function_call:
                    print("      tool:", part.function_call.name, dict(part.function_call.args))
                elif part.text and event.is_final_response():
                    answer += part.text
        return answer

    answer = asyncio.run(ask("What discount does a gold loyalty customer get in the shop, and where is it defined?"))
    print("      answer:", answer.replace("\n", "\n              "))
    check("agent: correct number", "17.5" in answer or "0.175" in answer)
    check("agent: cites the submodule file", "vendor/pricing-lib/pricing/discounts.py" in answer)

print("\nALL CHECKS PASSED")
