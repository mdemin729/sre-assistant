"""BigQuery query node without key files.

Langflow's built-in BigQuery node only accepts an uploaded service account JSON key.
This node uses Application Default Credentials instead: locally the gcloud ADC file,
on Cloud Run the service account attached to the service.

A Langflow component is a class with declared `inputs` and `outputs`; each output names
the method that produces it. An input marked `tool_mode=True` becomes an argument the
LLM fills in when the node is switched to "Tool Mode" and wired to an Agent.

Langflow evaluates the code of a node as one standalone module and takes the first
component class it finds, so every node lives in its own file and the small helper is
repeated instead of imported.
"""

import os

import google.auth
from google.cloud import bigquery
from lfx.custom import Component
from lfx.io import IntInput, MessageTextInput, Output
from lfx.schema.dataframe import DataFrame

_READONLY_SCOPE = ["https://www.googleapis.com/auth/bigquery.readonly", "https://www.googleapis.com/auth/cloud-platform"]


def _client(project: str | None) -> bigquery.Client:
    credentials, default_project = google.auth.default(scopes=_READONLY_SCOPE)
    # The billing project: who pays for the query. Public datasets live elsewhere.
    project = (project or "").strip() or os.environ.get("GOOGLE_CLOUD_PROJECT") or default_project
    return bigquery.Client(project=project, credentials=credentials)


class BigQueryReadOnlyQuery(Component):
    display_name = "BigQuery: Run Query (ADC)"
    description = "Run a read-only SQL query on BigQuery using Application Default Credentials. No key file."
    name = "BigQueryReadOnlyQueryADC"
    icon = "Google"

    inputs = [
        MessageTextInput(
            name="query",
            display_name="SQL Query",
            info="GoogleSQL SELECT statement. Use fully qualified table names: `project.dataset.table`.",
            required=True,
            tool_mode=True,
        ),
        MessageTextInput(
            name="project",
            display_name="Billing Project",
            info="Project that pays for the query. Empty: the GOOGLE_CLOUD_PROJECT of the server.",
            advanced=True,
        ),
        IntInput(
            name="max_rows",
            display_name="Max Rows",
            info="Rows returned to the flow.",
            value=100,
            advanced=True,
        ),
        IntInput(
            name="max_gb_billed",
            display_name="Max GB Scanned",
            info="The query is refused if it would scan more than this (cost guard).",
            value=2,
            advanced=True,
        ),
    ]

    outputs = [Output(display_name="Rows", name="rows", method="run_query")]

    def run_query(self) -> DataFrame:
        sql = str(self.query).strip().removeprefix("```sql").removeprefix("```").removesuffix("```").strip()
        if not sql:
            msg = "The SQL query is empty."
            raise ValueError(msg)
        client = _client(self.project)

        # A dry run costs nothing and tells us the statement type and the bytes it would scan.
        dry = client.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False))
        if dry.statement_type != "SELECT":
            msg = f"Only SELECT statements are allowed, got {dry.statement_type}."
            raise ValueError(msg)
        limit_bytes = int(self.max_gb_billed) * 1024**3
        if dry.total_bytes_processed > limit_bytes:
            msg = (
                f"The query would scan {dry.total_bytes_processed / 1024**3:.1f} GB, above the limit of "
                f"{self.max_gb_billed} GB. Select fewer columns or filter on the partition column."
            )
            raise ValueError(msg)

        job = client.query(sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=limit_bytes))
        rows = [dict(row) for row in job.result(max_results=int(self.max_rows))]
        self.status = f"{len(rows)} rows, {dry.total_bytes_processed / 1024**2:.0f} MB scanned"
        # Dates, decimals and nested values are turned into text so that any node can consume them.
        return DataFrame([{k: (v if isinstance(v, (int, float, str, bool, type(None))) else str(v)) for k, v in r.items()} for r in rows])
