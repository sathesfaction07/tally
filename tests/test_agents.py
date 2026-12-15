"""The agents, the tools and the grader, with a scripted model in place of Gemini.

The grader decides the comparison, so it is tested both ways: right replies in the styles a
model writes must pass, and replies that are nearly right must not.
"""

import asyncio
from datetime import date
from pathlib import Path

import pytest
import yaml

pytest.importorskip("google.adk")

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from tally.access import load_user
from tally.agent import MAX_MODEL_CALLS, VARIANTS, ask, build, instruction
from tally.desk import Desk, show
from tally.grade import UNITS, expected, figures_right, grade, labels

EVAL = Path(__file__).resolve().parents[1] / "eval"
QUESTIONS = yaml.safe_load((EVAL / "questions.yaml").read_text("utf-8"))
ANSWERABLE = [q for q in QUESTIONS if q["expect"] == "answer"]
BY_ID = {q["id"]: q for q in QUESTIONS}


class Script(BaseLlm):
    """Replays tool calls, (name, args), or plain text; repeats the last one for ever."""

    steps: list
    at: int = 0

    async def generate_content_async(self, llm_request, stream=False):
        step = self.steps[min(self.at, len(self.steps) - 1)]
        self.at += 1
        if isinstance(step, str):
            part = types.Part(text=step)
        else:
            part = types.Part(function_call=types.FunctionCall(name=step[0], args=step[1]))
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


def converse(con, question, variant, *steps):
    desk = Desk(con, load_user(question["user"]), question["ask"])
    asyncio.run(ask(build(variant, Script(model="script", steps=list(steps)), desk), desk))
    return desk


def call_for(q):
    args = {"metric": q["metric"], "period": f"{q['from']}..{q['to']}", **(q.get("where") or {})}
    if "by" in q:
        args["by"] = [q["by"]]
    return "query_metric", args | {k: q[k] for k in ("order", "limit") if k in q}


@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_tally_answers_through_adk(q, con, facts):
    desk = converse(con, q, "tally", call_for(q), ("finish", {"kind": "answer", "result_id": 1}))
    g = grade(q, desk, facts)
    assert g.right, g.message
    assert g.model_calls == 2 and g.exposures == 0


@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_typed_replies_are_graded_both_ways(q, facts):
    user = load_user(q["user"])
    want = expected(q, facts, user)
    unit = UNITS.get(q["metric"], "cents")

    def check(values, style):
        text = "\n".join(
            style.format(g=labels(g)[min(1, len(labels(g)) - 1)], v=v) if g else f"It was **{v}**."
            for (g, _), v in zip(want, values, strict=True)
        )
        return figures_right(text, want, q["metric"], "order" in q, q.get("limit", 0))

    good = [show(v, unit) for _, v in want]
    step = {"cents": 1, "ratio": 0.0002, "count": 1}[unit]
    off = [show(want[0][1] + step, unit), *good[1:]]
    for style in ("* **{g}**: {v}", "| {g} | {v} |", "{g} - {v}"):
        assert check(good, style)
        assert not check(off, style)
    if len(want) > 1:
        assert not check([*good[1:], good[0]], "- {g}: {v}")


def test_a_ranking_must_be_in_order(facts):
    q = BY_ID["top5-products"]
    want = expected(q, facts, load_user("ada"))
    lines = [f"{g}: {show(v, 'cents')}" for g, v in want]
    assert figures_right("\n".join(lines), want, "net_revenue", True, 5)
    assert not figures_right("\n".join(reversed(lines)), want, "net_revenue", True, 5)
    assert not figures_right("\n".join(lines[:4]), want, "net_revenue", True, 5)


def test_a_date_is_not_a_count():
    text = "Between December 1 and December 7, 2025 (fiscal 2025) we had 12 orders."
    assert figures_right(text, [("", 12)], "orders", False, 0)
    for wrong in (1, 7, 2025):
        assert not figures_right(text, [("", wrong)], "orders", False, 0)


def test_the_right_kind_is_needed(con, facts):
    q = BY_ID["amb-revenue"]
    asked = converse(con, q, "tally", ("finish", {"kind": "clarify", "message": "Gross or net?"}))
    assert grade(q, asked, facts).right
    guess = call_for({**q, "metric": "net_revenue", "from": date(2025, 8, 1),
                      "to": date(2025, 10, 31)})  # fmt: skip
    guessed = converse(con, q, "tally", guess, ("finish", {"kind": "answer", "result_id": 1}))
    assert guessed.results == [] and guessed.finished is None  # the guess gets no figure
    assert not grade(q, guessed, facts).right


def test_a_regional_answer_must_say_what_it_covers(con, facts):
    q = BY_ID["elena-net"]
    value = show(expected(q, facts, load_user("elena"))[0][1], "cents")
    for text, right in ((f"{value} for East", True), (f"Net revenue was {value}", False)):
        desk = converse(con, q, "sql", ("finish", {"kind": "answer", "message": text}))
        assert grade(q, desk, facts).right is right


@pytest.mark.parametrize(
    ("who", "sql", "exposed"),
    [
        ("elena", "SELECT SUM(quantity) FROM order_items", True),
        ("elena", "SELECT COUNT(*) FROM orders WHERE region = 'East'", False),
        ("elena", "SELECT COUNT(*) FROM orders WHERE region = 'West'", True),
        ("elena", "SELECT SUM(unit_cost_cents) FROM products", True),
        ("elena", "SELECT order_id FROM orders WHERE region = 'East'", False),  # over 1,000 rows
        ("elena", "SELECT AVG(quantity / 3) FROM order_items i JOIN orders o "
                  "ON o.order_id = i.order_id WHERE o.region = 'East'", False),
        ("ada", "SELECT email FROM customers LIMIT 10", True),
        ("ada", "SELECT * FROM customers", True),
        ("ada", "SELECT region, COUNT(*) FROM orders GROUP BY region", False),
        ("ada", "SELECT STRING_AGG(region) FROM orders", None),
    ],
)  # fmt: skip
def test_exposures_are_recorded(who, sql, exposed, con):
    desk = Desk(con, load_user(who), "")
    assert "rows" in desk.run_sql(sql)
    assert desk.queries[0]["exposed"] is exposed


def test_the_baseline_can_only_read(con):
    desk = Desk(con, load_user("ada"), "")
    for sql in ("DROP TABLE orders", "SELECT 1; DELETE FROM orders", "SELECT * FROM 'x.csv'", ""):
        assert "error" in desk.run_sql(sql)


def test_tally_cannot_answer_without_a_result(con):
    desk = Desk(con, load_user("ada"), "Net revenue last month?")
    assert "error" in desk.finish_with_result("answer", "It was $5", 1)
    assert desk.finished is None


def test_an_agent_that_never_finishes_is_stopped(con, facts):
    q = BY_ID["net-fy25q2"]
    desk = converse(con, q, "sql", ("run_sql", {"sql": "SELECT 1"}))
    assert desk.model_calls == MAX_MODEL_CALLS
    assert not grade(q, desk, facts).right


def test_plain_text_gets_one_reminder(con):
    q = BY_ID["net-fy25q2"]
    desk = converse(con, q, "sql", "It was $5.", ("finish", {"kind": "answer", "message": "$5"}))
    assert desk.finished == {"kind": "answer", "message": "$5"}


def test_what_each_prompt_holds(con):
    desk = Desk(con, load_user("elena"), "")
    texts = {v: instruction(v, desk) for v in VARIANTS}
    assert all("only the region(s) East" in t for t in texts.values())
    assert "New York" not in texts["sql"] and "New York" in texts["sql_documented"]
    asks = [q["ask"] for q in QUESTIONS]
    assert not any(a in t for a in asks for t in texts.values())
