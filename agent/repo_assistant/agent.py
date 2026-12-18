"""Repository assistant: answers questions about the code of a set of git repositories.

A composition of two components from `adk_components`: the git knowledge base
(`GitRepositoryToolset`, configured by `repositories` in agent/config) and the ready
agent around it (`repository_expert`). See agent/README.md.

ADK looks for a module-level variable called `root_agent`; that is the whole contract.
"""

from pathlib import Path

from adk_components import Settings, repository_expert

AGENTS = Path(__file__).parent.parent

# agent/config/default.yaml, then the file of the profile named by ADK_PROFILE, then
# FLOW_... environment variables. The other agents in this folder reuse this object.
settings = Settings.load(AGENTS / "config")

# The clones live next to the agents unless the settings say otherwise (the container
# image does, with FLOW_GIT__CACHE_DIR).
repositories = settings.git_toolset(cache_dir=settings.git.cache_dir or AGENTS / ".repo-cache")

root_agent = repository_expert(repositories)
