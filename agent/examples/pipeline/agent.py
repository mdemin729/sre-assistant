"""Components as steps of a fixed pipeline, instead of behind a coordinator.

A coordinator lets the model decide whom to call. Here the order is fixed in code with
ADK's `SequentialAgent`: first the repository expert collects facts, then a writer
turns them into a short onboarding note.

    repository_expert --(state["findings"])--> writer

How the hand-over works in ADK: `output_key` stores an agent's final answer in the
session state under that name, and `{findings}` in the next agent's instruction is
replaced by that value.

    cd agent && PYTHONPATH=. uv run adk web examples        (choose pipeline)
    Ask: "How does the page show the current time?"
"""

from google.adk.agents import Agent, SequentialAgent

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
    extra_instruction="Report the facts as a list, each with its repository/path:line. Do not write prose.",
)
# The factory returns an ordinary ADK Agent, so its fields can still be set.
researcher.output_key = "findings"

writer = Agent(
    name="writer",
    model=gemini(),
    instruction="""\
Write a short onboarding note (at most 120 words) for a new developer who asked the
question in this conversation. Use only these findings and keep their file references:

{findings}
""",
)

root_agent = SequentialAgent(
    name="pipeline",
    description="Researches a question in the repository, then writes an onboarding note.",
    sub_agents=[researcher, writer],
)
