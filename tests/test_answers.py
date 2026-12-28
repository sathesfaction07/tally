"""Every answerable question, through the whole path, against the independent oracle."""

from datetime import date
from pathlib import Path

import pytest
import yaml

from tally import oracle
from tally.access import RefusedError, load_user
from tally.periods import UnknownPeriodError, resolve
from tally.semantic import UnclearError, layer, query

QUESTIONS = yaml.safe_load(
    (Path(__file__).resolve().parents[1] / "eval" / "questions.yaml").read_text("utf-8")
)
ANSWERABLE = [q for q in QUESTIONS if q["expect"] == "answer"]


def same(got, want):
    return got == want if isinstance(want, int) else got == pytest.approx(want, rel=1e-9)


@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_question(q, con, facts):
    user = load_user(q["user"])
    by, where = q.get("by", ""), q.get("where")
    want = oracle.answer(facts, q["metric"], q["from"], q["to"], user.regions, by, where,
                         q.get("order", ""), q.get("limit"))  # fmt: skip
    a = query(con, user, q["metric"], f"{q['from']}..{q['to']}", [by] if by else [], where,
              q.get("order", ""), q.get("limit", 100))  # fmt: skip
    got = [(r.get(by, ""), r["value"]) for r in a.rows]
    assert [g for g, _ in got] == [g for g, _ in want]
    assert all(same(x, y) for (_, x), (_, y) in zip(got, want, strict=True))
    assert want[0][1], "an empty expected answer would prove nothing"
    if user.regions != ("North", "South", "East", "West"):
        assert any("not the whole company" in n for n in a.notes)


@pytest.mark.parametrize("metric", list(layer()["metrics"]))
@pytest.mark.parametrize("by", ["", *layer()["dimensions"]])
@pytest.mark.parametrize("who", ["ada", "farid", "noah"])
def test_every_metric_by_every_dimension(metric, by, who, con, facts):
    user = load_user(who)
    if metric == "gross_margin" and who == "noah":
        with pytest.raises(RefusedError):
            query(con, user, metric, "fy2024")
        return
    want = oracle.answer(facts, metric, date(2024, 2, 1), date(2025, 1, 31), user.regions, by)
    got = query(con, user, metric, "fy2024", [by] if by else [])
    assert len(got.rows) == len(want)
    for row, (group, value) in zip(got.rows, want, strict=True):
        assert row.get(by, "") == group and same(row["value"], value)


def test_the_traps_change_the_answer(duck):
    """If a trap made no difference, passing the questions would not show that it is handled."""

    def net(join: str, where: str, day: str) -> int:
        return duck.execute(f"""
            SELECT SUM(i.quantity * i.unit_price_cents - i.discount_cents
                       - COALESCE(r.amount_cents, 0))
            FROM order_items i JOIN orders o USING (order_id) JOIN customers c USING (customer_id)
            LEFT JOIN {join} r ON r.item_id = i.item_id
            WHERE {where} AND {day} BETWEEN '2025-01-01' AND '2025-01-31'""").fetchone()[0]

    once = "(SELECT item_id, SUM(amount_cents) AS amount_cents FROM refunds GROUP BY 1)"
    real = "o.status = 'complete' AND NOT c.is_test"
    local = "CAST(o.ordered_at AT TIME ZONE 'America/New_York' AS DATE)"
    right = net(once, real, local)
    assert right == query(duck, load_user("ada"), "net_revenue", "2025-01").rows[0]["value"]
    assert net("refunds", real, local) != right  # several refunds repeat the item
    assert net(once, "o.status = 'complete'", local) != right  # test accounts
    assert net(once, "NOT c.is_test", local) != right  # cancelled orders
    assert net(once, real, "CAST(o.ordered_at AS DATE)") != right  # the UTC day


@pytest.mark.parametrize(
    ("name", "start", "end"),
    [
        ("last_quarter", "2025-08-01", "2025-10-31"),
        ("this_quarter", "2025-11-01", "2026-01-31"),
        ("fy2025-q4", "2025-11-01", "2026-01-31"),
        ("2025-Q2", "2025-04-01", "2025-06-30"),
        ("last_month", "2025-11-01", "2025-11-30"),
        ("2024-02", "2024-02-01", "2024-02-29"),
        ("this_year", "2025-02-01", "2026-01-31"),
    ],
)
def test_periods(name, start, end):
    p = resolve(name)
    assert (p.start.isoformat(), p.end.isoformat()) == (start, end)


def test_periods_at_the_turn_of_the_year():
    january = date(2026, 1, 10)  # still fiscal 2025
    assert resolve("this_year", january).start == date(2025, 2, 1)
    assert resolve("this_quarter", january).start == date(2025, 11, 1)
    assert resolve("last_month", january).start == date(2025, 12, 1)
    february = date(2026, 2, 3)
    assert resolve("this_quarter", february).start == date(2026, 2, 1)
    assert resolve("last_quarter", february).start == date(2025, 11, 1)


@pytest.mark.parametrize(
    "bad", ["", "soon", "2025-13", "2025-02-30..2025-03-01", "fy25", "2025-q5"]
)
def test_unknown_periods(bad):
    with pytest.raises(UnknownPeriodError):
        resolve(bad)


@pytest.mark.parametrize("word", ["revenue", "sales", "turnover", "best", "unicorns"])
def test_unclear_words_are_not_guessed(word, con):
    with pytest.raises(UnclearError):
        query(con, load_user("ada"), word, "2025")


def test_unknown_filter_values_are_not_an_empty_answer(con):
    with pytest.raises(UnclearError, match="no channel 'phone'"):
        query(con, load_user("ada"), "orders", "2025", filters={"channel": ["phone"]})
