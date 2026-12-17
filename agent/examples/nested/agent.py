"""A coordinator of coordinators.

A coordinator is an agent, so it can be a specialist of another one. Its `description`
is then what the upper coordinator routes by.

    company_assistant
      |- engineering            - a coordinator
      |    |- frontend_expert
      |    |- platform_expert
      |- data_analyst

Every level adds a model call to each answer.

    cd agent && PYTHONPATH=. uv run adk web examples        (choose nested)
"""

from adk_components import GitRepositoryToolset, bigquery_analyst, coordinator, repository_expert

frontend = GitRepositoryToolset(
    repositories=[
        {
            "name": "submodule-example",
            "url": "https://github.com/githubtraining/example-dependency.git",
            "description": "The web front end, with a JavaScript dependency as a git submodule (js/).",
        },
    ],
)
platform = GitRepositoryToolset(
    repositories=[
        {
            "name": "adk-python",
            "url": "https://github.com/google/adk-python.git",
            "description": "Google Agent Development Kit for Python: the framework our agents are built on.",
        },
    ],
)

engineering = coordinator(
    name="engineering",
    description="Everything about our code: the web front end and the agent framework.",
    specialists=[
        repository_expert(frontend, name="frontend_expert"),
        repository_expert(platform, name="platform_expert"),
    ],
)

root_agent = coordinator(
    name="company_assistant",
    specialists=[
        engineering,
        bigquery_analyst("bigquery-public-data.thelook_ecommerce", about="an online shop: orders, products, users"),
    ],
)
