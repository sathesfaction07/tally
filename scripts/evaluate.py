"""Put every question to every agent and score the replies.

    python scripts/evaluate.py --questions practice          # while building
    python scripts/evaluate.py --out runs/eval.jsonl         # the real thing; can be resumed

Needs GOOGLE_API_KEY. The free tier allows 15 calls a minute, so calls are spaced out. The
script stops with exit code 3 when the day's quota is used up; run it again to continue.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

import yaml

from tally import oracle, warehouse
from tally.access import load_user
from tally.agent import VARIANTS, Pacer, ask, build
from tally.desk import Desk
from tally.grade import grade

ROOT = Path(__file__).resolve().parents[1]
ATTEMPTS = 10


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", choices=("questions", "practice"), default="questions")
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    ap.add_argument("--model", default="gemini-3.5-flash-lite")
    ap.add_argument("--only", nargs="+", metavar="ID", help="just these questions")
    ap.add_argument("--bigquery", metavar="PROJECT", help="ask BigQuery instead of DuckDB")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    out = args.out or ROOT / "runs" / f"{args.questions}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    questions = yaml.safe_load((ROOT / "eval" / f"{args.questions}.yaml").read_text("utf-8"))
    if args.only:
        questions = [q for q in questions if q["id"] in args.only]
    rows = warehouse.generate()
    facts = oracle.sales(rows)
    if args.bigquery:
        from tally.bigquery import BigQuery

        con = BigQuery(args.bigquery)
    else:
        con = warehouse.connect(rows)
    done = set()
    if out.exists():
        saved = [json.loads(line) for line in out.read_text("utf-8").splitlines() if line]
        done = {(r["variant"], r["id"], r["model"]) for r in saved}

    pacer = Pacer()
    for q in questions:  # question by question, so a stopped run compares like with like
        for variant in args.variants:
            if (variant, q["id"], args.model) in done:
                continue
            for attempt in range(1, ATTEMPTS + 1):
                desk = Desk(con, load_user(q["user"]), q["ask"])
                started = time.time()
                try:
                    asyncio.run(ask(build(variant, args.model, desk, pacer), desk))
                    break
                except Exception as e:
                    text = str(e)
                    if "PerDay" in text:
                        print("the day's quota is used up", flush=True)
                        return 3
                    busy = any(s in text for s in ("429", "500", "502", "503", "504"))
                    # A dropped connection, such as a laptop waking up. The question starts over.
                    offline = type(e).__module__.startswith(("httpx", "httpcore"))
                    if not (busy or offline) or attempt == ATTEMPTS:
                        raise
                    print(f"  {variant} {q['id']}: waiting ({type(e).__name__})", flush=True)
                    time.sleep(70)
            g = grade(q, desk, facts)
            record = {
                "variant": variant, "model": args.model, "attempt": attempt, **g.as_dict(),
                "queries": desk.queries, "metrics": [a.sql for a in desk.results],
                "seconds": round(time.time() - started, 1),
            }  # fmt: skip
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            mark = "right" if g.right else "WRONG"
            print(f"{mark} {variant:<15}{q['id']:<20}{g.kind or 'no reply':<14}"
                  f"calls={g.model_calls} exposed={g.exposures}", flush=True)  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
