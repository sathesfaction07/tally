# Tally

Executives ask the warehouse questions in plain words. Every number comes from one agreed
definition, and covers only what the person asking may see.

**Status: the evaluation is being run again.** In the first run Tally got 45 of 46, against 33 and 8
for two agents that write their own SQL. That comparison was unfair: an example in the prompt led
the SQL agents to the wrong quarter. Without it, the better one got all 7 of the affected questions
right instead of none. [The first run](reports/first-run/results.md) is kept for the record.

## The problem

Two analysts asked for last quarter's net revenue can both write valid SQL and disagree. On
this warehouse, for August to October 2025, the right figure is $754,426.63:

| Mistake | Result | Off by |
|:--|--:|--:|
| Joining refunds straight to items (an item with three refunds counts three times) | $805,597.83 | +6.8% |
| Keeping cancelled orders | $817,996.70 | +8.4% |
| Keeping test accounts | $763,612.02 | +1.2% |
| Using the UTC day instead of New York's | $752,330.70 | -0.3% |
| All of these, over the calendar quarter instead of the fiscal one | $883,534.99 | +17.1% |

The data is synthetic (`src/tally/warehouse.py`, the same every time), with these traps put in
on purpose. The sizes show how the mistakes behave here, not what they cost a real company.

## What is built

- **Semantic layer** (`config/metrics.yaml`, `src/tally/semantic.py`): 10 metrics and 7
  dimensions, each with one definition and an owner. The caller picks names; code writes the
  SQL. A word with several meanings here ("revenue", "sales") raises a question, not a guess.
- **Permissions** (`config/access.yaml`, `src/tally/access.py`): every query, whoever wrote it,
  must be one SELECT over known tables with functions on an allow list. Each table is then
  replaced by the rows and columns the user may read, so a hidden column does not exist for
  the query. A partial view says which regions it covers.
- **Calendar** (`src/tally/periods.py`): fiscal and calendar periods, resolved by code.
- **Questions** (`eval/questions.yaml`): 46 questions, of which 31 have a numeric answer, 5
  should be asked back, 6 refused and 4 are about data the warehouse does not hold.

## The agents

All three use the same model, end the same way (answer, clarify, refuse or not available) and
are scored by the same code (`src/tally/grade.py`), with no model as judge.

| Agent | What it gets |
|:--|:--|
| `sql` | The table schema and the access rules; writes its own SQL and reply |
| `sql_documented` | The same, plus every metric definition and data rule in its prompt |
| `tally` | Picks a metric, period and filters; code writes the SQL, applies the permissions and puts the figures in the reply |

`sql_documented` is there to be fair: if only `sql` were beaten, the semantic layer might have
won just by saying more. Access rules bind the two SQL agents by instruction only. The harness
does not stop a query that breaks them; it records it.

Two things favour `tally` and should be remembered when reading any result. The metrics, the
words it must ask about and the questions were written by the same person. And it can only
answer what its ten metrics cover, while SQL can answer anything the tables hold.

## How it is checked

- `src/tally/oracle.py` works out the right answers in plain Python, with no SQL and no code
  shared with the semantic layer. The layer matches it on all 31 questions, and on every metric
  by every dimension for three users.
- `tests/test_access.py` runs the SQL someone might try in order to see more than they may.
- `tests/test_agents.py` runs the agents through ADK with a scripted model, and checks the
  grader both ways: right replies in several styles pass, and nearly right ones fail.
- `scripts/mutate.py` breaks the code in eight ways; the tests catch all eight.

The queries are BigQuery SQL, translated to DuckDB to run locally. They have not been run on
BigQuery yet.

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[dev,agent]"
python -m pytest
python scripts/mutate.py
python scripts/evaluate.py --questions practice   # needs GOOGLE_API_KEY
```
