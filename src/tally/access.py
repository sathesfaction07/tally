"""Row and column permissions, and the checks every query passes before it runs.

`secure` takes BigQuery SQL from anywhere (the semantic layer's compiler, or a model writing
SQL itself) and returns SQL that cannot return what the user may not see:

- it must be one SELECT over the warehouse's own tables, using functions on an allow list;
- each table is replaced by a subquery holding only the rows of the user's regions and only
  the columns the user may read. A restricted column is not filtered from the answer: for the
  query it does not exist, so `SELECT *`, aliases and nested queries cannot bring it back.

An unknown user has no access at all.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import sqlglot
import yaml
from sqlglot import exp
from sqlglot.errors import SqlglotError

from tally.warehouse import REGIONS, SCHEMA

CONFIG = Path(__file__).resolve().parents[2] / "config"
MAX_ROWS = 1_000

FUNCTIONS = (
    exp.Abs, exp.And, exp.Avg, exp.Case, exp.Cast, exp.Ceil, exp.Coalesce, exp.Concat, exp.Count,
    exp.CountIf, exp.CurrentDate, exp.Date, exp.DateAdd, exp.DateDiff, exp.DateSub, exp.DateTrunc,
    exp.DenseRank, exp.Extract, exp.Floor, exp.If, exp.Lag, exp.Lead, exp.Lower, exp.Max, exp.Min,
    exp.Nullif, exp.Or, exp.Rank, exp.Round, exp.RowNumber, exp.SafeDivide, exp.Sum,
    exp.TimeToStr, exp.Timestamp, exp.TimestampTrunc, exp.TryCast, exp.TsOrDsToDate, exp.Upper,
)  # fmt: skip
FORBIDDEN_NODES = (
    exp.Unnest, exp.Lateral, exp.Parameter, exp.SessionParameter, exp.Placeholder, exp.Into,
    exp.TableSample, exp.Version, exp.Lock, exp.Command, exp.DDL, exp.DML,
)  # fmt: skip


class RefusedError(Exception):
    """The query was not run. The message says why, without describing hidden data."""


@dataclass(frozen=True)
class User:
    name: str
    role: str
    regions: tuple[str, ...]
    hidden: frozenset[str]  # "table.column"

    @property
    def sees_all_regions(self) -> bool:
        return set(self.regions) == set(REGIONS)


def load_user(name: str, path: Path = CONFIG / "access.yaml") -> User:
    cfg = yaml.safe_load(path.read_text("utf-8"))
    u = cfg["users"].get(name)
    if u is None:
        raise RefusedError("unknown user: no access")
    role = cfg["roles"][u["role"]] or {}
    regions = u.get("regions", role.get("regions", []))
    regions = REGIONS if regions == "all" else tuple(regions)
    if not regions or not set(regions) <= set(REGIONS):
        raise RefusedError(f"{name} has no valid regions")
    granted = set(role.get("columns", []))
    return User(name, u["role"], regions, frozenset(set(cfg["restricted_columns"]) - granted))


def _visible(table: str, user: User) -> exp.Subquery:
    columns = [c for c in SCHEMA[table] if f"{table}.{c}" not in user.hidden]
    sql = f"SELECT {', '.join(columns)} FROM {table}"
    if not user.sees_all_regions:
        regions = ", ".join(exp.Literal.string(r).sql("bigquery") for r in user.regions)
        orders = f"SELECT order_id FROM orders WHERE region IN ({regions})"
        items = f"SELECT item_id FROM order_items WHERE order_id IN ({orders})"
        sql += {
            "customers": f" WHERE region IN ({regions})",
            "orders": f" WHERE region IN ({regions})",
            "order_items": f" WHERE order_id IN ({orders})",
            "refunds": f" WHERE item_id IN ({items})",
            "products": "",  # the catalogue belongs to no region
        }[table]
    return sqlglot.parse_one(sql, dialect="bigquery").subquery()


def secure(sql: str, user: User) -> exp.Expression:
    """Check `sql` and limit it to what `user` may see. Raises RefusedError."""
    try:
        statements = sqlglot.parse(sql, dialect="bigquery")
    except SqlglotError as e:
        raise RefusedError(f"not valid SQL: {str(e)[:200]}") from e
    if len(statements) != 1 or not isinstance(statements[0], exp.Select | exp.SetOperation):
        raise RefusedError("only a single SELECT statement can run")
    tree = statements[0]

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise RefusedError(f"{type(node).__name__.upper()} is not allowed in a query")
        if isinstance(node, exp.Func) and not isinstance(node, FUNCTIONS):
            name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
            raise RefusedError(f"the function {name} is not allowed")

    # Databases ignore the case of these names. `WITH ORDERS AS (...)` would take the place of
    # `orders` inside the subqueries below, which decide what the user may see.
    ctes = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    if ctes & set(SCHEMA):
        raise RefusedError("a WITH name may not be the name of a warehouse table")
    tables = []
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier) or t.args.get("db") or t.args.get("catalog"):
            raise RefusedError("only the warehouse's own tables can be read, by their short names")
        if t.name in SCHEMA:
            extra = [k for k, v in t.args.items() if v and k not in ("this", "alias")]
            if extra:
                raise RefusedError(f"not allowed on a table: {', '.join(extra)}")
            tables.append(t)
        elif t.name.lower() not in ctes:
            raise RefusedError(f"unknown table {t.name}; tables are {', '.join(SCHEMA)}")

    # A clear message. The protection is below: the column is absent from the subquery.
    hidden = {h.split(".")[1] for h in user.hidden if h.split(".")[0] in {t.name for t in tables}}
    visible = {c for t in tables for c in SCHEMA[t.name] if f"{t.name}.{c}" not in user.hidden}
    asked = {c.name.lower() for c in tree.find_all(exp.Column)} & (hidden - visible)
    if asked:
        raise RefusedError(f"you do not have access to: {', '.join(sorted(asked))}")

    for t in tables:
        sub = _visible(t.name, user)
        sub.set("alias", exp.TableAlias(this=exp.to_identifier(t.alias_or_name)))
        t.replace(sub)

    limit = tree.args.get("limit")
    value = limit.expression if isinstance(limit, exp.Limit) else None
    if not (isinstance(value, exp.Literal) and value.is_int and int(value.this) <= MAX_ROWS):
        tree = tree.limit(MAX_ROWS)
    return tree


def to_bigquery(tree: exp.Expression) -> str:
    return tree.sql(dialect="bigquery")
