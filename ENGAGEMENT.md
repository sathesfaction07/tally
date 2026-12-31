# Engagement readout: Tally

The customer is a composite: a retailer whose executives want to ask for numbers in plain words.
The data is synthetic and the rollout has not happened. The measurements are real.

## What they asked for, and what they need

**The ask:** "Put a chatbot on our warehouse."

**What they need:** one answer per question, and only the answers each person may see. On this
data a model writing its own SQL gave a wrong figure for 29 of 31 numeric questions, in fluent
sentences. A wrong number that looks right is worse than no chatbot.

| Found | What it means |
|:--|:--|
| Writing the definitions down took the same model from 8 to 39 of 46 | Agree the definitions first. It helps even if nothing else is built |
| Code that writes the SQL and the figures took it to 45 | Worth it for the measures people ask for every week; the gain is in trust more than in score |
| The documented SQL agent showed two managers figures they may not see | Permissions belong in the query path, not in the prompt |
| It retyped a correct result wrongly, twice in two runs | Figures should go from the database to the reader without a model in between |
| Our own prompt example cost the baseline 7 questions | Small wording in a prompt can decide an evaluation. Test the baseline as hard as the product |

**Deliberately not built:** free SQL as a fallback when no metric fits. It would bring back the
wrong figures exactly where nobody has checked the definition.

## Proof

| Claim | Evidence |
|:--|:--|
| 45, 39 and 8 of 46 | `reports/results.md`, scored by code against an oracle that shares no code with Tally |
| It holds when asked again | 45, 38 and 10 in a second run, after fixes (`reports/second-run/results.md`). Tally got the same 45 right both times; 9 of the documented agent's answers changed between right and wrong |
| Nothing leaked through Tally | 0 of 46 in the run, and `tests/test_access.py` attacks the layer directly. A later reading found one way past it, for SQL written by hand; it is closed and tested |
| The baseline got a fair chance | Every definition in its prompt; a run that misled it was found, fixed and repeated |

## Rollout

| Phase | What happens | Move on when |
|:--|:--|:--|
| 1. Agree | Finance and sales sign off ten definitions and the vague words | Every metric has a named owner |
| 2. Shadow | Analysts ask it what they are already asked, and compare | Four weeks with no unexplained difference |
| 3. Managers | Regional managers, who see only their own regions | No permission incident, and the questions it declined have been read |
| 4. Executives | Everyone else | - |

**Watch:** the share of questions it declines because no metric covers them. That list decides which
metric to add next.

## Risks

- **It only knows its ten metrics.** People stop asking if it declines too often.
- **The scores are from DuckDB.** The queries and the permission rules have since passed the same
  tests on real BigQuery, but the agents haven't been scored there, and fixes made on
  29 December 2026 have run on DuckDB only.
- **A partial answer can pass for a full one.** Every partial reply names its regions; its one miss
  shows that this is not always enough.

## Feedback for the product team

- **Tool results need a way to reach the reply unchanged.** The model retyped correct results
  wrongly. We pass a result id and let code fill in the figures; that could be built in.
- **Service errors were common on the free tier.** Our runner starts the question over each time,
  so a busy period costs daily quota.
