"""Shows what the agent keeps in Agent Platform Sessions and Memory Bank (read-only).

Run from the repository root:

    uv run --directory agent python ../scripts/memory.py memories [service]
    uv run --directory agent python ../scripts/memory.py revisions MEMORY_ID
    uv run --directory agent python ../scripts/memory.py sessions [user_id]
    uv run --directory agent python ../scripts/memory.py events SESSION_ID

`memories` without a service lists every memory of the agent with its scope; with a
service it retrieves exactly the scope the agent uses: {"service": "<service>"}.
"""

import sys

import agentplatform
import google.auth

REGION = "us-central1"
DISPLAY_NAME = "sre-assistant"


def main() -> None:
    args = sys.argv[1:]
    command = args[0] if args else "memories"
    arg = args[1] if len(args) > 1 else None

    _, project = google.auth.default()
    client = agentplatform.Client(project=project, location=REGION)
    # Sessions and memories are child resources of the agent (reasoningEngines/<id>).
    agent = next(a for a in client.runtimes.list() if a.api_resource.display_name == DISPLAY_NAME)
    name = agent.api_resource.name
    print(f">> {name}\n")

    if command == "memories":
        if arg:
            found = client.memory_banks.memories.retrieve(name=name, scope={"service": arg})
            memories = [item.memory for item in found]
        else:
            memories = list(client.memory_banks.memories.list(name=name))
        for m in memories:
            print(f"{m.name.split('/')[-1]}  scope={m.scope}  updated={m.update_time:%Y-%m-%d %H:%M:%S}")
            print(f"    {m.fact}\n")
        print(f"{len(memories)} memories")

    elif command == "revisions":
        # Every create/update/delete of a memory leaves a revision: the fact as it was
        # at that moment. This is the change history of the agent's memory.
        memory_name = f"{name}/memories/{arg}"
        for r in client.memory_banks.memories.revisions.list(name=memory_name):
            print(f"{r.name.split('/')[-1]}  created={r.create_time:%Y-%m-%d %H:%M:%S}  expires={r.expire_time:%Y-%m-%d}")
            print(f"    {r.fact}\n")

    elif command == "sessions":
        config = {"filter": f'user_id="{arg}"'} if arg else None
        for s in client.sessions.list(name=name, config=config):
            print(f"{s.name.split('/')[-1]}  user={s.user_id}  updated={s.update_time:%Y-%m-%d %H:%M:%S}")

    elif command == "events":
        for e in client.sessions.events.list(name=f"{name}/sessions/{arg}"):
            parts = e.content.parts if e.content and e.content.parts else []
            for p in parts:
                if p.text:
                    what = p.text.strip().replace("\n", " ")[:160]
                elif p.function_call:
                    what = f"CALL {p.function_call.name}"
                elif p.function_response:
                    what = f"RESULT {p.function_response.name}"
                else:
                    continue
                print(f"{e.timestamp:%H:%M:%S}  {e.author:14}  {what}")

    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
