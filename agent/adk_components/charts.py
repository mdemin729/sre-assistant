"""chart_maker: a ready agent that draws one chart from data it is given.

It writes Python (matplotlib) and Gemini runs it: "code execution" is a tool built into
the model, the code runs in Google's sandbox, not in this process, so there is no
plotting library to install and nothing the generated code could touch here.

The picture comes back inside the model's response. ADK takes it out and stores it as an
artifact: a named file that belongs to the session (`Runner(artifact_service=...)`). The
text that travels on between agents only says "Saved as artifact: <name>". So whoever
shows the answer to a person (the Slack bot, `adk web`) picks the file up from the
artifact service; see `SlackBot`.

Two consequences worth knowing:
  * A runner WITHOUT an artifact service fails when a chart is produced ("Artifact
    service is not initialized"). `adk web` and `SlackBot` have one.
  * It is an agent of its own, which other agents call as a tool:

        Agent(..., tools=[AgentTool(agent=chart_maker())])

    `bigquery_analyst(charts=True)` does exactly that. One agent with both ordinary
    tools and code execution also worked when tried with the default model
    (docs/FINDINGS.md), but a separate agent keeps each instruction about one job and
    can be reused by any agent, whatever its tools and model.
"""

from google.adk.agents import Agent
from google.adk.code_executors import BuiltInCodeExecutor
from google.adk.models import BaseLlm

from .models import gemini

INSTRUCTION = """\
You draw ONE chart from the data in the request, by running Python code with matplotlib.

Rules:
- Use exactly the data you were given. Never invent, extend or round values. If the
  request has no data, say so and draw nothing.
- Pick the chart type that was asked for; otherwise a line for a time series, bars for
  categories.
- Make it readable: figure size about 10x6, a title, axis labels, rotated tick labels
  when they are long, thousands separators on large numbers, `plt.tight_layout()`.
- Titles and labels in the language of the request.
- End the code with `plt.show()` and do not save the figure to a file: one picture
  per chart. Run the code once; run again only to fix an error.

After the chart is drawn, reply with one sentence that says what it shows. Do not
describe the code.
"""


def chart_maker(
    *,
    name: str = "chart_maker",
    description: str | None = None,
    extra_instruction: str = "",
    model: BaseLlm | str | None = None,
) -> Agent:
    """Creates an agent that turns data into a chart image (a PNG artifact).

    Args:
        name: agent name; also the tool name when another agent calls it.
        description: what the calling agent reads to decide when to call it.
        extra_instruction: house style (colours, fonts, what never to plot).
        model: a Gemini model with code execution; defaults to adk_components.gemini().
    """
    return Agent(
        name=name,
        model=model or gemini(),
        description=description
        or "Draws a chart (bar, line, pie, ...) from data. The request must contain the data itself, "
        "as text, and say what to draw: chart type, title, axis labels. The picture is attached to the answer.",
        instruction=INSTRUCTION + (f"\n{extra_instruction}\n" if extra_instruction else ""),
        code_executor=BuiltInCodeExecutor(),
    )
