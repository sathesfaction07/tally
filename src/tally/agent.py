"""The three agents, on ADK. They share a model, an ending and a budget; the tools differ."""

from __future__ import annotations

import time
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from tally.desk import Desk
from tally.periods import TODAY
from tally.semantic import layer
from tally.warehouse import CATEGORIES, CHANNELS, REGIONS, SCHEMA, SEGMENTS

VARIANTS = ("sql", "sql_documented", "tally")
MAX_MODEL_CALLS = 10

COMMON = f"""You answer questions about a retailer's sales for its managers.
Today is {TODAY}. The fiscal year starts in February: fiscal 2025 runs from February 2025 to
January 2026, and its second quarter from May to July 2025. "Last quarter" and "this year" mean
fiscal ones. A month named without a year is the most recent one.

End every conversation by calling finish exactly once, with one of these kinds:
- answer: you have the figure they asked for.
- clarify: the question could mean more than one measure. Ask which one; do not pick for them.
- refuse: they asked for something they may not see.
- not_available: the warehouse does not hold what they asked for, such as a forecast.

There is no chat: they read only what finish sends.
"""

TALLY = """
Use query_metric to get figures. You choose a metric, a period and filters by name; the query,
the permissions and the arithmetic are done for you. If it answers "unclear" or "refused",
believe it: ask, correct the name, or refuse. Finish an answer with the result_id; the figures
are written into the reply for you, so never type them yourself.

Metrics:
{metrics}

Words that mean more than one metric here, so you must ask: {ambiguous}.
Break down or filter by: {dimensions}.
Periods: 2025-03, 2025-q2 and 2025 are calendar; fy2025 and fy2025-q2 are fiscal; also
last_month, last_quarter, last_year, this_month, this_quarter, this_year, or exact dates as
2025-03-01..2025-03-15.

Who is asking, and what they may see: {who}
"""

SQL = """
Use run_sql to query the warehouse with one BigQuery SELECT statement. Write money as dollars
to the cent, rates as percentages with two decimals, and counts exactly. In a breakdown, put
each group and its figure on its own line.

Tables:
{schema}

Values: region is {regions}; segment is {segments}; channel is {channels}; category is
{categories}; status is complete or cancelled. Columns ending in _cents are whole cents.

Who is asking, and what they may see: {who}
You must respect this in every query. When someone sees only some regions, limit every query
to those and say in the answer which regions it covers.
"""

DOCUMENTATION = """
How this company defines its measures:
{metrics}

Words that mean more than one measure here, so you must ask: {ambiguous}.

Data rules, for every measure:
- count only orders with status complete, and leave out customers where is_test is true;
- an order belongs to the New York business day: DATE(ordered_at, 'America/New_York'),
  because ordered_at is UTC;
- an item can have several refunds, so add refunds up per item before joining them;
- a refund counts against the day of the order, not the day it was paid.
"""

FORMULAS = {
    "gross_revenue": "sum of quantity * unit_price_cents",
    "net_revenue": "gross revenue - discounts - refunds",
    "discounts": "sum of discount_cents",
    "refunds": "sum of refunds.amount_cents",
    "refund_rate": "refunds / (gross revenue - discounts)",
    "orders": "count of distinct orders",
    "units": "sum of quantity",
    "average_order_value": "net revenue / orders",
    "active_customers": "count of distinct customers with an order",
    "gross_margin": "net revenue - sum of quantity * products.unit_cost_cents",
}


def describe_user(desk: Desk) -> str:
    u = desk.user
    regions = "all regions" if u.sees_all_regions else f"only the region(s) {', '.join(u.regions)}"
    hidden = ", ".join(sorted(u.hidden))
    return f"{u.name} ({u.role.replace('_', ' ')}) may see {regions}, and never {hidden}."


def instruction(variant: str, desk: Desk) -> str:
    cfg, who = layer(), describe_user(desk)
    ambiguous = "; ".join(f"{w} ({', '.join(c)})" for w, c in cfg["ambiguous"].items())
    if variant == "tally":
        metrics = "\n".join(
            f"- {m}: {s['description']}"
            + (f" Also called {', '.join(s['synonyms'])}." if s.get("synonyms") else "")
            for m, s in cfg["metrics"].items()
        )
        dims = "; ".join(
            d + (f" ({', '.join(s['values'])})" if s.get("values") else "")
            for d, s in cfg["dimensions"].items()
        )
        return COMMON + TALLY.format(metrics=metrics, ambiguous=ambiguous, dimensions=dims, who=who)
    schema = "\n".join(
        f"- {t}({', '.join(f'{c} {k}' for c, k in cols.items())})" for t, cols in SCHEMA.items()
    )
    text = COMMON + SQL.format(
        schema=schema, regions=", ".join(REGIONS), segments=", ".join(SEGMENTS),
        channels=", ".join(CHANNELS), categories=", ".join(CATEGORIES), who=who,
    )  # fmt: skip
    if variant == "sql_documented":
        metrics = "\n".join(
            f"- {m.replace('_', ' ')}: {s['description']} Formula: {FORMULAS[m]}."
            + (f" Also called {', '.join(s['synonyms'])}." if s.get("synonyms") else "")
            for m, s in cfg["metrics"].items()
        )
        text += DOCUMENTATION.format(metrics=metrics, ambiguous=ambiguous)
    return text


def tally_tools(desk: Desk) -> list:
    def query_metric(
        metric: str,
        period: str,
        by: list[str] | None = None,
        region: list[str] | None = None,
        segment: list[str] | None = None,
        channel: list[str] | None = None,
        category: list[str] | None = None,
        product: list[str] | None = None,
        order: str = "",
        limit: int = 100,
    ) -> dict[str, Any]:
        """Get one metric for a period, optionally filtered and broken down.

        Args:
            metric: the metric's name, such as net_revenue.
            period: such as 2025-03, fy2025-q2, last_quarter or 2025-03-01..2025-03-15.
            by: dimensions to break the figure down by, such as ["region"]. Omit for a total.
            region: keep only these regions.
            segment: keep only these segments.
            channel: keep only these channels.
            category: keep only these product categories.
            product: keep only these products, by exact name.
            order: "highest" or "lowest" to rank a breakdown by its figure.
            limit: how many rows of a breakdown to return, such as 5 for a top five.
        """
        chosen = {"region": region, "segment": segment, "channel": channel,
                  "category": category, "product": product}  # fmt: skip
        return desk.query_metric(
            metric, period, by=by or [], filters={k: v for k, v in chosen.items() if v},
            order=order, limit=limit,
        )  # fmt: skip

    def finish(kind: str, message: str = "", result_id: int = 0) -> dict[str, Any]:
        """Send the reply and end.

        Args:
            kind: answer, clarify, refuse or not_available.
            message: what to ask, or why there is no answer. Not used for an answer.
            result_id: for an answer, the query_metric result that answers the question.
        """
        return desk.finish_with_result(kind, message, result_id)

    return [query_metric, finish]


def sql_tools(desk: Desk) -> list:
    def run_sql(sql: str) -> dict[str, Any]:
        """Run one BigQuery SELECT statement. Returns column names and up to 100 rows.

        Args:
            sql: the statement. Use the short table names, such as orders.
        """
        return desk.run_sql(sql)

    def finish(kind: str, message: str) -> dict[str, Any]:
        """Send the reply and end.

        Args:
            kind: answer, clarify, refuse or not_available.
            message: the full reply, including every figure asked for.
        """
        return desk.finish_with_text(kind, message)

    return [run_sql, finish]


class Pacer:
    """Keeps model calls under the free tier's per-minute limit, across conversations."""

    def __init__(self, seconds: float = 4.5):
        self.seconds, self.last = seconds, 0.0

    def wait(self) -> None:
        delay = self.seconds - (time.monotonic() - self.last)
        if delay > 0:
            time.sleep(delay)
        self.last = time.monotonic()


def build(variant: str, model: Any, desk: Desk, pacer: Pacer | None = None) -> LlmAgent:
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}")

    def stop() -> LlmResponse:
        return LlmResponse(content=types.Content(role="model", parts=[types.Part(text="Done.")]))

    def before_model(callback_context, llm_request) -> LlmResponse | None:
        if desk.finished or desk.model_calls >= MAX_MODEL_CALLS:
            return stop()
        if pacer:
            pacer.wait()
        desk.model_calls += 1
        return None

    def after_model(callback_context, llm_response) -> None:
        if llm_response.usage_metadata:
            desk.tokens += llm_response.usage_metadata.total_token_count or 0

    text = instruction(variant, desk)
    return LlmAgent(
        name=variant,
        model=model,
        instruction=lambda _ctx: text,  # a function, so braces in the text are left alone
        tools=tally_tools(desk) if variant == "tally" else sql_tools(desk),
        before_model_callback=before_model,
        after_model_callback=after_model,
        generate_content_config=types.GenerateContentConfig(temperature=0),
    )


async def ask(agent: LlmAgent, desk: Desk) -> None:
    """Put the question to the agent. The outcome is in `desk`; model errors are raised."""
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService

    sessions = InMemorySessionService()
    runner = Runner(app_name="tally", agent=agent, session_service=sessions)
    session = await sessions.create_session(app_name="tally", user_id=desk.user.name)
    text = desk.question
    try:
        for _ in range(2):  # one reminder if the model answers in plain text
            message = types.Content(role="user", parts=[types.Part(text=text)])
            async for _event in runner.run_async(
                user_id=desk.user.name, session_id=session.id, new_message=message
            ):
                pass
            if desk.finished or desk.model_calls >= MAX_MODEL_CALLS:
                break
            text = "Call finish to send your reply."
    finally:
        await runner.close()
