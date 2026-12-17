"""Toolsets inside an agent of your own: the smallest level of reuse.

No ready agent and no coordinator: one ADK `Agent` with your instruction, and two
toolsets from the library in `tools=[...]`. The model sees the tools of both and
decides which to call.

    cd agent && PYTHONPATH=. uv run adk web examples        (choose own_agent)
"""

from google.adk.agents import Agent

from adk_components import GitRepositoryToolset, bigquery_readonly_toolset, gemini

repositories = GitRepositoryToolset(
    repositories=[
        {
            "name": "submodule-example",
            "url": "https://github.com/githubtraining/example-dependency.git",
            "description": "A tiny project with a JavaScript dependency as a git submodule (js/).",
        },
    ],
    # The agent may look, but not trigger downloads of new commits.
    tool_filter=["list_repositories", "list_files", "search_code", "read_file"],
)

root_agent = Agent(
    name="own_agent",
    model=gemini(),
    description="Answers from one git repository and from BigQuery.",
    instruction="""\
You help a developer of a small web project. You are read-only.
- Questions about the code: explore the repository with list_files, search_code and
  read_file, and cite repository/path:line.
- Questions about shop data: the BigQuery dataset `bigquery-public-data.thelook_ecommerce`.
  Look at the tables with list_table_ids and get_table_info before writing a SELECT.
Answer briefly, in the language of the question.
""",
    tools=[repositories, bigquery_readonly_toolset(max_gb_scanned=1, max_rows=20)],
)
