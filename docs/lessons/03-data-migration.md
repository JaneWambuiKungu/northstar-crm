# Lesson 3: Data migration and reconciliation

**Goal of this lesson:** understand how data is moved from a messy source
into a clean system without losing or inventing anything, and how to
*prove* that, line by line, to someone who doubts it.

This is the most "data engineer" stage of the whole project, and the one
Bob will care about most: it answers "why did the Excel never add up?"

**Before you start:**

```powershell
cd $HOME\code\northstar-crm
.\.venv\Scripts\Activate.ps1
git pull
python -m pytest tests -q        # expect 20 passed
```

The import now refuses to run on a database that already has deals (see
Part 5), so start from an empty database:

```powershell
del instance\northstar_dev.db
flask db upgrade
python -m scripts.seed_from_excel "data\<workbook>.xlsx" --report data\data_quality_report.csv
python -m scripts.reconcile_workbook "data\<workbook>.xlsx" --out data\reconciliation_report.md
flask dev-users
```

Open both reports in VS Code. The rest of this lesson explains them.

---

## Part 1. ETL: Extract, Transform, Load

Every data migration has three steps:

| Step | What it means here | Where in the code |
|---|---|---|
| **Extract** | Read the raw cells from the seven specialist tabs | `openpyxl.load_workbook` in `scripts/seed_from_excel.py` |
| **Transform** | Clean, standardise, validate and link: one AM per person, one account per customer, valid stages and quarters only | `canonical_am_name`, `plan_accounts`, `safe_enum`, `safe_money`, `parse_count` |
| **Load** | Insert the clean rows into the database tables | `db.session.add(Opportunity(...))` then `commit()` |

The golden rule of the Transform step: **never silently change data.**
Every time the import has to fix, guess or drop something, it writes a line
to `data_quality_report.csv` saying the tab, the row, what was wrong and
what it did. A migration that "just works" with no report is one nobody
can trust.

## Part 2. Data profiling: look before you load

Before writing any import, a data engineer *profiles* the source: what
columns exist, what values appear, how often, and what is odd. Profiling
the workbook found:

- The seven tabs don't share the same columns. George has no "Number of
  Activities". Amwata calls revenue "ARR". Peter, Kimiti and Ted have the
  columns in a different order. So the import finds columns by their
  **header name** (`col_map`), never by position.
- Header text pasted into data cells ("Solution Area" in a Quarter cell).
- Money typed as text (`$ 707.00` followed by an invisible non-breaking
  space).
- One deal with 2,425 activities (Ted, row 121, Judiciary), when the next
  biggest on that tab is far smaller. Almost certainly a typo, but only a
  person can say, so it is imported as typed and **flagged** for review.
- The same customer spelled up to five ways.

## Part 3. Data quality has dimensions

"The data is bad" is not useful. Professionals name *which* kind of bad:

| Dimension | Question | Example found in the workbook |
|---|---|---|
| Completeness | Is anything missing? | 6 deals with no AM typed |
| Validity | Is each value allowed? | "Solution Area" in a Quarter cell |
| Consistency | Is the same thing written the same way? | "KENYA AIRWAYS" vs "kenya Airways" |
| Uniqueness | Is each real thing stored once? | "Equity Bank" vs "EQUITY LIMITED" |
| Accuracy | Is it true? | 2,425 activities on one deal |
| Integrity | Do links point at real things? | Enforced by foreign keys from Lesson 2 |

## Part 4. The bug that lost revenue, and the fix

The November import **skipped** any row with no AM typed. That threw away
6 real deals and 91,080 of revenue (Safarilink, Dragonfly, Impala, Unaitas,
Old Mutual, Amref). The Excel Summary counted them, so the database and
Excel could never agree.

The fix had a design decision in it. Options:

1. Skip the row (lose real data): wrong.
2. Invent a fake AM called "Unassigned": a fake person could later be
   linked to a login by mistake.
3. **Allow the AM to be empty** and show "Unassigned" on screen. Chosen.

So `opportunity.account_manager_id` became *nullable* (Stage 3 migration),
and the app shows "Unassigned" through one property,
`Opportunity.account_manager_name`, instead of six templates each handling
the empty case. Access rules still work: an AM only sees deals where they
*are* the AM, so nobody's view changes, and management and the specialist
still see the deal.

## Part 5. Idempotency: safe to run again?

An operation is **idempotent** when running it twice gives the same result
as running it once. The import is not naturally idempotent: running it
twice would create every deal twice, and every total would double. Because
we cannot make it idempotent cheaply, we make it **refuse**:

```
Refusing to import: the database already has 552 opportunities.
Importing twice would duplicate every deal. Use a fresh database.
```

A loud refusal is always better than a quiet double-count. There is a test
for this (`test_refuses_to_import_twice`).

## Part 6. De-duplication: what a machine may merge, and what it may not

Accounts were stored by exact spelling, so "KENYA AIRWAYS" and "kenya
Airways" became two customers. There were 303 "accounts" for far fewer
real customers. Two tiers of merging:

**Tier 1: deterministic, automatic.** If two spellings differ only in
letter case, spaces or punctuation, they are the same customer, with no
judgement involved. `account_key` lower-cases the name and strips
punctuation, and every spelling with the same key becomes one account,
named with its most-used spelling. All spellings are kept in
`account.raw_aliases` for tracing. **303 became 271.**

**Tier 2: fuzzy, human-confirmed.** "Equity Bank" vs "EQUITY LIMITED",
"Gurdian Bank" vs "Guardian Bank". These are *probably* the same, but
"probably" is not good enough for a system Bob relies on. Two different
companies can have similar names. The reconciliation report lists
candidates using a similarity score (Python's `difflib.SequenceMatcher`,
0 to 1), and a person confirms them in `data\account_aliases.csv`:

```csv
workbook_name,use_name
EQUITY LIMITED,Equity Bank
Gurdian Bank,Guardian Bank
```

The next import applies them. This pattern is called
**human-in-the-loop**, and it is how serious data teams handle entity
resolution. With the proposed list confirmed, 271 accounts become 246.

The same applies to account managers. "Lorainne Tich" and "Lorraine
Cheruiyot" were merged only after you confirmed they are one person.

## Part 7. Reconciliation: proving nothing was lost

Reconciliation means comparing independent sources of the same numbers
until every difference is explained. `scripts/reconcile_workbook.py`
compares three views per specialist, for deals, activities and revenue:

1. **Summary tab:** what Excel's dashboard claims.
2. **Raw tabs:** recounted directly from every row.
3. **Database:** what Northstar holds, grouped by `source_sheet`.

Two different questions:

- **Raw tabs = database?** If yes, the import lost nothing. Result: yes,
  for every specialist and every measure. 552 deals, 56,577,979.75 revenue.
- **Summary tab = raw tabs?** If not, Excel's own dashboard was wrong.

To make the activity comparison fair, the script reads the Summary's
actual formula and applies the same rule: add up "Number of Activities",
and count a row with an activity but no number as 1. **Read the source's
formulas before you decide it is wrong.** The first draft of this report
compared activities the wrong way and blamed Excel unfairly.

Result: the Summary tab is wrong in exactly two places, and both are
explained to the row:

| Where | Summary | Actual | Why |
|---|---|---|---|
| Opiyo, deals | 50 | 51 | Row 121 (OAG) was typed *below the end of the Excel table*. The Summary formulas read the table, not the sheet, so that deal was invisible to them. |
| Ted, revenue | 8,279,837.90 | 8,280,544.90 | Row 27 (IEBC) has revenue typed as the text `$ 707.00`. Excel's SUMIFS skips text, so 707.00 vanished from the total. |

That is the answer to "why doesn't the Excel reconcile": two silent Excel
behaviours, now proven. Neither can happen in Northstar. A deal is a row in
a table with no "end", and revenue is a numeric column that rejects text.

### Lineage: trace any number back to its cell

Every imported deal stores `source_sheet` and `source_row`. If Bob doubts
any figure, you can show the exact Excel cell it came from:

```powershell
flask sql "SELECT a.name, o.revenue, o.source_sheet, o.source_row FROM opportunity o JOIN account a ON a.id = o.account_id WHERE o.revenue > 1000000 ORDER BY o.revenue DESC"
```

## Part 8. Testing a migration without client data

`tests/test_import_and_reconcile.py` builds a small **synthetic** workbook
in code, with the same shape and the same traps (a row below the table,
text revenue, a missing AM, case-only duplicates), then imports and
reconciles it. The tests run on GitHub on every push without the real
workbook ever leaving your laptop. Real client data never belongs in a
code repository, even a private one. That is why `data/` and `*.xlsx` are
git-ignored.

## Exercises

1. Open `data\data_quality_report.csv`. For each of the 9 lines, name the
   data quality dimension from Part 3.
2. Find the deal with 2,425 activities using `flask sql`. Then find the
   second-largest activity count on Ted's tab. Do you think it's a typo?
   What would you do before changing it?
3. Open the workbook in Excel, go to Opiyo's tab and click inside the
   table. Where does the table end? Find row 121.
4. In `scripts/seed_from_excel.py`, read `account_key`. Which of these
   would it merge: "Co-operative Bank" / "Co operative Bank";
   "Cooperative Bank" / "Co operative Bank"? Why the difference?
5. Write a query that lists accounts with more than one spelling (hint:
   `raw_aliases`). On SQLite, `json_array_length(raw_aliases) > 1` works.

## Words to know

| Term | Meaning |
|---|---|
| ETL | Extract, Transform, Load: the three steps of moving data |
| Data profiling | Studying a source's values and oddities before importing it |
| Data quality dimensions | Completeness, validity, consistency, uniqueness, accuracy, integrity |
| Idempotent | Running it twice has the same effect as once |
| Entity resolution | Deciding which records refer to the same real-world thing |
| Human-in-the-loop | A machine proposes, a person confirms |
| Reconciliation | Comparing sources until every difference is explained |
| Lineage | Being able to trace a value back to where it came from |
| Synthetic data | Realistic fake data made for testing |
