"""Generates the demo flows in lowcode/flows/ from the node definitions of a running Langflow.

Normally flows are drawn in the UI and exported. This script exists so that the demo
flows can be rebuilt after a Langflow upgrade or a change of the custom nodes:

    python scripts/build-flows.py        (needs the stack running and lowcode/.env)

Chat Input, Chat Output and Agent are taken from an exported flow (oss/langflow), the
tool nodes from the server's component catalogue with Tool Mode switched on.
"""

import copy
import json
import os
import pathlib
import random
import string
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV = dict(line.strip().split("=", 1) for line in (ROOT / ".env").read_text().splitlines() if "=" in line and not line.startswith("#"))
BASE = "http://localhost:7861"
MODEL = "gemini-default"


def call(method: str, path: str, body=None, token: str | None = None, form: bool = False):
    data = None
    headers = {}
    if body is not None:
        data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=headers, method=method)) as r:  # noqa: S310
        return json.load(r)


TOKEN = call("POST", "/api/v1/login", {"username": ENV["LANGFLOW_SUPERUSER"], "password": ENV["LANGFLOW_SUPERUSER_PASSWORD"]}, form=True)["access_token"]
CATALOGUE = call("GET", "/api/v1/all", token=TOKEN)
TEMPLATE_FLOW = json.loads((ROOT.parent / "oss" / "langflow" / "sre-assistant.flow.json").read_text(encoding="utf-8"))


# Handle of the connection that holds the app-level token (Socket Mode).
SLACK_SOCKET_CONNECTION = os.environ.get("SLACK_SOCKET_CONNECTION", "slack/socket")


def new_id(kind: str) -> str:
    return f"{kind}-{''.join(random.choices(string.ascii_letters + string.digits, k=5))}"  # noqa: S311


def base_node(kind: str) -> dict:
    """Chat Input / Chat Output / Agent copied from the exported flow, with a fresh id."""
    node = copy.deepcopy(next(n for n in TEMPLATE_FLOW["data"]["nodes"] if n["data"]["type"] == kind))
    node["id"] = node["data"]["id"] = new_id(kind)
    node.pop("selected", None)
    return node


def tool_node(category: str, class_name: str, x: int, y: int, connection: str | None = None) -> dict:
    """A catalogue node switched to Tool Mode (what the toggle in the UI does).

    `connection` is a Langflow connection reference, "<provider>/<handle>", for the
    built-in Slack and Jira nodes. `frontend_node` must be sent along: several built-in
    nodes share one source file, and Langflow picks the class from the node's metadata.
    """
    key = next(k for k in CATALOGUE[category] if f":{class_name}@" in k)
    spec = copy.deepcopy(CATALOGUE[category][key])
    if connection:
        spec["template"]["connection"]["value"] = connection
    updated = call(
        "POST",
        "/api/v1/custom_component/update",
        {
            "code": spec["template"]["code"]["value"],
            "frontend_node": spec,
            "template": spec["template"],
            "field": "tool_mode",
            "field_value": True,
            "tool_mode": True,
        },
        token=TOKEN,
    )
    if connection:
        updated["template"]["connection"]["value"] = connection
    if not (updated.get("metadata") or {}).get("component_class_name"):
        updated["metadata"] = spec.get("metadata")
    node_id = new_id(class_name)
    return {
        "id": node_id,
        "type": "genericNode",
        "position": {"x": x, "y": y},
        "data": {"id": node_id, "type": class_name, "showNode": True, "node": updated},
        "measured": {"width": 320, "height": 300},
    }


def plain_node(category: str, key_part: str, x: int, y: int, values: dict | None = None) -> dict:
    """A catalogue node as it is dragged onto the canvas, with some field values set."""
    key = next(k for k in CATALOGUE[category] if key_part in k)
    spec = copy.deepcopy(CATALOGUE[category][key])
    for field, value in (values or {}).items():
        spec["template"][field]["value"] = value
    # Bundled nodes must keep their namespaced type ("ext:slack:...@official"): Langflow
    # recognises a trigger node by it, and with the short name no trigger is ever created.
    kind = key if key.startswith("ext:") else (spec.get("name") or key)
    node_id = new_id(spec.get("name") or key)
    return {
        "id": node_id,
        "type": "genericNode",
        "position": {"x": x, "y": y},
        "data": {"id": node_id, "type": kind, "showNode": True, "node": spec},
        "measured": {"width": 320, "height": 300},
    }


def handle(value: dict, compact: bool) -> str:
    text = json.dumps(value, separators=(",", ":")) if compact else json.dumps(value)
    return text.replace('"', "œ")  # Langflow's own encoding of handles


def edge(source: dict, output: str, output_types: list, target: dict, field: str, input_types: list, field_type: str) -> dict:
    s = {"dataType": source["data"]["type"], "id": source["id"], "name": output, "output_types": output_types}
    t = {"fieldName": field, "id": target["id"], "inputTypes": input_types, "type": field_type}
    return {
        "id": f"reactflow__edge-{source['id']}{handle(s, True)}-{target['id']}{handle(t, True)}",
        "source": source["id"],
        "target": target["id"],
        "sourceHandle": handle(s, False),
        "targetHandle": handle(t, False),
        "data": {"sourceHandle": s, "targetHandle": t},
        "animated": False,
        "className": "",
        "selected": False,
    }


def agent_flow(name: str, endpoint: str, description: str, instruction: str, tools: list[tuple]) -> dict:
    chat_in, chat_out, agent = base_node("ChatInput"), base_node("ChatOutput"), base_node("Agent")
    chat_in["position"], agent["position"], chat_out["position"] = {"x": 0, "y": 300}, {"x": 900, "y": 150}, {"x": 1400, "y": 300}
    template = agent["data"]["node"]["template"]
    template["system_prompt"]["value"] = instruction
    for option in template["model"]["value"] + (template["model"].get("options") or []):
        option["name"] = MODEL
    # The exported template carries a sample chat message; start with an empty box.
    chat_in["data"]["node"]["template"]["input_value"]["value"] = ""
    tool_nodes = [tool_node(*tool[:2], 400, 40 + 380 * i, *tool[2:]) for i, tool in enumerate(tools)]
    # Handle names and types below are those of the template flow's own edges.
    edges = [
        edge(chat_in, "message", ["Message"], agent, "input_value", ["Message"], "str"),
        edge(agent, "response", ["Message"], chat_out, "input_value", ["Data", "JSON", "DataFrame", "Table", "Message"], "other"),
    ] + [edge(t, "component_as_tool", ["Tool"], agent, "tools", ["Tool"], "other") for t in tool_nodes]
    return {
        "name": name,
        "description": description,
        "endpoint_name": endpoint,
        "data": {"nodes": [chat_in, *tool_nodes, agent, chat_out], "edges": edges, "viewport": {"x": 40, "y": 40, "zoom": 0.6}},
        "is_component": False,
    }


def slack_bot_flow() -> dict:
    """Slack message -> agent -> reply in the same thread.

    The trigger node has two outputs; the "Event" one carries the channel and the thread
    of the message, which the agent needs in order to answer in the right place, so the
    whole event is turned into text (Parser in Stringify mode) and given to the agent.
    The reply is not the flow's output: the agent posts it with a tool.
    """
    trigger = plain_node("slack", "SlackOnMessageTrigger", 0, 300, {"connection": SLACK_SOCKET_CONNECTION})
    parser = plain_node("processing", "ParserComponent", 420, 420, {"mode": "Stringify"})
    agent, chat_out = base_node("Agent"), base_node("ChatOutput")
    agent["position"], chat_out["position"] = {"x": 1300, "y": 250}, {"x": 1800, "y": 400}
    template = agent["data"]["node"]["template"]
    template["system_prompt"]["value"] = (
        "You are the team's assistant inside Slack. Your input is one Slack event as JSON; its `payload` holds "
        "`text` (what the person wrote), `channel_id`, `channel_type`, `ts` and `thread_ts`.\n"
        "1. Work out the answer to `text`. Use the tools when the question is about data: BigQuery for the shop "
        "dataset `bigquery-public-data.thelook_ecommerce` (describe tables before writing SQL), GitHub for "
        "repositories, the recall tool for the team's saved preferences.\n"
        "2. Post the answer with the Slack post-message tool, exactly once: `channel` = `channel_id`; "
        "`thread_ts` = the event's `thread_ts` if it has one, otherwise its `ts`; when `channel_type` is `im` "
        "leave `thread_ts` empty. `text` = your answer in Slack formatting (*bold*, no tables, short).\n"
        "Never post more than one message and never post anywhere else. If a tool fails, say so in the reply.\n"
        "3. Finish with one line saying what you posted."
    )
    for option in template["model"]["value"] + (template["model"].get("options") or []):
        option["name"] = MODEL
    tools = [
        tool_node("slack", "SlackPostAsAppComponent", 860, 0, "slack/bot"),
        tool_node(*RECALL, 860, 360),
        tool_node(*BQ_DESCRIBE, 860, 700),
        tool_node(*BQ, 860, 1040),
        tool_node(*GH_LIST, 860, 1380),
        tool_node(*GH_READ, 860, 1720),
    ]
    edges = [
        edge(trigger, "trigger_event", ["JSON"], parser, "input_data", ["DataFrame", "Table", "Data", "JSON"], "other"),
        edge(parser, "parsed_text", ["Message"], agent, "input_value", ["Message"], "str"),
        edge(agent, "response", ["Message"], chat_out, "input_value", ["Data", "JSON", "DataFrame", "Table", "Message"], "other"),
    ] + [edge(t, "component_as_tool", ["Tool"], agent, "tools", ["Tool"], "other") for t in tools]
    return {
        "name": "Slack bot (answers in Slack)",
        "description": "Runs when someone writes to the Slack app or mentions it, and replies in the same thread. "
        "Needs Langflow connections slack/socket (app-level token) and slack/bot (bot token), the trigger "
        "switched on, and the listener process.",
        "endpoint_name": "slack-bot",
        "data": {"nodes": [trigger, parser, *tools, agent, chat_out], "edges": edges, "viewport": {"x": 40, "y": 40, "zoom": 0.5}},
        "is_component": False,
    }


BQ = ("google_cloud", "BigQueryReadOnlyQuery")
BQ_DESCRIBE = ("google_cloud", "BigQueryDescribe")
GH_LIST = ("github_public", "GitHubListFiles")
GH_READ = ("github_public", "GitHubReadFile")
REMEMBER = ("google_cloud", "MemoryBankRemember")
RECALL = ("google_cloud", "MemoryBankRecall")
DOCS_LIST = ("google_cloud", "GoogleDocsList")
DOCS_READ = ("google_cloud", "GoogleDocsRead")

FLOWS = [
    agent_flow(
        "Data analyst (BigQuery)",
        "data-analyst",
        "Answers business questions with SQL over BigQuery.",
        "You are a data analyst. Answer questions with SQL over BigQuery.\n"
        "Unless the user names another dataset, use the public dataset "
        "`bigquery-public-data.thelook_ecommerce` (an online shop: orders, order_items, products, users).\n"
        "Before writing SQL, call the describe tool to list the tables and to get the columns of the tables you need.\n"
        "Always use fully qualified table names in backticks and add a LIMIT.\n"
        "Answer with a short conclusion, then a small table with the numbers, then the SQL you ran.",
        [BQ_DESCRIBE, BQ],
    ),
    agent_flow(
        "Repository guide (GitHub)",
        "repo-guide",
        "Explains what is inside a GitHub repository by reading its files.",
        "You explain GitHub repositories to people who do not read code.\n"
        "List the files first, then read the README and the few files that matter for the question.\n"
        "Read at most six files. Quote file paths you relied on. Say so when the repository does not answer the question.",
        [GH_LIST, GH_READ],
    ),
    agent_flow(
        "Research assistant (BigQuery + GitHub + memory)",
        "research-assistant",
        "One agent over several data sources, with long-term memory in Google Cloud Memory Bank.",
        "You are a research assistant with two kinds of sources: BigQuery tables and GitHub repositories, "
        "and a long-term memory shared by the team.\n"
        "At the start of every task call the recall tool with the topic of the question, and follow what it returns "
        "(preferences, definitions, earlier decisions).\n"
        "When the user states a preference, a definition or a decision that should hold in future conversations, "
        "or asks you to remember something, call the remember tool with one self-contained sentence. "
        "Do not save ordinary answers or numbers.\n"
        "Pick the source that fits the question; use both when the question needs both.\n"
        "For BigQuery: describe the dataset and tables before writing SQL, use fully qualified names, add a LIMIT. "
        "The default dataset is `bigquery-public-data.thelook_ecommerce`.\n"
        "For GitHub: list files, then read only the files that matter.\n"
        "Name the sources you used at the end of the answer, including memory when it changed the answer.",
        [RECALL, REMEMBER, BQ_DESCRIBE, BQ, GH_LIST, GH_READ],
    ),
    agent_flow(
        "Document assistant (Google Docs)",
        "docs-assistant",
        "Answers from the Google Docs that were shared with the workbench's service account. Cloud Run only.",
        "You answer questions from the team's Google Docs.\n"
        "List the shared documents first (filter by words from the question), then read the ones that matter. "
        "Read at most four documents.\n"
        "Answer only from what the documents say and name the documents you used. "
        "If no shared document covers the question, say so and say that a document has to be shared with the workbench.",
        [DOCS_LIST, DOCS_READ],
    ),
    agent_flow(
        "Workspace assistant (Slack + Jira + Google Docs)",
        "workspace-assistant",
        "One read-only agent over Slack messages, Jira issues and shared Google Docs. Cloud Run only; "
        "needs Langflow connections named slack/work and jira/work.",
        "You are a workspace assistant for a team. You can look into three places: Slack (search messages, "
        "read a thread), Jira (search the issues of a project, read one issue) and the team's Google Docs "
        "(list shared documents, read one).\n"
        "Pick the source that fits the question and use several when the question spans them.\n"
        "Slack: search first; to read a whole conversation call the read-thread tool with the channel id and the "
        "message timestamp from a search result.\n"
        "Jira: search needs a project key in upper case (ask for it if you do not know it); read an issue by its "
        "key, for example DEMO-1.\n"
        "Google Docs: list documents first, then read the ones that matter.\n"
        "You only read: never create, change or send anything.\n"
        "Answer briefly, and name the sources you used (channel, issue key, document title). "
        "If a tool returns an error, say so plainly instead of guessing.",
        [
            ("slack", "SlackSearchComponent", "slack/work"),
            ("slack", "SlackReadThreadComponent", "slack/work"),
            ("jira", "JiraSearchIssuesComponent", "jira/work"),
            ("jira", "JiraReadIssueComponent", "jira/work"),
            DOCS_LIST,
            DOCS_READ,
        ],
    ),
]
FLOWS.append(slack_bot_flow())

if __name__ == "__main__":
    out = ROOT / "flows"
    out.mkdir(exist_ok=True)
    for flow in FLOWS:
        path = out / f"{flow['endpoint_name']}.flow.json"
        path.write_text(json.dumps(flow, indent=1), encoding="utf-8")
        print("wrote", path.relative_to(ROOT))
