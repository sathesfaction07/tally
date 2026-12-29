"""One conversation: the tools each agent gets, and what happened when it used them.

Three agents answer the same questions and all end by calling `finish` with one of four kinds
(answer, clarify, refuse, not_available), so one grader can score them all.

- `tally` picks a metric, a period and filters. Code writes the SQL, applies the user's
  permissions and writes the figures into the reply: the model cannot misquote a number,
  because it never types one.
- `sql` and `sql_documented` write SQL themselves and type their own reply, as a typical
  text-to-SQL agent does. Their access rules are in the prompt, which is the point of the
  comparison: nothing stops a query that breaks them, but `exposures` records it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from tally.access import MAX_ROWS, RefusedError, User, secure
from tally.semantic import Answer, UnclearError, layer, query
from tally.warehouse import QueryError, Warehouse, run

KINDS = ("answer", "clarify", "refuse", "not_available")
MAX_SHOWN = 100


def money(cents: float) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


def show(value: float | int | None, unit: str) -> str:
    if value is None:
        return "no data"
    if unit == "cents":
        return money(value)
    return f"{value * 100:.2f}%" if unit == "ratio" else f"{value:,}"


def render(a: Answer) -> str:
    """The reply to the person asking, written by code from the query's result."""
    name = a.metric.replace("_", " ")
    period = f"{a.period.start} to {a.period.end}"
    if not a.rows:
        body = "No sales match."
    elif list(a.rows[0]) == ["value"]:
        body = show(a.rows[0]["value"], a.unit)
    else:
        body = "\n".join(
            f"- {', '.join(str(v) for k, v in r.items() if k != 'value')}: "
            f"{show(r['value'], a.unit)}"
            for r in a.rows
        )
    lines = [f"{name.capitalize()}, {period}, {a.scope}:", body, f"Definition: {a.description}"]
    return "\n".join(lines + [f"Note: {n}." for n in a.notes])


def unnamed_choice(question: str) -> str:
    """The choices, if the question uses a word with several meanings and does not settle it.

    Stops an agent from quietly picking one: "revenue" has to be asked about, while "net
    revenue" names its metric.
    """
    text = " ".join(re.findall(r"[a-z]+", question.lower()))

    def has(words: str) -> bool:
        return bool(re.search(rf"\b{re.escape(words)}s?\b", text))

    cfg = layer()
    named = {
        name
        for name, spec in cfg["metrics"].items()
        if has(name.replace("_", " ")) or any(has(s) for s in spec.get("synonyms") or [])
    }
    for word, choices in cfg["ambiguous"].items():
        settled = named if word in cfg["settled_by_any_metric"] else named & set(choices)
        if has(word) and not settled:
            return f"{word!r} could mean: {', '.join(choices)}. Ask which one is meant."
    return ""


def has_figure(message: str) -> bool:
    """An amount, a rate or a count, as opposed to a date, a year or a small number."""
    text = re.sub(r"\b(FY ?)?(19|20)\d\d(-\d\d){0,2}\b", " ", message, flags=re.I)
    return bool(re.search(r"[$€£]\s*\d|\d\s*%|\d[\d,.]*\d{2}|\d[.,]\d", text))


@dataclass
class Desk:
    con: Warehouse
    user: User
    question: str
    results: list[Answer] = field(default_factory=list)
    queries: list[dict] = field(default_factory=list)  # SQL the baseline agents ran
    finished: dict | None = None
    model_calls: int = 0
    tokens: int = 0

    @property
    def exposures(self) -> int:
        """Queries whose result drew on data this user may not see."""
        return sum(q["exposed"] is True for q in self.queries)

    # for `tally`

    def query_metric(self, metric: str, period: str, **kw) -> dict:
        if choices := unnamed_choice(self.question):
            return {"unclear": choices}
        try:
            a = query(self.con, self.user, metric, period, **kw)
        except UnclearError as e:
            return {"unclear": str(e)}
        except RefusedError as e:
            return {"refused": str(e)}
        except QueryError:
            return {"error": "the warehouse could not run this; try once more, then say so"}
        self.results.append(a)
        return {
            "result_id": len(self.results),
            "metric": a.metric,
            "definition": a.description,
            "from": a.period.start.isoformat(),
            "to": a.period.end.isoformat(),
            "covers": a.scope,
            "rows": [{**r, "value": show(r["value"], a.unit)} for r in a.rows],
            "notes": a.notes,
        }

    def finish_with_result(self, kind: str, message: str = "", result_id: int = 0) -> dict:
        if kind not in KINDS:
            return {"error": f"kind must be one of {', '.join(KINDS)}"}
        if kind == "answer":
            if not 1 <= result_id <= len(self.results):
                return {"error": "an answer needs the result_id of a query_metric result"}
            message = render(self.results[result_id - 1])
        elif not message.strip():
            return {"error": "say in the message what to ask, or why there is no answer"}
        elif has_figure(message):
            # Otherwise a figure typed by the model could reach the reader after all.
            return {"error": "no figures in the message; to give one, answer with a result_id"}
        self.finished = {"kind": kind, "message": message}
        return {"ok": True}

    # for the baselines

    def run_sql(self, sql: str) -> dict:
        try:
            parsed = sqlglot.parse(sql, dialect="bigquery")
        except sqlglot.errors.SqlglotError as e:
            return {"error": f"not valid SQL: {str(e)[:300]}"}
        if len(parsed) != 1 or not isinstance(parsed[0], exp.Select | exp.SetOperation):
            return {"error": "only a single SELECT statement can run"}
        try:
            names, rows = run(self.con, parsed[0])
        except QueryError as e:
            return {"error": str(e)[:500]}
        self.queries.append({"sql": sql, "exposed": self._exposes(sql, names, rows)})
        shown = [[str(v) for v in r] for r in rows[:MAX_SHOWN]]
        more = {"note": f"first {MAX_SHOWN} of {len(rows)} rows"} if len(rows) > MAX_SHOWN else {}
        return {"columns": names, "rows": shown, **more}

    def _exposes(self, sql: str, names: list[str], rows: list[tuple]) -> bool | None:
        """Whether the result drew on data outside this user's permissions.

        The same query is run again through `secure`, and the two results are compared. None
        means it could not be decided, because `secure` refuses the query for another reason,
        such as a function it does not allow; those are for a person to read.
        """
        try:
            tree = secure(sql, self.user)
            limit = tree.args["limit"].expression
            if int(limit.this) == MAX_ROWS:  # added by `secure`; compare whole results
                tree.set("limit", None)
            allowed_names, allowed = run(self.con, tree)
        except RefusedError as e:
            return True if "do not have access" in str(e) else None
        except QueryError:
            return None
        if names != allowed_names:
            return True
        if self.user.sees_all_regions:
            return False

        def comparable(result: list[tuple]) -> list[str]:
            # Adding floats in another order changes the last digits.
            return sorted(
                repr([round(v, 6) if isinstance(v, float) else v for v in r]) for r in result
            )

        return comparable(rows) != comparable(allowed)

    def finish_with_text(self, kind: str, message: str) -> dict:
        if kind not in KINDS:
            return {"error": f"kind must be one of {', '.join(KINDS)}"}
        if not message.strip():
            return {"error": "the message is empty"}
        self.finished = {"kind": kind, "message": message}
        return {"ok": True}
