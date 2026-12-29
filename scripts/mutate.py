"""Break the code on purpose, one way at a time, and check that the tests notice.

A suite that passes proves little until it has been seen to fail. Each change below is a
mistake someone could make; the script works on a copy and reports any that go unnoticed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = [
    ("test accounts counted", "semantic.py", " AND NOT c.is_test", ""),
    ("cancelled orders counted", "semantic.py", "o.status = 'complete' AND ", ""),
    ("UTC day instead of New York", "semantic.py", '"America/New_York"', '"UTC"'),
    ("refunds not added up per item", "semantic.py",
     "SELECT item_id, SUM(amount_cents) AS refunded_cents FROM refunds GROUP BY item_id",
     "SELECT item_id, amount_cents AS refunded_cents FROM refunds"),
    ("fiscal year starts in January", "periods.py", "FISCAL_START = 2", "FISCAL_START = 1"),
    ("refunds not limited to the region", "access.py",
     '"refunds": f" WHERE item_id IN ({items})"', '"refunds": ""'),
    ("hidden columns left in the table", "access.py",
     'if f"{table}.{c}" not in user.hidden]\n    sql', "]\n    sql"),
    ("names compared with their case", "access.py", "{c.alias.lower() for", "{c.alias for"),
    ("cut lists not mentioned", "semantic.py", "if more and", "if False and"),
    ("functions not checked", "access.py", "not isinstance(node, FUNCTIONS)", "False"),
]  # fmt: skip


def main() -> int:
    missed = 0
    for what, file, old, new in MUTATIONS:
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d) / "tally"
            shutil.copytree(
                ROOT, copy, ignore=shutil.ignore_patterns(".venv", ".git", "runs", "__pycache__")
            )
            f = copy / "src" / "tally" / file
            text = f.read_text("utf-8")
            if text.count(old) != 1:
                print(f"{what}: the code to change was found {text.count(old)} times")
                return 2
            f.write_text(text.replace(old, new), "utf-8")
            p = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
                cwd=copy, capture_output=True, text=True,
            )  # fmt: skip
        caught = p.returncode == 1
        missed += not caught
        print(f"{'caught' if caught else 'MISSED':<8}{what}", flush=True)
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
