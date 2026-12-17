"""Repository assistant: answers questions about the code of a set of git repositories.

A composition of two components from `adk_components`: the git knowledge base
(`GitRepositoryToolset`, configured by `repos.json` next to this file) and the ready
agent around it (`repository_expert`). See agent/adk_components/README.md.

ADK looks for a module-level variable called `root_agent`; that is the whole contract.
"""

import os
from pathlib import Path

from adk_components import GitRepositoryToolset, repository_expert

HERE = Path(__file__).parent

# Both can be overridden through the environment, which is how a deployment points
# them somewhere else (the container image sets the cache directory).
repositories = GitRepositoryToolset.from_file(
    os.environ.get("REPO_ASSISTANT_CONFIG", HERE / "repos.json"),
    cache_dir=os.environ.get("REPO_ASSISTANT_CACHE", HERE.parent / ".repo-cache"),
)

root_agent = repository_expert(repositories)
