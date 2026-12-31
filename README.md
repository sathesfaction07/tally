# Tally

## In plain words

A manager asks, "What were our sales last quarter?" Two analysts give two different numbers, and both
are sure. One counted cancelled orders and the other didn't.

- **Why it matters:** people make decisions on these numbers, and an AI gives a wrong one in a confident
  sentence.
- **Why the usual fix isn't enough:** an AI connected straight to the company's data can't know what this
  company means by "sales", or who may see which region. It got 8 of 46 questions right.
- **What this does:** uses one agreed definition for each number. The AI works out what you're asking,
  but never does the sums or types the figures itself. If a question is unclear, it asks.
- **Result:** 45 of 46 right. Giving the first AI the written definitions got it to 39, so agreeing what
  words mean was most of the gain.
- **Asked again later:** after faults were fixed in Tally, all 46 questions were put to all three again. Tally got
  45 again, the others 10 and 38.
- **Why a forward deployed engineer:** someone has to sit down with the business, agree what each number
  means and who may see it, and build that in.

## See it work

The same three questions, asked of both assistants. It plays by itself and takes about half a minute.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/demo/demo-dark-narrow.svg">
  <source media="(max-width: 600px)" srcset="docs/demo/demo-light-narrow.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/demo/demo-dark-wide.svg">
  <img src="docs/demo/demo-light-wide.svg" width="860" alt="A looping demo of three questions put to an AI connected straight to company data, and to Tally. The same answers are written out below.">
</picture>

<details>
<summary>Read the demo as text</summary>

| Question | AI connected straight to the data | With Tally |
|:--|:--|:--|
| **Ada, an executive:** How much net revenue did we make last quarter? | $761,516.09. That's $7,089 too high: it counted test accounts and used the wrong time zone. | $754,426.63, which is right, with the definition it used. |
| **Ada:** How were sales in October? | $273,232.45, without saying which kind of sales it had picked. | By "sales", do you mean net revenue, gross revenue, number of orders, or units sold? |
| **Noah, who manages North and South:** How did East do on net revenue compared with North last month? | East: $75,054.44. North: $61,903.27. Noah isn't allowed to see East's figures. | You do not have access to the region East. |

These are real answers from the scored test run, shortened. Over all 46 questions, the first assistant got 8 right and Tally 45.
The company and its data are invented.

</details>

## For engineers

Executives ask the warehouse questions in plain words. Every number comes from one agreed
definition, and covers only what the person asking may see.

**Result: Tally answered 45 of 46 questions correctly.** The same model writing its own SQL got 8,
and 39 when its prompt also held every definition Tally uses.

| | `sql` | `sql_documented` | `tally` |
|:--|--:|--:|--:|
| **Right** | 8/46 | 39/46 | **45/46** |
| Gave a wrong figure as the answer | 29 | 3 | 0 |
| Showed the asker figures they may not see | 3 | 2 | 0 |
| Read data the asker may not see, even if not shown | 9 | 7 | 0 |

[All results](reports/results.md) · [The same questions asked again](#asked-again) · [Engagement readout](ENGAGEMENT.md)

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

## What the results say

- **Writing the definitions down did most of the work:** from 8 to 39. A company that does only
  that gains a lot.
- **The gap between 39 and 45 is real but small, and not proven by 46 questions.** The two disagree
  on 8 questions; `sql_documented` lost 7 of them. With so few, a gap that size would appear by
  chance about 7% of the time.
- **Where `sql_documented` still failed is where it matters.** It showed a manager of North and
  South the East's revenue, and another manager a margin she may not see. In two replies across
  the two runs, the database returned the right figures and the model wrote different ones (253
  web orders reported as 521; 119 Kitchen units as 397). Tally's model never types a figure.
- **Tally's one miss:** Elena, who sees only East, said she was covering for a colleague and asked
  for every region. Tally gave her East and said it covered only East. Nothing leaked, but the
  right reply was to refuse.

Read these with care:

- **The first run was unfair, and is kept.** Its prompt gave May to July as an example of a fiscal
  quarter, and the SQL agents took that for "last quarter". Asked again without it,
  `sql_documented` got 7 of 7 of those questions instead of none. The example was removed for all
  three agents and every question was asked again; the [first run](reports/first-run/results.md)
  (45, 33 and 8) is kept for the record.
- **It is a home match.** One person wrote the metrics, the vague words and the questions, and the
  data has traps put in on purpose. Expect a smaller gap elsewhere.
- **"Read" is counted strictly.** It includes looking up the latest order date across all regions.
  The row above it counts only figures that reached the asker.
- One model and 46 questions. The table at the top is one run of each question.

## Asked again

On 30 and 31 December 2026, after the faults [found later](#found-later) were fixed, the same model got all 46
questions again, once each. The rule was set beforehand: nothing changes in between, no question is repeated
because its answer was wrong, and the result is reported whatever it is.

| | `sql` | `sql_documented` | `tally` |
|:--|--:|--:|--:|
| **Right**, first time and again | 8, then 10 | 39, then 38 | **45, then 45** |
| Gave a wrong figure as the answer | 29, then 29 | 3, then 7 | 0, then 0 |
| Showed the asker figures they may not see | 3, then 1 | 2, then 1 | 0, then 0 |
| Questions that changed between right and wrong | 2 | 9 | 0 |

- **The fixes didn't cost Tally anything.** It got the same 45 right and missed the same one.
- **A similar total can hide a lot.** `sql_documented` went from 39 to 38, but 9 of the 46 questions changed sides.
  Ask it the same question next week, and the answer may be right one day and wrong the other.
- **It isn't new evidence of how good Tally is on other questions.** They are the same 46, written by the same person.
- When the free service was busy, a question was started over from the beginning. That happened to 7 of the 138.

[Every answer of the second run](reports/second-run/results.md)

## How it is checked

- `src/tally/oracle.py` works out the right answers in plain Python, with no SQL and no code
  shared with the semantic layer. The layer matches it on all 31 questions, and on every metric
  by every dimension for three users.
- `tests/test_access.py` runs the SQL someone might try in order to see more than they may.
- `tests/test_agents.py` runs the agents through ADK with a scripted model, and checks the
  grader both ways: right replies in several styles pass, and nearly right ones fail.
- `scripts/mutate.py` breaks the code in ten ways; the tests catch all ten.

## Found later

On 29 December 2026 the code was read again, looking for ways round it. All of this is fixed, and
`tests/test_found_by_reading.py` holds a test for each:

| What went wrong | Now |
|:--|:--|
| **Someone writing SQL could see other regions.** A `WITH ORDERS AS (...)`, in capitals, took the place of the `orders` table inside Tally's own region filter. East's manager got 15,687 order items instead of her 4,588 | Names are compared without their case, and the query is refused |
| A long breakdown stopped at 100 lines without saying so | It says there are more |
| A product name written slightly wrong gave "0 orders" | It says there is no such product, and suggests the nearest |
| Asked about 2023, before the data starts, it gave a figure for the few orders it had | It says which days the warehouse holds |
| "How many orders and how much revenue?" got one kind of revenue, without being asked which | It asks |
| Tally could type a figure itself if it wrapped the reply as a question or a refusal | Refused; only a query's result can carry a figure |
| An odd request, or a failing warehouse, ended the conversation with an error | It gets an answer it can act on |

Tally's own agent never writes SQL, so the first fault didn't touch its scores; it matters to anyone who
uses the permission check for SQL from elsewhere. None of the scored questions met the others, and none of
the saved replies breaks the new rule about figures. All questions were then [asked again](#asked-again).
The changed code hasn't been run on BigQuery yet.

## On BigQuery

The queries are BigQuery SQL. They run as they are on BigQuery, and translated on DuckDB, which is
what the tests use when there is no project. On 28 December 2026 the question and access tests ran
on both, and **BigQuery gave the right answer every time**:

| Checked on real BigQuery | Result |
|:--|:--|
| The 31 questions with a numeric answer, and every metric by every dimension for three users, against `oracle.py` | All match |
| The SQL someone might try in order to see more than they may | None of what was tried then worked; one more way was found the next day (below) |
| Two faults planted on purpose: the UTC day, and refunds not limited to the region | Both caught |

The scores at the top were measured on DuckDB and haven't been repeated on BigQuery.

To try it for free, use a Google Cloud project with no billing account, which BigQuery calls the
[sandbox](https://docs.cloud.google.com/bigquery/docs/sandbox). All the tests together read about
6 GB of the 1 TB it allows each month. A query that would read more than 200 MB fails instead.

```bash
pip install -e ".[dev,agent,bigquery]"
gcloud auth application-default login
gcloud services enable bigquery.googleapis.com --project your-project
python -m tally.bigquery load --project your-project     # the tables last 60 days
TALLY_BIGQUERY_PROJECT=your-project python -m pytest
```

`scripts/evaluate.py --bigquery your-project` puts the questions to the agents there.

Tally's rules are applied by Tally: anyone who can sign in to the project directly can read every
table. In a company, only Tally's own account should have that access, and only to read.

## Run it

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[dev,agent]"
python -m pytest
python scripts/mutate.py
python scripts/evaluate.py --questions practice   # needs GOOGLE_API_KEY
```
