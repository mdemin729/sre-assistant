"""Several experts of the same kind, a tool of your own, and a coordinator.

    coordinator "engineering_desk"
      |- frontend_expert   - repository_expert over the web project
      |- platform_expert   - repository_expert over the ADK sources
      |- data_analyst      - bigquery_analyst
      |- who_is_on_call    - a plain Python function

Each expert gets its own knowledge base and its own description: the coordinator
routes by the descriptions, so they say what each one is for.

    cd agent && PYTHONPATH=. uv run adk web examples        (choose two_teams)
"""

from datetime import date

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
    # A private host would get a connection here; it names a secret in Secret Manager:
    # connections=[GitHostConnection("gitlab.com", token=Secret("gitlab-read-token"))],
)


def who_is_on_call(team: str) -> dict:
    """Returns who is on call today for a team.

    Args:
        team: "frontend" or "platform".
    """
    # A stand-in for a call to your scheduling system.
    rota = {"frontend": ["Ada", "Linus"], "platform": ["Grace", "Dennis"]}
    people = rota.get(team.lower())
    if not people:
        return {"status": "error", "error_message": f"Unknown team '{team}'. Known teams: {', '.join(rota)}"}
    return {"status": "success", "team": team, "on_call": people[date.today().toordinal() % len(people)]}


root_agent = coordinator(
    name="engineering_desk",
    role="the help desk of an engineering department",
    specialists=[
        repository_expert(
            frontend,
            name="frontend_expert",
            description="Knows the code of the web front end (repository submodule-example). Use it for questions about the site's HTML, CSS and JavaScript.",
        ),
        repository_expert(
            platform,
            name="platform_expert",
            description="Knows the source code of Google ADK (repository adk-python). Use it for questions about how the agent framework works.",
            extra_instruction="Prefer the code under src/ over tests and samples when they disagree.",
        ),
        bigquery_analyst(
            "bigquery-public-data.thelook_ecommerce",
            about="an online shop: orders, order items, products, users",
        ),
    ],
    # The coordinator's own tools, next to the specialists.
    tools=[who_is_on_call],
    extra_instruction="For questions about who is on call, use who_is_on_call; if the team is not named, ask which one.",
)
