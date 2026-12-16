"""BigQuery schema node (tables of a dataset, columns of a table) without key files.

See bigquery_query.py for why this is a separate, self-contained file.
"""

import os

import google.auth
from google.cloud import bigquery
from lfx.custom import Component
from lfx.io import MessageTextInput, Output
from lfx.schema.data import Data

_READONLY_SCOPE = ["https://www.googleapis.com/auth/bigquery.readonly", "https://www.googleapis.com/auth/cloud-platform"]


def _client(project: str | None) -> bigquery.Client:
    credentials, default_project = google.auth.default(scopes=_READONLY_SCOPE)
    # The billing project: who pays for the query. Public datasets live elsewhere.
    project = (project or "").strip() or os.environ.get("GOOGLE_CLOUD_PROJECT") or default_project
    return bigquery.Client(project=project, credentials=credentials)


class BigQueryDescribe(Component):
    display_name = "BigQuery: Describe (ADC)"
    description = (
        "List the tables of a dataset, or the columns of a table, so that an agent can write correct SQL. "
        "Uses Application Default Credentials."
    )
    name = "BigQueryDescribeADC"
    icon = "Google"

    inputs = [
        MessageTextInput(
            name="target",
            display_name="Dataset or Table",
            info="`project.dataset` to list tables, or `project.dataset.table` to get its columns.",
            required=True,
            tool_mode=True,
        ),
    ]

    outputs = [Output(display_name="Description", name="description_out", method="describe")]

    def describe(self) -> Data:
        target = str(self.target).strip().strip("`")
        parts = target.split(".")
        client = _client(None)
        if len(parts) == 2:  # noqa: PLR2004
            tables = [t.table_id for t in client.list_tables(target, max_results=200)]
            return Data(data={"dataset": target, "tables": tables})
        if len(parts) == 3:  # noqa: PLR2004
            table = client.get_table(target)
            columns = [{"name": f.name, "type": f.field_type, "mode": f.mode, "description": f.description or ""} for f in table.schema]
            partition = table.time_partitioning.field if table.time_partitioning else None
            return Data(data={"table": target, "rows": table.num_rows, "partitioned_by": partition, "columns": columns})
        msg = "Expected `project.dataset` or `project.dataset.table`."
        raise ValueError(msg)
