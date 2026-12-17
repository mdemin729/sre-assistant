"""One component is already an agent: a BigQuery analyst.

Local:  cd agent && PYTHONPATH=. uv run adk web examples        (choose data_analyst)
Cloud:  scripts/52-deploy-example-agent.sh         (Agent Runtime)
"""

from adk_components import bigquery_analyst

root_agent = bigquery_analyst(
    # A public demo dataset: a fictional online shop.
    "bigquery-public-data.thelook_ecommerce",
    about="an online shop: orders, order items, products, users, events, inventory",
    # Team vocabulary that the table names do not tell.
    extra_instruction='"Revenue" means the sum of order_items.sale_price for items that were not cancelled or returned.',
    max_gb_scanned=1,
)
