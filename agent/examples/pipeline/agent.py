"""Components as steps of a fixed pipeline, instead of behind a coordinator.

A coordinator lets the model decide whom to call. Here the order is fixed in code with
ADK's `Workflow`, a graph of nodes given as a list of edges: first the repository
expert collects facts, then a writer turns them into a short onboarding note.

    START --> researcher --(state["findings"])--> writer

(`SequentialAgent`, the older way to say the same, is deprecated in favour of `Workflow`.)

How the hand-over works in ADK: `output_key` stores an agent's final answer in the
session state under that name, and `{findings}` in the next agent's instruction is
replaced by that value.

    cd agent && PYTHONPATH=. uv run adk web examples        (choose pipeline)
    Ask: "How does the page show the current time?"
"""

from google.adk import Workflow
from google.adk.agents import Agent

from adk_components import GitRepositoryToolset, gemini, repository_expert

repositories = GitRepositoryToolset(
    repositories=[
        {
            "name": "submodule-example",
            "url": "https://github.com/githubtraining/example-dependency.git",
            "description": "A tiny web project with a JavaScript dependency as a git submodule (js/).",
        },
    ],
)

researcher = repository_expert(
    repositories,
    name="researcher",
    # The report restates the question, so the next step needs nothing but the report.
    extra_instruction=(
        "Start with one line that restates the question. Then report the facts that answer it "
        "as a list, each with its repository/path:line. Do not write prose."
    ),
)
# The factory returns an ordinary ADK Agent, so its fields can still be set.
researcher.output_key = "findings"

writer = Agent(
    name="writer",
    model=gemini(),
    instruction="""\
Write a short onboarding note (at most 120 words) for a new developer. Below are a
question the developer asked and the facts found in the code. Answer the question
using only these facts, and keep their file references.

{findings}
""",
)

root_agent = Workflow(
    name="pipeline",
    description="Researches a question in the repository, then writes an onboarding note.",
    # An edge is (from, to); "START" is where the user's message enters the graph.
    edges=[("START", researcher), (researcher, writer)],
)
