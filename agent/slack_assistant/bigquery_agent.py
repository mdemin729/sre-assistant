"""Data analyst: answers questions from a BigQuery dataset.

Uses ADK's built-in BigQuery toolset, so there is no SQL-running code of our own here.
The toolset is created read-only and with a cap on how much data one query may scan.
"""

import os

import google.auth
from google.adk.agents import Agent
from google.adk.integrations.bigquery import BigQueryCredentialsConfig, BigQueryToolset
from google.adk.integrations.bigquery.config import BigQueryToolConfig, WriteMode
from google.adk.models import Gemini

MODEL = Gemini(
    model="gemini-3.5-flash-lite",
    client_kwargs={"enterprise": True, "location": "global"},
)

# A public demo dataset: a fictional online shop (orders, products, users, events).
DATASET = os.environ.get("BIGQUERY_DATASET", "bigquery-public-data.thelook_ecommerce")
DATA_PROJECT, DATASET_ID = DATASET.split(".")

INSTRUCTION = f"""\
You answer questions with data from the BigQuery dataset `{DATASET}` (an online shop:
orders, order items, products, users, events, inventory).

You are strictly READ-ONLY: SELECT queries only.

How to work:
1. Do not guess table or column names. Call `list_table_ids` (project_id
   "{DATA_PROJECT}", dataset_id "{DATASET_ID}") and `get_table_info` for the tables
   you need before writing SQL.
2. Run the query with `execute_sql`. Always write full table names:
   `{DATASET}.<table>`. Aggregate in SQL and keep results small (LIMIT 20).
3. If a query fails, read the error, fix the SQL and try again.

How to answer:
- The number or the short table first, then one line on how it was computed (which
  table, which filter, which period).
- Do not invent numbers: every figure must come from a query result.
- Answer in the language of the question.
"""


def build_agent() -> Agent:
    # Application Default Credentials: your own login locally, the service account in
    # the cloud. No keys.
    credentials, project = google.auth.default()
    toolset = BigQueryToolset(
        # Only what an analyst needs; the toolset also has forecasting and other tools.
        tool_filter=["list_table_ids", "get_table_info", "execute_sql"],
        credentials_config=BigQueryCredentialsConfig(credentials=credentials),
        bigquery_tool_config=BigQueryToolConfig(
            write_mode=WriteMode.BLOCKED,  # refuses anything but SELECT
            maximum_bytes_billed=2 * 1024**3,  # a query that would scan more than 2 GB fails
            max_query_result_rows=50,
            # Queries run (and are billed) in our project; the data lives in a public one.
            compute_project_id=os.environ.get("GOOGLE_CLOUD_PROJECT", project),
        ),
    )
    return Agent(
        name="data_analyst",
        model=MODEL,
        description=(
            f"Answers questions with numbers from the BigQuery dataset {DATASET} (online shop: "
            "orders, revenue, products, users). Use it for anything that needs data, counts or statistics."
        ),
        instruction=INSTRUCTION,
        tools=[toolset],
    )
