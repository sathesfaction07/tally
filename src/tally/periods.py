"""Periods in the customer's calendar, resolved by code rather than by the model.

"Q2" is ambiguous in a company whose fiscal year starts in February, and date arithmetic is
something language models get wrong, so a period is a name and this module gives its dates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta

TODAY = date(2025, 12, 15)
FISCAL_START = 2  # February: FY2025 is February 2025 to January 2026


class UnknownPeriodError(ValueError):
    pass


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # inclusive
    label: str
    today: date = TODAY

    @property
    def partial(self) -> bool:
        return self.end >= self.today


def _month(year: int, month: int) -> date:
    """The first day of a month, where month may run past 12."""
    return date(year + (month - 1) // 12, (month - 1) % 12 + 1, 1)


def _span(year: int, month: int, months: int, label: str) -> Period:
    return Period(_month(year, month), _month(year, month + months) - timedelta(days=1), label)


def resolve(name: str, today: date = TODAY) -> Period:
    """A period by name, as seen from `today`."""
    return replace(_resolve(name, today), today=today)


def _resolve(name: str, today: date) -> Period:
    """2025-03, 2025-q2 and 2025 are calendar; fy2025 and fy2025-q2 are fiscal. Also last_month,
    this_month, last_quarter, this_quarter, last_year and this_year, where quarters and years
    are fiscal, and an explicit 2025-03-01..2025-03-15.
    """
    n = re.sub(r"\s+", " ", str(name).strip().lower())
    n = n.replace(" ", "_" if re.match(r"(this|last) ", n) else "")
    if (m := re.match(r"(?:fy)?(\d{4})", n)) and not 2000 <= int(m[1]) <= 2100:
        raise UnknownPeriodError(f"no such year here: {name}")
    if m := re.fullmatch(r"(\d{4}-\d\d-\d\d)\.\.(\d{4}-\d\d-\d\d)", n):
        try:
            start, end = date.fromisoformat(m[1]), date.fromisoformat(m[2])
        except ValueError as e:
            raise UnknownPeriodError(f"not a date range: {name}") from e
        if end < start:
            raise UnknownPeriodError(f"the range ends before it starts: {name}")
        return Period(start, end, n)
    if m := re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", n):
        return _span(int(m[1]), int(m[2]), 1, n)
    if m := re.fullmatch(r"(fy)?(\d{4})-?q([1-4])", n):
        first = FISCAL_START if m[1] else 1
        return _span(int(m[2]), first + 3 * (int(m[3]) - 1), 3, n.upper())
    if m := re.fullmatch(r"(fy)?(\d{4})", n):
        return _span(int(m[2]), FISCAL_START if m[1] else 1, 12, n.upper())
    fiscal_year = today.year if today.month >= FISCAL_START else today.year - 1
    quarter = (today.month - FISCAL_START) % 12 // 3
    q_month = FISCAL_START + 3 * quarter
    relative = {
        "this_month": lambda: _span(today.year, today.month, 1, "this month"),
        "last_month": lambda: _span(today.year - 1, today.month + 11, 1, "last month"),
        "this_quarter": lambda: _span(fiscal_year, q_month, 3, "this fiscal quarter"),
        "last_quarter": lambda: _span(fiscal_year - 1, q_month + 9, 3, "last fiscal quarter"),
        "this_year": lambda: _span(fiscal_year, FISCAL_START, 12, "this fiscal year"),
        "last_year": lambda: _span(fiscal_year - 1, FISCAL_START, 12, "last fiscal year"),
    }
    if n in relative:
        return relative[n]()
    raise UnknownPeriodError(
        f"unknown period {name!r}; use 2025-03, 2025-q2, 2025, fy2025, fy2025-q2, last_month, "
        "last_quarter, last_year, this_* or 2025-03-01..2025-03-15"
    )
