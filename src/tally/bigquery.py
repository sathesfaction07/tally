"""The same warehouse in BigQuery, for a project in the free sandbox (no billing account).

    python -m tally.bigquery load --project <id>     # copy the generated data into it

The sandbox refuses INSERT and streaming, so the data goes in as load jobs, which are free. Its
tables disappear after 60 days; load them again. Each query may read at most `MAX_BYTES`: a
mistake then fails instead of using up the month's free allowance.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor

from google.api_core.exceptions import GoogleAPIError
from google.cloud import bigquery

from tally.warehouse import SCHEMA, QueryError, Rows, generate

DATASET = "tally"
LOCATION = "asia-south1"
MAX_BYTES = 200 * 1024 * 1024  # BigQuery counts at least 10 MB for every table a query reads


class BigQuery:
    def __init__(self, project: str, dataset: str = DATASET, location: str = LOCATION) -> None:
        self.client = bigquery.Client(project=project, location=location)
        self.dataset = bigquery.Dataset(f"{project}.{dataset}")
        self.dataset.location = location

    def run(self, sql: str) -> tuple[list[str], list[tuple]]:
        config = bigquery.QueryJobConfig(
            default_dataset=self.dataset.reference, maximum_bytes_billed=MAX_BYTES
        )
        try:
            result = self.client.query(sql, job_config=config).result()
            return [f.name for f in result.schema], [tuple(r.values()) for r in result]
        except GoogleAPIError as e:
            raise QueryError(str(e)) from e

    def load(self, rows: Rows) -> dict[str, int]:
        """Replace every table. Returns the number of rows BigQuery holds in each."""
        self.client.create_dataset(self.dataset, exists_ok=True)

        def one(table: str) -> int:
            columns = SCHEMA[table]
            config = bigquery.LoadJobConfig(
                schema=[bigquery.SchemaField(c, t) for c, t in columns.items()],
                write_disposition="WRITE_TRUNCATE",
            )
            data = [
                {c: r[c].isoformat() if t == "TIMESTAMP" else r[c] for c, t in columns.items()}
                for r in rows[table]
            ]
            to = self.dataset.table(table)
            self.client.load_table_from_json(data, to, job_config=config).result()
            return self.client.get_table(to).num_rows

        with ThreadPoolExecutor(len(SCHEMA)) as pool:
            return dict(zip(SCHEMA, pool.map(one, SCHEMA), strict=True))


def main() -> None:
    ap = argparse.ArgumentParser(description="Copy the generated warehouse into BigQuery.")
    ap.add_argument("command", choices=["load"])
    ap.add_argument("--project", required=True)
    args = ap.parse_args()
    for table, count in BigQuery(args.project).load(generate()).items():
        print(f"{table:<12} {count:>7,} rows")


if __name__ == "__main__":
    main()
