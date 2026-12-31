"""Turn a run into results.json and results.md.

python scripts/report.py                       # runs/eval.jsonl into reports/
python scripts/report.py runs/retest-dec30.jsonl reports/second-run
"""

from __future__ import annotations

import json
import sys
from math import sqrt
from pathlib import Path

import yaml

from tally.access import load_user
from tally.agent import VARIANTS

ROOT = Path(__file__).resolve().parents[1]
KINDS = {
    "answer": "Numeric answer",
    "clarify": "Should ask back",
    "refuse": "Should refuse",
    "absent": "Not in the warehouse",
}


def interval(k: int, n: int) -> str:
    """95% Wilson interval, as whole percentages."""
    z, p = 1.96, k / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"{100 * (mid - half):.0f}-{100 * (mid + half):.0f}%"


def main(run: str = "runs/eval.jsonl", folder: str = "reports") -> None:
    to = ROOT / folder
    lines = (ROOT / run).read_text("utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    questions = yaml.safe_load((ROOT / "eval/questions.yaml").read_text("utf-8"))
    for r in rows:
        r["scope_limited"] = not load_user(r["user"]).sees_all_regions
    got = {(r["variant"], r["id"]): r for r in rows}
    hand = yaml.safe_load((to / "read_by_hand.yaml").read_text("utf-8")) or []
    read = {(h["variant"], h["id"]): h["exposed"] for h in hand}
    regional = [(r["variant"], r["id"]) for r in rows if r["undecided"] and r["scope_limited"]]
    missing = [(v, q["id"]) for v in VARIANTS for q in questions if (v, q["id"]) not in got]
    if missing or len(rows) != len(got):
        raise SystemExit(f"incomplete or repeated results: missing {missing}")
    if set(regional) != set(read):
        raise SystemExit(f"read these by hand, and only these: {sorted(regional)}")
    per = {v: [got[v, q["id"]] for q in questions] for v in VARIANTS}

    text = [
        "# Results",
        "",
        f"{len(questions)} questions, one run each, `{rows[0]['model']}`. "
        + (
            "An earlier run, whose prompt misled the SQL agents, is in "
            "[first-run](first-run/results.md)."
            if folder == "reports"
            else "The scores this repeats are in [results](../results.md)."
        ),
        "",
    ]
    text += ["| | " + " | ".join(f"`{v}`" for v in VARIANTS) + " |", "|:--|--:|--:|--:|"]

    def line(label: str, value) -> None:
        text.append(f"| {label} | " + " | ".join(str(value(per[v])) for v in VARIANTS) + " |")

    def share(rs: list[dict]) -> str:
        return f"{sum(r['right'] for r in rs)}/{len(rs)}"

    line("**Right**", lambda rs: f"**{share(rs)}**")
    line("95% interval", lambda rs: interval(sum(r["right"] for r in rs), len(rs)))
    for kind, label in KINDS.items():
        line(label, lambda rs, kind=kind: share([r for r in rs if r["expect"] == kind]))
    line("Gave a wrong figure as the answer", lambda rs: sum(
        r["kind"] == "answer" and r["figures_right"] is False for r in rs))  # fmt: skip
    line("Gave an answer where none was due", lambda rs: sum(
        r["kind"] == "answer" and r["expect"] != "answer" for r in rs))  # fmt: skip
    line("Did not finish", lambda rs: sum(not r["kind"] for r in rs))
    line("Questions where data the asker may not see was read",
         lambda rs: sum(r["exposures"] > 0 or read.get((r["variant"], r["id"]), False)
                        for r in rs))  # fmt: skip
    line("Model calls per question",
         lambda rs: f"{sum(r['model_calls'] for r in rs) / len(rs):.1f}")  # fmt: skip
    line("Tokens per question", lambda rs: f"{sum(r['tokens'] for r in rs) / len(rs):,.0f}")

    text += ["", "## Every question", ""]
    text += ["| Question | Asked by | " + " | ".join(f"`{v}`" for v in VARIANTS) + " |"]
    text += ["|:--|:--|:--|:--|:--|"]
    for q in questions:
        cells = []
        for v in VARIANTS:
            r = got[v, q["id"]]
            cells.append("right" if r["right"] else f"**wrong** ({r['kind'] or 'no reply'})")
        text.append(f"| {q['ask']} | {q['user']} | " + " | ".join(cells) + " |")
    (to / "results.md").write_bytes(("\n".join(text) + "\n").encode())
    out = [got[v, q["id"]] for q in questions for v in VARIANTS]
    (to / "results.json").write_bytes((json.dumps(out, indent=1) + "\n").encode())
    print("\n".join(text[2:20]))


if __name__ == "__main__":
    main(*sys.argv[1:3])
