# Lesson 2: The data model

**Goal of this lesson:** understand how Northstar stores its data, read
and write SQL queries against it, and understand migrations: the safe way
to change a live database's structure.

**Before you start:** finish Lesson 1, so the app runs on your laptop with
the workbook imported. Then pull this stage's changes and update your
database:

```powershell
cd $HOME\code\northstar-crm
.\.venv\Scripts\Activate.ps1
git pull
flask db upgrade
python -m pytest tests -q      # expect 14 passed
```

---

## Part 1. Why a database, and not a spreadsheet

The workbook stored the same *kind* of thing (a deal) in seven places, one
tab per specialist, each with slightly different columns. Three problems
follow from that, and you have seen all of them:

1. **No single truth.** A total has to be rebuilt by hand from seven tabs,
   so it drifts.
2. **No rules.** Any cell accepts anything. That is how AM names ended up in
   the Quarter column and "Lorainne Tich" became a different person from
   "Lorraine Cheruiyot".
3. **No history.** When a value changes, the old one is gone, along with
   who changed it and when.

A **relational database** fixes all three. Data lives in **tables**. Each
table holds one kind of thing, each **row** is one of those things, and
each **column** has a fixed type and rules that the database itself
enforces.

## Part 2. The tables and how they connect

```mermaid
erDiagram
    SOLUTION_AREA ||--o{ OPPORTUNITY : "classifies"
    SPECIALIST ||--o{ OPPORTUNITY : "works"
    SPECIALIST }o--o{ SOLUTION_AREA : "covers (specialist_solution_area)"
    ACCOUNT_MANAGER ||--o{ OPPORTUNITY : "owns"
    ACCOUNT ||--o{ OPPORTUNITY : "has"
    TARGET_STREAM |o--o{ OPPORTUNITY : "counts toward"
    OPPORTUNITY ||--o{ ACTIVITY_LOG : "history of work done"
    OPPORTUNITY ||--o{ PLANNED_ACTIVITY : "work coming up"
    ACTIVITY_LOG |o--o| PLANNED_ACTIVITY : "completes"
    OPPORTUNITY |o--o{ TASK : "related to"
    ACCOUNT |o--o{ TASK : "related to"
    APP_USER ||--o{ TASK : "assigned"
    APP_USER ||--o{ ACTIVITY_LOG : "completed by"
    APP_USER |o--o{ FIELD_CHANGE : "changed by"
    APP_USER }o--o| SPECIALIST : "is"
    APP_USER }o--o| ACCOUNT_MANAGER : "is"
```

Read `||--o{` as "one ... to many". For example, one account has many
opportunities, and each opportunity belongs to exactly one account.

| Table | One row is | Rows after import |
|---|---|---|
| `opportunity` | one deal on one account | 546 |
| `account` | one customer | 303 |
| `account_manager` | one real AM (name variants merged) | 14 |
| `specialist` | one solution specialist | 7 |
| `solution_area` | AI, Security, Azure, ... | 8 |
| `activity_log` | one piece of work done (a TOR, a demo), with who and when | grows forever |
| `planned_activity` | one piece of work scheduled, with its due date | new in stage 2 |
| `task` | one to-do for one person, usually an AM | new in stage 2 |
| `field_change` | one field changed on one record: old value, new value, who, when | new in stage 2 |
| `app_user` | one person who can sign in | one per staff member |

### Keys: how rows point at each other

- Every table has a **primary key** column, `id`, a number unique within
  that table. Opportunity 98 is always opportunity 98.
- A **foreign key** is a column that holds another table's primary key.
  `opportunity.account_id = 17` means "this deal belongs to account 17".
  The database refuses an `account_id` that does not exist, so a deal can
  never point at a customer that isn't there.
- Many-to-many links need a **junction table**. One specialist can cover
  several areas (Mary covers AI and FastTrack), and one area could have
  several specialists. `specialist_solution_area` holds one row per pair.

This is **normalisation**: store each fact once, and point at it. The
account's name lives in one row of `account`. Rename the customer once and
every deal shows the new name, instead of 40 cells to find and fix.

## Part 3. Speaking SQL

**SQL** is the language for asking a database questions. Northstar has a
read-only helper that runs a query and prints a table. It refuses
anything that could change data, so you can experiment freely:

```powershell
flask sql "SELECT name FROM solution_area ORDER BY name"
```

The shape of almost every question:

```sql
SELECT   the columns you want
FROM     the main table
JOIN     other tables, ON how they connect (the foreign key)
WHERE    which rows to keep
GROUP BY how to bucket rows for totals
ORDER BY how to sort
```

Deals and revenue by solution area:

```powershell
flask sql "SELECT sa.name AS area, COUNT(*) AS deals, SUM(o.revenue) AS revenue FROM opportunity o JOIN solution_area sa ON sa.id = o.solution_area_id GROUP BY sa.name ORDER BY deals DESC"
```

When this lesson was written it returned the following. Your numbers
should match exactly, because you imported the same workbook:

| area | deals | revenue |
|---|---|---|
| Security | 182 | 8,280,544.90 |
| AI | 89 | 3,391,503.58 |
| AWS | 71 | 3,134,664.78 |
| Azure | 64 | 3,494,469.04 |
| Messaging & Applications | 62 | 16,747,492.14 |
| Infra | 51 | 21,245,804.07 |
| Datacentre | 26 | 117,421.24 |
| FastTrack | 1 | 75,000.00 |

Mary saw 90 deals in Lesson 1: 89 AI plus 1 FastTrack. The numbers agree,
because there is only one copy of the data.

## Part 4. Three new tables, and the thinking behind them

### `planned_activity`: work that is coming up

`activity_log` records what *happened* and is never edited, like a bank
statement. Management also needs what is *coming*: "TOR with the bank due
15 January". That is a different fact with a different life, so it gets
its own table rather than a "status" column on the log:

- It has a `planned_for` date, so "overdue" is a simple question: open
  and `planned_for` is before today.
- When the work is done, an `activity_log` row is written and its id is
  stored in `completed_log_id`. Planned date vs actual date is then one
  join away, which is exactly what Bob wants to see.

### `task`: account managers' to-dos

A task belongs to one person (`assigned_to_user_id`) and can be tied to a
deal, an account, or nothing (a personal reminder). Both links are
optional foreign keys (`nullable=True`).

### `field_change`: who changed what, and when

Every time a tracked field changes, one row is written with the old value,
the new value, the user and the time. The key design decision is **where**
that happens. If every screen had to remember to write history, one day
one would forget. Instead, `app/audit.py` hooks into the database session
itself (SQLAlchemy's `before_flush` event, which fires just before data is
saved). Every screen, every API call and every script is covered,
including ones not written yet.

Try it. Sign in locally as Mary, drag one of her deals to another column
on the Pipeline board, then:

```powershell
flask sql "SELECT table_name, record_id, field_name, old_value, new_value, changed_at FROM field_change ORDER BY id DESC"
```

## Part 5. Migrations: changing a live database safely

In Azure, the database will be full of real data while the code keeps
changing. You cannot delete and recreate it. A **migration** is a small,
numbered script that moves the structure forward one step, and knows how
to step back:

```
migrations/versions/
  02d1a8975ffc_initial_schema.py              step 1: the first tables
  1ba040e554e0_add_stage_change_...py         step 2: two new list values
  f5831061f864_stage_2_planned_activities...  step 3: this stage
```

Each file has an `upgrade()` and a `downgrade()`, and names the step
before it (`down_revision`), forming a chain. The database remembers which
step it is on, in a table called `alembic_version`:

```powershell
flask sql "SELECT * FROM alembic_version"
flask db history
```

The workflow, which you will use for the rest of your career:

1. Change the models in `app/models.py`.
2. `flask db migrate -m "what changed"`: the tool compares models to the
   database and **drafts** a migration.
3. **Read and fix the draft.** It is a draft, not the answer (see Part 6).
4. `flask db upgrade` to apply it, `flask db downgrade` to undo it. Test both.
5. Commit the migration with the model change, so code and database
   structure always travel together.

## Part 6. Two real bugs from this stage, and what they teach

These were caught by testing, before any user saw them. Professionals are
not people who never make these mistakes. They are people whose process
catches them.

**1. The draft migration would have crashed on Azure.** The laptop uses
SQLite and Azure uses Postgres. Postgres stores a fixed list of values,
like the activity types, as a named **enum type**, and the
`activitytype` type already existed. The draft tried to create it again,
which Postgres rejects. SQLite has no such types, so on the laptop it
looked fine. The fix was `create_type=False` in the migration. The lesson:
**test against the same database engine as production.** From this stage,
every migration is run up, down and up again on a real Postgres 16 before
it is committed, and `flask db check` confirms the models and database
match.

**2. History showed "None -> 5,000,000" instead of "2,000,000 -> 5,000,000".**
After saving, SQLAlchemy forgets loaded values to stay accurate, so when a
field changed it no longer knew the old one. The fix
(`_enable_active_history` in `app/audit.py`) tells it to load the old value
first, for tracked fields only. A test now proves both values are recorded
(`tests/test_stage2_model.py`).

## Exercises

1. Write a query that lists each account manager with their number of
   deals, largest first. Hint: join `opportunity` to `account_manager` and
   `GROUP BY canonical_name`.
2. Which accounts have deals with more than one specialist? Hint:
   `COUNT(DISTINCT o.specialist_id) > 1` goes in a `HAVING` clause, which
   filters after grouping, where `WHERE` filters before.
3. In `app/models.py`, find the line that stops the same activity being
   logged twice from a double-click. What is that kind of rule called?
4. Run `flask db downgrade 1ba040e554e0`, then `flask sql "SELECT * FROM task"`.
   What happens, and why? Then run `flask db upgrade` to put it back.
5. Explain to an imaginary Bob, in three sentences, why `field_change` is
   filled by a database hook and not by each screen.

## Words to know

| Term | Meaning |
|---|---|
| Table / row / column | A kind of thing / one of them / one fact about it |
| Primary key | The column that uniquely identifies a row (`id`) |
| Foreign key | A column holding another table's primary key, enforced by the database |
| Junction table | A table of pairs that links two tables many-to-many |
| Normalisation | Storing each fact once and pointing at it |
| JOIN | Combining rows from two tables through a key |
| GROUP BY / HAVING | Bucket rows for totals / filter the buckets |
| Constraint | A rule the database enforces (unique, not null, foreign key) |
| Enum | A column limited to a fixed list of values |
| ORM | Object-relational mapper: Python classes that stand for tables (SQLAlchemy) |
| Migration | A numbered, reversible script that changes the database structure |
| Audit trail | A record of who did what and when, that cannot be edited |
