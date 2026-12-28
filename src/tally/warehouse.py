"""The customer's warehouse: a retailer's orders, generated the same way every time.

The data is synthetic. Its traps are the ones that make two analysts report different revenue:

- test accounts place orders, and cancelled orders keep their rows;
- one order item can have several refunds, so joining refunds to items counts sales twice;
- `ordered_at` is UTC, but the business day is New York's: late orders fall on the next day,
  and at a month end, in the next month;
- the fiscal year starts in February.

Money is in whole cents, so every total can be compared exactly.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Protocol

import duckdb
from sqlglot import exp

SEED = 20251215
REGIONS = ("North", "South", "East", "West")
SEGMENTS = ("Consumer", "Business")
CHANNELS = ("web", "store", "app")
CATEGORIES = {
    "Furniture": (8_000, 90_000),
    "Lighting": (1_500, 20_000),
    "Kitchen": (900, 15_000),
    "Garden": (1_200, 30_000),
}
FIRST = datetime(2024, 1, 1, tzinfo=UTC)
LAST = datetime(2025, 12, 16, tzinfo=UTC)  # exclusive; "today" for the agent is 2025-12-15

SCHEMA = {
    "customers": {
        "customer_id": "INT64", "name": "STRING", "email": "STRING", "region": "STRING",
        "segment": "STRING", "is_test": "BOOL",
    },
    "products": {
        "product_id": "INT64", "product_name": "STRING", "category": "STRING",
        "unit_cost_cents": "INT64",
    },
    "orders": {
        "order_id": "INT64", "customer_id": "INT64", "region": "STRING", "channel": "STRING",
        "status": "STRING", "ordered_at": "TIMESTAMP",
    },
    "order_items": {
        "item_id": "INT64", "order_id": "INT64", "product_id": "INT64", "quantity": "INT64",
        "unit_price_cents": "INT64", "discount_cents": "INT64",
    },
    "refunds": {
        "refund_id": "INT64", "item_id": "INT64", "refunded_at": "TIMESTAMP",
        "amount_cents": "INT64",
    },
}  # fmt: skip
DUCKDB_TYPES = {
    "INT64": "BIGINT", "STRING": "VARCHAR", "BOOL": "BOOLEAN", "TIMESTAMP": "TIMESTAMPTZ",
}  # fmt: skip

Rows = dict[str, list[dict]]


class QueryError(Exception):
    """The warehouse could not run a query."""


class Remote(Protocol):
    """A warehouse that takes BigQuery SQL, such as `tally.bigquery.BigQuery`."""

    def run(self, sql: str) -> tuple[list[str], list[tuple]]: ...


Warehouse = duckdb.DuckDBPyConnection | Remote


def run(con: Warehouse, tree: exp.Expression) -> tuple[list[str], list[tuple]]:
    """Run a parsed query on either warehouse. Returns the column names and the rows."""
    if not isinstance(con, duckdb.DuckDBPyConnection):
        return con.run(tree.sql(dialect="bigquery"))
    try:
        cursor = con.execute(tree.sql(dialect="duckdb"))
        return [c[0] for c in cursor.description], cursor.fetchall()
    except duckdb.Error as e:
        raise QueryError(str(e)) from e


def generate(seed: int = SEED, customers: int = 900, orders: int = 9_000) -> Rows:
    rng = random.Random(seed)
    data: Rows = {t: [] for t in SCHEMA}
    for i in range(1, customers + 1):
        data["customers"].append({
            "customer_id": i, "name": f"Customer {i:04d}", "email": f"customer{i:04d}@example.com",
            "region": rng.choice(REGIONS), "segment": rng.choices(SEGMENTS, (7, 3))[0],
            "is_test": rng.random() < 0.02,
        })  # fmt: skip
    pid = 0
    for category, (low, high) in CATEGORIES.items():
        for n in range(1, 13):
            pid += 1
            price = rng.randrange(low, high, 50)
            data["products"].append({
                "product_id": pid, "product_name": f"{category} item {n:02d}",
                "category": category, "unit_cost_cents": int(price * rng.uniform(0.45, 0.7)),
                "_price": price,
            })  # fmt: skip
    span = int((LAST - FIRST).total_seconds())
    item_id = refund_id = 0
    for oid in range(1, orders + 1):
        c = rng.choice(data["customers"])
        # Sales grow: the larger of two draws in half of the cases leans towards later dates.
        at = max(rng.randrange(span), rng.randrange(span) if rng.random() < 0.5 else 0)
        ordered = FIRST + timedelta(seconds=at)
        status = rng.choices(("complete", "cancelled"), (93, 7))[0]
        data["orders"].append({
            "order_id": oid, "customer_id": c["customer_id"], "region": c["region"],
            "channel": rng.choices(CHANNELS, (5, 3, 2))[0], "status": status,
            "ordered_at": ordered,
        })  # fmt: skip
        for p in rng.sample(data["products"], rng.choices((1, 2, 3, 4), (5, 3, 2, 1))[0]):
            item_id += 1
            qty = rng.choices((1, 2, 3, 6), (70, 18, 8, 4))[0]
            gross = qty * p["_price"]
            discount = gross * rng.choice((0, 0, 0, 5, 10, 20)) // 100
            data["order_items"].append({
                "item_id": item_id, "order_id": oid, "product_id": p["product_id"],
                "quantity": qty, "unit_price_cents": p["_price"], "discount_cents": discount,
            })  # fmt: skip
            if status == "complete" and rng.random() < 0.08:
                left = gross - discount
                for _ in range(rng.choice((1, 1, 2, 3))):  # several partial refunds per item
                    refund_id += 1
                    amount = left // rng.choice((2, 3, 4))
                    left -= amount
                    when = ordered + timedelta(days=rng.randint(2, 40), hours=rng.randint(0, 23))
                    data["refunds"].append({
                        "refund_id": refund_id, "item_id": item_id, "refunded_at": when,
                        "amount_cents": amount,
                    })  # fmt: skip
    for p in data["products"]:
        del p["_price"]
    return data


def connect(rows: Rows | None = None) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB holding the warehouse, with file and network access switched off."""
    rows = rows or generate()
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    for table, columns in SCHEMA.items():
        cols = ", ".join(f"{c} {DUCKDB_TYPES[t]}" for c, t in columns.items())
        con.execute(f"CREATE TABLE {table} ({cols})")
        # One list per column: far faster than a row at a time.
        marks = ", ".join(f"unnest(?::{DUCKDB_TYPES[t]}[])" for t in columns.values())
        con.execute(
            f"INSERT INTO {table} SELECT {marks}", [[r[c] for r in rows[table]] for c in columns]
        )
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con
