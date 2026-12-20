"""coordinator: one agent in front of several specialists.

The specialists are attached as tools (AgentTool), not as sub-agents: the coordinator
calls one like a function, gets its answer back and writes the reply itself. With
sub-agents ADK would instead hand the whole conversation over to the specialist, and a
follow-up question on another topic would have to find its way back. One question may
also need two specialists; as tools that is just two calls.
"""

from google.adk.agents import Agent
from google.adk.agents.base_agent import BaseAgent
from google.adk.models import BaseLlm
from google.adk.tools.agent_tool import AgentTool

from .models import gemini

# Answer style for a chat (Slack, a web chat): what the default coordinator uses.
CHAT_STYLE = """\
- Short and direct, the way a colleague answers in chat. Keep the specialist's
  evidence: file paths with line numbers, the figures and how they were computed.
- Plain Markdown: **bold**, `code`, code blocks, simple lists. No tables, no headings.
- Answer in the language the user writes in."""


def coordinator(
    specialists: list[BaseAgent],
    *,
    name: str = "assistant",
    role: str = "a team assistant that people talk to in chat",
    description: str = "",
    style: str = CHAT_STYLE,
    extra_instruction: str = "",
    tools: list | None = None,
    model: BaseLlm | str | None = None,
) -> Agent:
    """Creates an agent that routes each question to the right specialist.

    Args:
        specialists: any ADK agents; their `name` and `description` are what the
            coordinator decides by, so write the descriptions for that reader.
        name: agent name.
        role: completes the sentence "You are ...".
        description: for the case this coordinator itself becomes a specialist of another.
        style: how to phrase answers; CHAT_STYLE by default.
        extra_instruction: team-specific guidance appended to the instruction.
        tools: further tools or toolsets the coordinator may call itself.
        model: defaults to adk_components.gemini().
    """
    if not specialists:
        raise ValueError("A coordinator needs at least one specialist")
    listing = "\n".join(f"- `{agent.name}`: {agent.description}" for agent in specialists)
    instruction = f"""\
You are {role}. You have specialists, which you call as tools:

{listing}

How to work:
1. Decide which specialist the question belongs to and call it with a complete,
   self-contained request: the specialist does not see the conversation, so include
   the details from earlier messages that it needs.
2. If a question needs several specialists, call each and combine the answers.
3. Never answer from your own memory what a specialist is there to find out: the
   specialists are the only source. Greetings and questions about what you can do you
   answer yourself.
4. If a specialist reports that it could not find something, say so; do not fill the
   gap with a guess.
5. A specialist may attach a picture (a chart) to its answer. It reaches the user by
   itself, next to your reply: mention it in a few words, never write a file name and
   never say that you cannot show images.

How to answer:
{style}
"""
    return Agent(
        name=name,
        model=model or gemini(),
        description=description or f"Coordinator for: {', '.join(agent.name for agent in specialists)}.",
        instruction=instruction + (f"\n{extra_instruction}\n" if extra_instruction else ""),
        tools=[*(AgentTool(agent=agent) for agent in specialists), *(tools or [])],
    )
