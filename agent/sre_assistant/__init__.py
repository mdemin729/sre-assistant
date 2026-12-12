# ADK discovers an agent by importing the package and looking for `agent.root_agent`.
# This import is the convention that makes that work (think of it as the "main class").
from . import agent
