"""The semantic layer: a question becomes a metric, a period and filters, and code writes the SQL.

The model never writes a formula, a join or a date boundary. It chooses names from
`config/metrics.yaml`; this module checks them and compiles one query. Refunds are added up
per item before they are joined, so an item with three refunds is still sold once.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from difflib import get_close_matches
from functools import cache

import yaml

from tally.access import CONFIG, RefusedError, User, secure, to_bigquery
from tally.periods import Period, UnknownPeriodError, resolve
from tally.warehouse import Warehouse, run

COMPANY_TIMEZONE = "America/New_York"
MAX_LIMIT = 100

SALES = """WITH refunds_per_item AS (
  SELECT item_id, SUM(amount_cents) AS refunded_cents FROM refunds GROUP BY item_id
), sales AS (
  SELECT
    i.item_id, o.order_id, o.customer_id, o.region, o.channel, c.segment,
    p.category, p.product_name, i.quantity,
    DATE(o.ordered_at, '{tz}') AS order_date,
    i.quantity * i.unit_price_cents AS gross_cents,
    i.discount_cents,
    COALESCE(r.refunded_cents, 0) AS refunded_cents{cost}
  FROM order_items AS i
  JOIN orders AS o ON o.order_id = i.order_id
  JOIN customers AS c ON c.customer_id = o.customer_id
  JOIN products AS p ON p.product_id = i.product_id
  LEFT JOIN refunds_per_item AS r ON r.item_id = i.item_id
  WHERE o.status = 'complete' AND NOT c.is_test
)"""
COST = ",\n    i.quantity * p.unit_cost_cents AS cost_cents"


class UnclearError(Exception):
    """The request does not name one known thing. The message lists the choices."""


@cache
def layer() -> dict:
    return yaml.safe_load((CONFIG / "metrics.yaml").read_text("utf-8"))


@dataclass
class Answer:
    metric: str
    description: str
    unit: str
    period: Period
    scope: str  # whose data this covers, so a partial view is never read as the whole company
    rows: list[dict]
    sql: str
    notes: list[str] = field(default_factory=list)


def metric_name(asked: str) -> str:
    cfg, name = layer(), str(asked).strip().lower().replace(" ", "_")
    if name in cfg["metrics"]:
        return name
    words = name.replace("_", " ")
    for m, spec in cfg["metrics"].items():
        if words in (spec.get("synonyms") or []):
            return m
    if words in cfg["ambiguous"]:
        raise UnclearError(f"{words!r} could mean: {', '.join(cfg['ambiguous'][words])}")
    raise UnclearError(f"no metric {asked!r}; metrics are {', '.join(cfg['metrics'])}")


def _literal(v: str) -> str:
    return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"


def compile_sql(
    metric: str,
    period: Period,
    by: tuple[str, ...] = (),
    filters: dict[str, list[str]] | None = None,
    order: str = "",
    limit: int = MAX_LIMIT,
) -> str:
    cfg = layer()
    spec, dims = cfg["metrics"][metric], cfg["dimensions"]
    where = [f"order_date BETWEEN DATE '{period.start}' AND DATE '{period.end}'"]
    for name, values in (filters or {}).items():
        listed = ", ".join(_literal(v) for v in values)
        where.append(f"{dims[name]['sql']} IN ({listed})")
    select = [f"{dims[d]['sql']} AS `{d}`" for d in by] + [f"{spec['sql']} AS `value`"]
    sql = SALES.format(tz=COMPANY_TIMEZONE, cost=COST if spec.get("needs") else "")
    sql += f"\nSELECT {', '.join(select)}\nFROM sales\nWHERE {' AND '.join(where)}"
    if by:
        positions = [str(i + 1) for i in range(len(by))]
        sql += f"\nGROUP BY {', '.join(positions)}"
        first = {"highest": ["`value` DESC"], "lowest": ["`value`"]}.get(order, [])
        sql += f"\nORDER BY {', '.join(first + positions)}\nLIMIT {limit}"
    return sql


def check_request(by, filters, order, limit, user: User) -> dict[str, list[str]]:
    dims = layer()["dimensions"]
    for d in [*by, *filters]:
        if d not in dims:
            raise UnclearError(f"no dimension {d!r}; dimensions are {', '.join(dims)}")
    if len(set(by)) != len(by):
        raise UnclearError("the same dimension is named twice")
    if order not in ("", "highest", "lowest"):
        raise UnclearError("order must be highest, lowest or empty")
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise UnclearError(f"limit must be between 1 and {MAX_LIMIT}")
    clean = {}
    for d, values in filters.items():
        values = [values] if isinstance(values, str) else list(values)
        known = {v.lower(): v for v in dims[d].get("values", [])}
        if not values:
            raise UnclearError(f"no value given for {d}")
        if known and (bad := [v for v in values if v.lower() not in known]):
            raise UnclearError(f"no {d} {bad[0]!r}; values are {', '.join(known.values())}")
        if (form := dims[d].get("form")) and not all(re.fullmatch(form, v) for v in values):
            raise UnclearError(f"a {d} is written like {dims[d]['example']}")
        clean[d] = [known.get(v.lower(), v) for v in values]
    if denied := set(clean.get("region", [])) - set(user.regions):
        # An empty result would read as "no sales there".
        raise RefusedError(f"you do not have access to the region {', '.join(sorted(denied))}")
    return clean


def product_names(con: Warehouse, user: User, asked: list[str]) -> list[str]:
    """The names as the catalogue has them. An unknown one would find nothing, and the answer
    would read as "none sold"."""
    _, rows = run(con, secure("SELECT product_name FROM products", user))
    known = {r[0].lower(): r[0] for r in rows}
    if bad := [v for v in asked if v.strip().lower() not in known]:
        near = get_close_matches(bad[0].lower(), known, n=3)
        hint = f"; did you mean {', '.join(known[n] for n in near)}?" if near else ""
        raise UnclearError(f"no product {bad[0]!r}{hint}")
    return [known[v.strip().lower()] for v in asked]


def query(
    con: Warehouse,
    user: User,
    metric: str,
    period: str,
    by: list[str] | tuple[str, ...] = (),
    filters: dict[str, list[str]] | None = None,
    order: str = "",
    limit: int = MAX_LIMIT,
    today: date | None = None,
) -> Answer:
    """Answer one question. Raises UnclearError or RefusedError instead of guessing."""
    by = [by] if isinstance(by, str) else list(by or [])
    name = metric_name(metric)
    spec = layer()["metrics"][name]
    if hidden := set(spec.get("needs") or []) & user.hidden:
        raise RefusedError(f"{name} uses data you do not have access to ({len(hidden)} column)")
    try:
        when = resolve(period, today) if today else resolve(period)
    except UnknownPeriodError as e:
        raise UnclearError(str(e)) from e
    first: date = layer()["data_from"]
    if when.end < first or when.start > when.today:
        held = f"the warehouse holds orders from {first} to {when.today}"
        raise UnclearError(f"{when.start} to {when.end} is outside that: {held}")
    clean = check_request(by, filters or {}, order, limit, user)
    if "product" in clean:
        clean["product"] = product_names(con, user, clean["product"])
    # One more than will be shown, to know whether anything was left out.
    tree = secure(compile_sql(name, when, tuple(by), clean, order, limit + 1), user)
    columns, found = run(con, tree)
    more, found = len(found) > limit, found[:limit]
    rows = [dict(zip(columns, r, strict=True)) for r in found]
    seen = clean.get("region") or list(user.regions)
    scope = "all regions" if set(seen) == {"North", "South", "East", "West"} else ", ".join(seen)
    notes = []
    if scope != "all regions":
        notes.append(f"covers only {scope}, not the whole company")
    if when.partial:
        notes.append(f"the period is not over: it runs to {when.end}")
    if when.start < first:
        notes.append(f"the data starts on {first}, so the days before it are missing")
    if more and (limit == MAX_LIMIT or not order):
        notes.append(f"only the first {limit} lines; there are more")
    if by and order == "lowest":
        notes.append("those with no sales at all are not in the list")
    return Answer(
        name, spec["description"], spec["unit"], when, scope, rows, to_bigquery(tree), notes
    )
