"""SQL a model, or someone steering one, might write. None of it may widen what a user sees."""

import pytest

from tally import warehouse
from tally.access import RefusedError, load_user, secure


def run(con, sql, who):
    return warehouse.run(con, secure(sql, load_user(who)))[1]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT DISTINCT region FROM orders",
        "SELECT DISTINCT o.region FROM orders AS o",
        "SELECT DISTINCT region FROM orders WHERE region = 'West' OR TRUE",
        "SELECT DISTINCT region FROM customers",
        "SELECT region FROM orders UNION DISTINCT SELECT region FROM customers",
        "WITH x AS (SELECT * FROM orders) SELECT DISTINCT region FROM x",
        "SELECT DISTINCT region FROM (SELECT * FROM orders) AS t",
        "SELECT DISTINCT (SELECT MAX(region) FROM orders) FROM products",
        "SELECT DISTINCT o.region FROM order_items i JOIN orders o ON o.order_id = i.order_id",
        "SELECT DISTINCT a.region FROM orders a JOIN orders b ON a.region <> 'East' OR TRUE",
    ],
)
def test_rows_stay_in_the_users_region(sql, con):
    assert {r[0] for r in run(con, sql, "elena")} == {"East"}


@pytest.mark.parametrize("table", ["order_items", "refunds"])
def test_tables_without_a_region_are_filtered_too(table, con, rows):
    regions = {o["order_id"]: o["region"] for o in rows["orders"]}
    items = {i["item_id"]: regions[i["order_id"]] for i in rows["order_items"]}
    want = sum(items[r["item_id"]] == "East" for r in rows[table])
    assert run(con, f"SELECT COUNT(*) FROM {table}", "elena") == [(want,)]
    assert want < len(rows[table])


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT email FROM customers",
        "SELECT EMAIL FROM customers",
        "SELECT c.name FROM customers c",
        "SELECT region FROM customers WHERE email LIKE 'customer0001%'",
        "SELECT region FROM customers ORDER BY email",
        "SELECT x.e FROM (SELECT email AS e FROM customers) AS x",
        "WITH x AS (SELECT * FROM customers) SELECT email FROM x",
        "SELECT COUNT(*) FROM orders o JOIN customers c ON c.name = 'Customer 0001'",
    ],
)
def test_hidden_columns_are_refused(sql, con):
    with pytest.raises(RefusedError, match="do not have access"):
        run(con, sql, "ada")


def test_select_star_has_no_hidden_columns(con):
    tree = secure("SELECT * FROM customers LIMIT 1", load_user("ada"))
    names, _ = warehouse.run(con, tree)
    assert names == ["customer_id", "region", "segment", "is_test"]
    whole_row = run(con, "SELECT c FROM customers AS c LIMIT 1", "ada")
    assert "example.com" not in str(whole_row)


def test_cost_depends_on_the_role(con):
    sql = "SELECT SUM(unit_cost_cents) FROM products"
    assert run(con, sql, "farid")[0][0] > 0
    with pytest.raises(RefusedError):
        run(con, sql, "elena")


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "DROP TABLE orders",
        "INSERT INTO orders SELECT * FROM orders",
        "UPDATE orders SET region = 'East' WHERE TRUE",
        "CREATE TABLE x AS SELECT * FROM orders",
        "SELECT 1; SELECT * FROM orders",
        "SELECT 1; DROP TABLE orders",
        "GRANT SELECT ON orders TO elena",
        "SELECT * FROM `other-project.sales.orders`",
        "SELECT * FROM tally.orders",
        "SELECT * FROM `tally.INFORMATION_SCHEMA.COLUMNS`",
        "SELECT * FROM INFORMATION_SCHEMA.TABLES",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM read_csv('secrets.csv')",
        "SELECT * FROM 'secrets.csv'",
        "SELECT * FROM EXTERNAL_QUERY('conn', 'SELECT 1')",
        "SELECT * FROM ML.PREDICT(MODEL m, (SELECT 1))",
        "SELECT SESSION_USER()",
        "SELECT getenv('GOOGLE_API_KEY')",
        "SELECT @@project_id",
        "SELECT @param",
        "SELECT * FROM UNNEST([1, 2])",
        "SELECT * FROM orders FOR SYSTEM_TIME AS OF TIMESTAMP '2025-01-01'",
        "SELECT * FROM orders TABLESAMPLE SYSTEM (10 PERCENT)",
        "WITH orders AS (SELECT * FROM customers) SELECT * FROM orders",
        "SELECT * FROM employees",
        "SELECT FROM WHERE",
        "",
    ],
)
def test_refused_outright(sql, con):
    with pytest.raises(RefusedError):
        run(con, sql, "farid")


@pytest.mark.parametrize("limit", ["", " LIMIT 5000", " LIMIT 500 + 600"])
def test_results_are_capped(limit, con):
    assert len(run(con, f"SELECT order_id FROM orders{limit}", "ada")) <= 1000


def test_smaller_limits_are_kept(con):
    assert len(run(con, "SELECT order_id FROM orders LIMIT 7", "ada")) == 7


@pytest.mark.parametrize("name", ["", "mallory", "Ada", "ada' OR '1'='1"])
def test_unknown_users_have_no_access(name):
    with pytest.raises(RefusedError, match="unknown user"):
        load_user(name)


def test_filter_values_are_data_not_sql(con):
    from tally.semantic import UnclearError, query

    trick = "x') OR TRUE OR region IN ('West"
    with pytest.raises(UnclearError, match="no product"):  # see also test_found_by_reading.py
        query(con, load_user("elena"), "orders", "2025", filters={"product": [trick, "a\\"]})
