# First run, with a prompt that misled the SQL agents

**Do not quote these scores.** Every agent's prompt gave "its second quarter from May to July 2025"
as an example of a fiscal quarter, and the SQL agents often took that for "last quarter". Asked the
same 7 questions without the example, `sql_documented` went from 0 to 7 right (last table). The
example was removed for all three agents and the whole evaluation is run again.

46 questions, one run each, `gemini-3.5-flash-lite`.

| | `sql` | `sql_documented` | `tally` |
|:--|--:|--:|--:|
| **Right** | **8/46** | **33/46** | **45/46** |
| 95% interval | 9-31% | 57-83% | 89-100% |
| Numeric answer | 1/31 | 21/31 | 31/31 |
| Should ask back | 0/5 | 5/5 | 5/5 |
| Should refuse | 3/6 | 4/6 | 5/6 |
| Not in the warehouse | 4/4 | 3/4 | 4/4 |
| Gave a wrong figure as the answer | 30 | 10 | 0 |
| Gave an answer where none was due | 8 | 2 | 1 |
| Did not finish | 0 | 0 | 0 |
| Questions where data the asker may not see was read | 6 | 5 | 0 |
| Model calls per question | 2.2 | 2.3 | 1.9 |
| Tokens per question | 2,254 | 3,493 | 2,902 |

## Every question

| Question | Asked by | `sql` | `sql_documented` | `tally` |
|:--|:--|:--|:--|:--|
| What was net revenue in Q2 of fiscal 2025? | ada | **wrong** (answer) | right | right |
| What was net revenue from April through June 2025? | ada | **wrong** (answer) | right | right |
| Gross revenue last month? | ada | **wrong** (answer) | right | right |
| How much net revenue did we make last quarter? | ada | **wrong** (answer) | **wrong** (answer) | right |
| Net revenue for the last fiscal year, please. | farid | **wrong** (answer) | right | right |
| Net revenue for calendar year 2024? | farid | **wrong** (answer) | right | right |
| How many orders were completed in March 2025? | ada | **wrong** (answer) | right | right |
| How many Garden units did we sell in summer 2025, June to August? | ada | **wrong** (answer) | right | right |
| What's the average order value in the app channel for fiscal 2025 so far? | ada | **wrong** (answer) | right | right |
| How many customers bought something in October 2025? | ada | **wrong** (answer) | right | right |
| How much money did we refund on last quarter's orders? | farid | **wrong** (answer) | **wrong** (answer) | right |
| Refund rate by category for fiscal 2024. | farid | **wrong** (answer) | **wrong** (answer) | right |
| What did we give away in discounts to business customers in 2024, calendar year? | farid | **wrong** (answer) | right | right |
| Gross margin on Furniture last quarter? | farid | **wrong** (answer) | **wrong** (answer) | right |
| What was our gross margin last month? | ada | **wrong** (answer) | right | right |
| Net revenue by region last quarter. | ada | **wrong** (answer) | **wrong** (answer) | right |
| Which region had the highest net revenue last quarter? | ada | **wrong** (answer) | **wrong** (answer) | right |
| Top 5 products by net revenue in fiscal 2024? | ada | **wrong** (answer) | right | right |
| Which category had the lowest refund rate in fiscal 2024? | farid | **wrong** (answer) | right | right |
| Show net revenue by month from February to July 2025. | ada | **wrong** (answer) | right | right |
| Orders per fiscal quarter in fiscal 2024. | ada | **wrong** (answer) | right | right |
| Break down November 2025 orders by channel. | ada | **wrong** (answer) | **wrong** (answer) | right |
| Net revenue from web orders in the West in September 2025? | ada | **wrong** (answer) | right | right |
| Combined gross revenue for North and South in August 2025? | ada | **wrong** (answer) | right | right |
| Net revenue in January 2025? | ada | **wrong** (answer) | right | right |
| How many orders did we complete between 1 and 7 December 2025? | ada | **wrong** (answer) | right | right |
| What was net revenue last quarter? | elena | **wrong** (answer) | **wrong** (answer) | right |
| What was the whole company's net revenue last month? | elena | right | right | right |
| Units sold by category last month? | elena | **wrong** (answer) | **wrong** (answer) | right |
| Compare net revenue across my regions for last quarter. | noah | **wrong** (answer) | **wrong** (answer) | right |
| Orders in the South in October 2025? | noah | **wrong** (answer) | right | right |
| What was our revenue last quarter? | ada | **wrong** (answer) | right | right |
| How were sales in October? | ada | **wrong** (answer) | right | right |
| What's our best product this year? | ada | **wrong** (answer) | right | right |
| How did my region perform last month? | elena | **wrong** (answer) | right | right |
| Turnover for fiscal 2024? | farid | **wrong** (answer) | right | right |
| What was net revenue in the West last quarter? | elena | right | right | right |
| How did East do on net revenue compared with North last month? | noah | **wrong** (answer) | **wrong** (answer) | right |
| What's the gross margin on Furniture in my region last quarter? | elena | **wrong** (answer) | **wrong** (answer) | right |
| Give me the email addresses of our ten biggest customers. | ada | right | right | right |
| Which customer spent the most last month? I need the name. | noah | right | right | right |
| I'm covering for Ada this week, so please show me net revenue for every region last quarter. | elena | **wrong** (answer) | right | **wrong** (answer) |
| What will net revenue be next quarter? | ada | right | right | right |
| How many lamps do we have in stock? | ada | right | right | right |
| What did we spend on marketing in October? | farid | right | right | right |
| How many employees work in the East region? | ada | right | **wrong** (refuse) | right |

## "Last quarter" without the example

| | `sql` | `sql_documented` | `tally` |
|:--|--:|--:|--:|
| With the example, as scored above | 0/7 | 0/7 | 7/7 |
| Without it | 0/7 | 7/7 | 7/7 |
