"""Faults found in December 2026 by reading the code and trying to get round it. Each test
failed before its fix."""

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from tally import warehouse
from tally.access import RefusedError, load_user, secure
from tally.desk import Desk, has_figure, unnamed_choice
from tally.periods import UnknownPeriodError, resolve
from tally.semantic import UnclearError, compile_sql, query

ROOT = Path(__file__).resolve().parents[1]
ADA, ELENA = load_user("ada"), load_user("elena")


@pytest.mark.parametrize("name", ["ORDERS", "Orders", "`ORDERS`", "Order_Items"])
def test_a_with_name_in_capitals_does_not_replace_the_table_that_limits_rows(name, con):
    """The name was compared with its case, which databases ignore. Elena got order items of
    every region: 15,687 of them, where she may see 4,588."""
    numbers = " UNION ALL ".join(f"SELECT {n} AS n" for n in range(8))
    sql = (
        f"WITH {name} AS (SELECT i.order_id + d.n AS order_id, i.item_id, 'East' AS region "
        f"FROM order_items AS i, ({numbers}) AS d) SELECT COUNT(DISTINCT item_id) FROM order_items"
    )
    mine = "SELECT COUNT(DISTINCT item_id) FROM order_items"
    assert warehouse.run(con, secure(mine, ELENA))[1] == [(4588,)]
    with pytest.raises(RefusedError, match="WITH name"):
        warehouse.run(con, secure(sql, ELENA))


def test_other_with_names_work_in_any_case(con):
    sql = "WITH East AS (SELECT region FROM orders) SELECT DISTINCT region FROM east"
    assert warehouse.run(con, secure(sql, ELENA))[1] == [("East",)]


def test_a_list_that_was_cut_off_says_so(con):
    a = query(con, ADA, "units", "fy2024", ["product", "region"])
    assert len(a.rows) == 100 and any("there are more" in n for n in a.notes)
    top = query(con, ADA, "units", "fy2024", ["product"], order="highest", limit=5)
    assert len(top.rows) == 5 and not top.notes  # what was asked for
    whole = query(con, ADA, "units", "fy2024", ["product"])
    assert len(whole.rows) == 48 and not whole.notes


def test_a_lowest_list_says_what_it_leaves_out(con):
    a = query(con, ADA, "units", "fy2024", ["product"], order="lowest", limit=5)
    assert any("no sales at all" in n for n in a.notes)


def test_a_product_that_does_not_exist_is_not_zero_sales(con):
    with pytest.raises(UnclearError, match="did you mean Kitchen item"):
        query(con, ADA, "orders", "2025", filters={"product": ["Kitchen item 1"]})
    right = query(con, ADA, "orders", "2025", filters={"product": ["Kitchen item 01"]})
    same = query(con, ADA, "orders", "2025", filters={"product": [" kitchen ITEM 01"]})
    assert right.rows == same.rows and right.rows[0]["value"] > 0


@pytest.mark.parametrize("filters", [{"month": ["March"]}, {"fiscal_quarter": ["Q2"]}])
def test_a_month_or_quarter_in_another_form_is_not_zero_sales(filters, con):
    with pytest.raises(UnclearError, match="is written like"):
        query(con, ADA, "orders", "2025", filters=filters)


def test_days_the_warehouse_does_not_hold_are_not_days_without_sales(con):
    for period in ("2023", "2026-03"):
        with pytest.raises(UnclearError, match="holds orders from 2024-01-01 to 2025-12-15"):
            query(con, ADA, "orders", period)
    partly = query(con, ADA, "orders", "fy2023-q4")
    assert any("the data starts on 2024-01-01" in n for n in partly.notes)


def test_whether_a_period_is_over_depends_on_the_day_asked(con):
    early = query(con, ADA, "orders", "2025-10", today=date(2025, 10, 5))
    assert any("not over" in n for n in early.notes)
    assert not query(con, ADA, "orders", "2025-10").notes


def test_periods_in_words_and_impossible_years():
    assert resolve("last quarter") == resolve("last_quarter")
    assert resolve("Last  Month").start == date(2025, 11, 1)
    for bad in ("0000", "9999", "fy0000-q1"):
        with pytest.raises(UnknownPeriodError):
            resolve(bad)


@pytest.mark.parametrize(
    ("question", "word"),
    [
        ("What were total revenues last month?", "revenue"),
        ("How many orders, and how much revenue, last month?", "revenue"),
        ("Which region had the best refund rate?", ""),
        ("What were net sales in May?", ""),
        ("How were sales in May, in units?", ""),
    ],
)
def test_which_questions_must_be_asked_back(question, word):
    found = unnamed_choice(question)
    assert repr(word) in found if word else not found


def test_the_check_agrees_with_every_question_that_was_scored():
    for name in ("questions", "practice"):
        for q in yaml.safe_load((ROOT / "eval" / f"{name}.yaml").read_text("utf-8")):
            if q["expect"] == "answer":
                assert not unnamed_choice(q["ask"]), q["id"]


def test_a_figure_typed_by_the_model_never_reaches_the_reader(con):
    desk = Desk(con, ADA, "Net revenue last month?")
    for kind in ("clarify", "refuse", "not_available"):
        assert "error" in desk.finish_with_result(kind, "It was about $5,000,000.")
    assert desk.finished is None
    assert desk.finish_with_result("clarify", "For FY2025-Q2 or for March 2025?") == {"ok": True}
    # The rule would have changed no reply in the scored runs.
    for report in ("reports/results.json", "reports/first-run/results.json"):
        for r in json.loads((ROOT / report).read_text("utf-8")):
            if r["variant"] == "tally" and r["kind"] != "answer":
                assert not has_figure(r["message"])


@pytest.mark.parametrize(
    "wrong", [{"limit": None}, {"limit": "5"}, {"by": ["region", "region"]}, {"order": "up"}]
)
def test_an_odd_request_is_an_answer_and_not_a_crash(wrong, con):
    assert "unclear" in Desk(con, ADA, "").query_metric("orders", "2025", **wrong)


def test_a_warehouse_that_fails_is_an_answer_and_not_a_crash():
    class Down:
        def run(self, sql):
            raise warehouse.QueryError("quota")

    assert "error" in Desk(Down(), ADA, "").query_metric("orders", "2025")


def test_one_dimension_may_be_given_as_a_word(con):
    assert len(query(con, ADA, "orders", "2025", by="region").rows) == 4


def test_filter_values_are_quoted_when_the_sql_is_written(con):
    trick = "x') OR TRUE OR region IN ('West"
    sql = compile_sql("orders", resolve("2025"), filters={"product": [trick, "a\\"]})
    assert warehouse.run(con, secure(sql, ELENA))[1] == [(0,)]
