"""Checks of the git components (adk_components) against private repositories on the test GitLab.

Plain asserts, no test framework: run it through test.sh, which sets the environment.
"""

import asyncio
import os
import shutil
import sys
from pathlib import Path

from adk_components import GitRepositoryToolset, repository_expert

REPO = "shop-app"
TOKEN = os.environ["GITLAB_READER_TOKEN"]
CACHE = Path(os.environ["TEST_CACHE"])  # a fresh directory made by test.sh

# repos.json names the connection "gitlab/local"; connections.yaml next to it says that
# its token is the environment variable GITLAB_READER_TOKEN. With --secret-manager the
# connection is given here instead, with the token as a secret name.
overrides = {"cache_dir": CACHE}
if os.environ.get("TEST_TOKEN_SECRET"):
    overrides["connections"] = [{"host": "localhost:8939", "token": os.environ["TEST_TOKEN_SECRET"]}]
toolset = GitRepositoryToolset.from_file(Path(__file__).parent / "repos.json", **overrides)
store = toolset.store


def check(name: str, condition: bool, detail: object = "") -> None:
    print(("PASS  " if condition else "FAIL  ") + name + (f"  {detail}" if detail and not condition else ""))
    if not condition:
        sys.exit(1)


def reset_cache() -> None:
    shutil.rmtree(CACHE, ignore_errors=True)


if os.environ.get("TEST_TOKEN_SECRET"):
    # The token comes from Secret Manager; the variable must play no part.
    del os.environ["GITLAB_READER_TOKEN"]
else:
    # 1. Without a token the private repository must not be readable.
    del os.environ["GITLAB_READER_TOKEN"]
    result = toolset.sync_repository(REPO)
    check("no token: refused before calling git", result["status"] == "error" and "GITLAB_READER_TOKEN" in result["error_message"], result)

    os.environ["GITLAB_READER_TOKEN"] = "glpat-not-a-real-token"
    result = toolset.sync_repository(REPO)
    check("wrong token: clone fails", result["status"] == "error", result)
    check("wrong token: nothing left in the cache", not store.is_cloned(REPO))
    reset_cache()
    os.environ["GITLAB_READER_TOKEN"] = TOKEN

# 2. With the read-only token: clone, including the private submodule.
result = toolset.sync_repository(REPO)
check("read-only token: clone succeeds", result["status"] == "success", result)
check("private submodule is checked out", [s["path"] for s in result.get("submodules", [])] == ["vendor/pricing-lib"], result)

result = toolset.search_code(REPO, "LOYALTY_DISCOUNTS")
files = {m["file"] for m in result.get("matches", [])}
check("search reaches into the submodule", "vendor/pricing-lib/pricing/discounts.py" in files, result)

result = toolset.read_file(REPO, "vendor/pricing-lib/pricing/discounts.py")
check("a submodule file can be read", '"gold": 0.175' in result.get("content", ""), result)

result = toolset.sync_repository(REPO, refresh=True)
check("refresh of an existing clone", result["status"] == "success", result)

# 3. The token must not be stored anywhere in the cache.
leaks = []
for path in CACHE.rglob("*"):
    if path.is_file() and path.stat().st_size < 5_000_000 and TOKEN.encode() in path.read_bytes():
        leaks.append(str(path))
check("token is not written to disk", not leaks, leaks)

# 4. Optional: the whole agent, model included.
if "--ask" in sys.argv:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parents[2] / "repo_assistant" / ".env")
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    root_agent = repository_expert(toolset)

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
