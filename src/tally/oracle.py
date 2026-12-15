"""The right answers, worked out without SQL and without the semantic layer.

It loops over the generated rows in plain Python and shares no code with `semantic.py`: the
metric formulas are written again here, and questions give their dates by hand. An error in the
layer, the compiler, the calendar or the permission rewrite shows up as a disagreement.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")


def sales(rows: dict[str, list[dict]]) -> list[dict]:
    customers = {c["customer_id"]: c for c in rows["customers"]}
    products = {p["product_id"]: p for p in rows["products"]}
    orders = {o["order_id"]: o for o in rows["orders"]}
    refunded: dict[int, int] = defaultdict(int)
    for r in rows["refunds"]:
        refunded[r["item_id"]] += r["amount_cents"]
    out = []
    for i in rows["order_items"]:
        o = orders[i["order_id"]]
        c, p = customers[o["customer_id"]], products[i["product_id"]]
        if o["status"] != "complete" or c["is_test"]:
            continue
        day = o["ordered_at"].astimezone(NEW_YORK).date()
        fiscal_year = day.year if day.month >= 2 else day.year - 1
        out.append({
            "day": day, "order": o["order_id"], "customer": o["customer_id"],
            "region": o["region"], "channel": o["channel"], "segment": c["segment"],
            "category": p["category"], "product": p["product_name"],
            "month": f"{day.year}-{day.month:02d}",
            "fiscal_quarter": f"FY{fiscal_year}-Q{(day.month - 2) % 12 // 3 + 1}",
            "qty": i["quantity"], "gross": i["quantity"] * i["unit_price_cents"],
            "discount": i["discount_cents"], "refund": refunded[i["item_id"]],
            "cost": i["quantity"] * p["unit_cost_cents"],
        })  # fmt: skip
    return out


def measure(metric: str, rows: list[dict]) -> float | int | None:
    def total(key: str) -> int:
        return sum(r[key] for r in rows)

    net = total("gross") - total("discount") - total("refund")
    orders = len({r["order"] for r in rows})
    paid = total("gross") - total("discount")
    return {
        "gross_revenue": total("gross"),
        "net_revenue": net,
        "discounts": total("discount"),
        "refunds": total("refund"),
        "refund_rate": total("refund") / paid if paid else None,
        "orders": orders,
        "units": total("qty"),
        "average_order_value": net / orders if orders else None,
        "active_customers": len({r["customer"] for r in rows}),
        "gross_margin": net - total("cost"),
    }[metric]


def answer(
    facts: list[dict],
    metric: str,
    start: date,
    end: date,
    regions: tuple[str, ...],
    by: str = "",
    where: dict[str, list[str]] | None = None,
    order: str = "",
    limit: int | None = None,
) -> list[tuple]:
    """[(group or "", value), ...], best first when an order is asked for."""
    kept = [
        f
        for f in facts
        if start <= f["day"] <= end
        and f["region"] in regions
        and all(f[k] in v for k, v in (where or {}).items())
    ]
    if not by:
        return [("", measure(metric, kept))]
    groups: dict[str, list[dict]] = defaultdict(list)
    for f in kept:
        groups[f[by]].append(f)
    result = sorted((g, measure(metric, fs)) for g, fs in groups.items())
    if order:
        result.sort(key=lambda gv: gv[1], reverse=order == "highest")
    return result[:limit] if limit else result
