"""bigquery_analyst: a ready agent that answers questions from one BigQuery dataset.

Uses ADK's built-in BigQuery toolset, so there is no SQL-running code of our own here.
The component only fixes the safe settings (read-only, a cap on scanned data) and
writes the instruction for the dataset it is given.
"""

import os

import google.auth
from google.adk.agents import Agent
from google.adk.integrations.bigquery import BigQueryCredentialsConfig, BigQueryToolset
from google.adk.integrations.bigquery.config import BigQueryToolConfig, WriteMode
from google.adk.models import BaseLlm
from google.adk.tools.agent_tool import AgentTool

from .charts import chart_maker
from .models import gemini


def bigquery_readonly_toolset(*, max_gb_scanned: float = 2, max_rows: int = 50, compute_project: str | None = None) -> BigQueryToolset:
    """ADK's BigQuery toolset, limited to what a read-only analyst needs.

    Use it directly to give BigQuery access to an agent of your own; `bigquery_analyst`
    below is the same toolset with a ready instruction around it.
    """
    # Application Default Credentials: your own login locally, the service account in
    # the cloud. No keys. The identity needs roles/bigquery.jobUser in the compute
    # project and read access to the data.
    credentials, project = google.auth.default()
    return BigQueryToolset(
        # Only what an analyst needs; the toolset also has forecasting and other tools.
        tool_filter=["list_table_ids", "get_table_info", "execute_sql"],
        credentials_config=BigQueryCredentialsConfig(credentials=credentials),
        bigquery_tool_config=BigQueryToolConfig(
            write_mode=WriteMode.BLOCKED,  # refuses anything but SELECT
            maximum_bytes_billed=int(max_gb_scanned * 1024**3),  # a query that would scan more fails
            max_query_result_rows=max_rows,
            # Queries run (and are billed) in this project; the data may live in another.
            compute_project_id=compute_project or os.environ.get("GOOGLE_CLOUD_PROJECT", project),
        ),
    )


CHARTS_INSTRUCTION = """
Charts:
- When the question asks for a chart, graph, plot, diagram or to "show" a trend or a
  comparison visually, first get the data with `execute_sql`, then call `chart_maker`.
- `chart_maker` sees nothing but your request. Put into it: what to draw (chart type,
  title, axis labels, in the language of the question) and ALL the rows to plot, as
  plain text, exactly as the query returned them.
- The picture reaches the user by itself. In your answer say that the chart is
  attached and what it shows, and still give the key figures. Never write file names.
- If `chart_maker` reports a failure, say that the chart could not be drawn and give
  the figures as text.
"""


def bigquery_analyst(
    dataset: str,
    *,
    about: str = "",
    name: str = "data_analyst",
    description: str | None = None,
    extra_instruction: str = "",
    max_gb_scanned: float = 2,
    max_rows: int = 50,
    compute_project: str | None = None,
    charts: bool = False,
    model: BaseLlm | str | None = None,
) -> Agent:
    """Creates an agent that answers questions with SELECT queries on one dataset.

    Args:
        dataset: "project.dataset", e.g. "bigquery-public-data.thelook_ecommerce".
        about: what the data is, in a few words ("an online shop: orders, products,
            users"). Goes into the instruction and into the description.
        name: agent name; also the tool name when a coordinator calls the agent.
        description: what a coordinator reads to decide whether to call this agent.
        extra_instruction: team-specific guidance (business definitions, preferred tables).
        max_gb_scanned: a query that would scan more data than this fails (cost guard).
        max_rows: at most this many result rows are returned to the model.
        compute_project: project that runs and pays for the queries; default is the
            current project.
        charts: also let it draw charts of query results (adk_components.chart_maker).
            The picture is an artifact of the session, so the runner needs an
            artifact service; `SlackBot` and `adk web` have one. Off by default.
        model: defaults to adk_components.gemini().
    """
    data_project, _, dataset_id = dataset.partition(".")
    if not dataset_id:
        raise ValueError(f"dataset must be 'project.dataset', got '{dataset}'")
    what = f" ({about})" if about else ""
    # Queries run in this project, the data may live in another. The model is told
    # which is which; otherwise it first tries to run the query in the data project.
    job_project = compute_project or os.environ.get("GOOGLE_CLOUD_PROJECT") or google.auth.default()[1]
    instruction = f"""\
You answer questions with data from the BigQuery dataset `{dataset}`{what}.

You are strictly READ-ONLY: SELECT queries only.

How to work:
1. Do not guess table or column names. Call `list_table_ids` (project_id
   "{data_project}", dataset_id "{dataset_id}") and `get_table_info` for the tables
   you need before writing SQL.
2. Run the query with `execute_sql`, passing project_id "{job_project}" (queries run
   in that project; "{data_project}" appears only inside table names). Always write
   full table names: `{dataset}.<table>`. Aggregate in SQL and keep results small
   (LIMIT 20).
3. If a query fails, read the error, fix the SQL and try again.

How to answer:
- The number or the short table first, then one line on how it was computed (which
  table, which filter, which period).
- Do not invent numbers: every figure must come from a query result.
- Answer in the language of the question.
"""
    tools = [bigquery_readonly_toolset(max_gb_scanned=max_gb_scanned, max_rows=max_rows, compute_project=compute_project)]
    if charts:
        # An agent called as a tool (see charts.py).
        tools.append(AgentTool(agent=chart_maker(model=model)))
        instruction += CHARTS_INSTRUCTION
    return Agent(
        name=name,
        model=model or gemini(),
        description=description
        or f"Answers questions with numbers from the BigQuery dataset {dataset}{what}. Use it for anything that needs data, counts or statistics.",
        instruction=instruction + (f"\n{extra_instruction}\n" if extra_instruction else ""),
        tools=tools,
    )
