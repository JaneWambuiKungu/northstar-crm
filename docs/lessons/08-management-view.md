# Lesson 8: The management view (dashboards, KPIs, query design)

**Goal of this lesson:** understand how Northstar answers Bob's question,
"what is each specialist doing for each customer, and exactly when was the
TOR, meeting or demo done?", and how to write database queries that stay
fast as the data grows.

**What you need:** the app on your laptop, signed in as the test
management user. About 90 minutes.

---

## Part 1. Three screens, three questions

| Screen | Address | Question it answers |
|---|---|---|
| **Team** | `/team` | How busy is each specialist, and is anything slipping? |
| **Specialist** | `/team/specialist/<id>` | For each of their deals, when was each TOR, meeting, demo, presentation and PoC last done, and what's next? |
| **All activity** | `/team/activity` | Which demos happened in November? What did Ted do last week? |

Only management can open them (the access matrix test checks this for
every kind of user).

## Part 2. KPIs: choosing what to count

A **KPI** (key performance indicator) is a number someone acts on. Each
column on the Team screen is there because it leads to an action:

| Column | Action it prompts |
|---|---|
| Open deals, open revenue | Is the workload balanced? |
| Done in the period (7, 30 or 90 days) | Is work being logged? |
| TOR, Meeting, Demo, Presentation, PoC counts | What kind of work is happening? |
| Last activity | When did we last hear from this person's deals? |
| Planned, next 14 days | What's coming up? |
| Overdue plans (red) | Follow up today |
| Quiet 30+ days (amber) | Open deals nobody has touched: still alive? |

Two counting rules matter:

- **Stage changes aren't work.** Dragging a card on the pipeline writes a
  `STAGE CHANGE` row for the audit trail, but it's never counted as an
  activity.
- **The workbook had no dates.** Imported deals show "Workbook: Sizing (1)"
  instead of a date. Their numbers fill in as people log real work. Until
  then most imported deals are "quiet", which is true.

## Part 3. Time zones, properly this time

The database stores UTC (Lesson 2). People think in Nairobi time. Two
places convert:

- **Showing a time**: the `|local` template filter turns a stored UTC time
  into Nairobi time. Every time on every screen now uses it.
- **Filtering by date**: "activities on 10 December" means 10 December in
  Nairobi, which starts at **21:00 UTC on 9 December**.
  `_utc_start_of_local_day()` in `app/routes/team.py` does that sum. The
  test `test_activity_feed_filters_by_type_and_local_date` logs a demo at
  21:30 UTC on 9 December and checks it appears under 10 December.

## Part 4. Query design: let the database do the work

The Specialist screen needs "the latest date for each activity type on
each deal". The slow way is to load every activity row into Python and
loop. The fast way is one **grouped** query:

```sql
SELECT opportunity_id, activity_type, MAX(completed_at)
FROM activity_log
WHERE opportunity_id IN (...this specialist's deals...)
  AND activity_type <> 'STAGE_CHANGE'
GROUP BY opportunity_id, activity_type;
```

It returns at most (deals × 11) rows however many activities exist, and
the existing unique index on `(opportunity_id, activity_type,
completed_at)` answers it without reading the whole table.

Try it yourself:

```powershell
flask sql "SELECT opportunity_id, activity_type, MAX(completed_at) FROM activity_log GROUP BY opportunity_id, activity_type ORDER BY 3 DESC"
```

### Indexes

An **index** is like the index at the back of a book: the database jumps
to the right rows instead of reading every page. This stage adds one,
`ix_activity_log_completed_at`, because the feed and the "last N days"
counts filter and sort by completion time. It's added by a migration, like
every schema change (Lesson 2).

To see whether Postgres uses an index, put `EXPLAIN` in front of a query.
"Index Scan" is good; "Seq Scan" on a big table is a warning. On a tiny
table Postgres may scan anyway, because that's cheaper.

### The N+1 problem

Showing 75 deals and then running one query *per deal* for its dates is
76 queries. That pattern is called **N+1**, and it's the most common
reason business apps get slow. The Specialist screen avoids it: one query
for the deals, one for all their dates, one for all their next plans.

## Part 5. A bug this stage fixed

The dashboard's "Recent activity" took the latest 50 activities *for
everyone* and then removed the ones you may not see. If Ted logged 50
things this morning, Mary's list would be empty. The fix filters first,
then takes the latest 50. The test
`test_dashboard_recent_activity_scoped_before_limit` adds 60 Security
activities and checks Mary still sees hers.

**The rule: filter, then limit. Never limit, then filter.**

### A security fix found on the way

`flask sql` used to check only that a query *starts* with SELECT or WITH.
But `WITH d AS (DELETE FROM task RETURNING id) SELECT * FROM d` starts with
WITH and deletes rows. The command already rolled every query back, so
nothing was lost, but one guard is not enough. On Postgres it now also runs
`SET TRANSACTION READ ONLY`, so the database itself refuses any write.
This is **defence in depth**: two independent locks, so one mistake isn't
a breach. `tests/test_sql_cli.py` tries the trick.

`flask sql` now also accepts `EXPLAIN SELECT ...`, so you can read query
plans. `EXPLAIN ANALYZE` is refused because it really runs the statement.

## Part 6. Dashboard design choices

- **Numbers right-aligned** with equal-width digits, so they line up.
- **Colour only for action**: red for overdue, amber for quiet. Everything
  else is neutral.
- **A dot (·) for zero**, so the real numbers stand out.
- **One click from summary to detail**: Team → Specialist → Deal.

## Exercises

1. Log a demo on one of Mary's deals, then open Team. Find it in the
   counts, in "Last activity" and on Mary's page.
2. Plan a PoC for yesterday on a deal. Find the red count on Team.
3. In All activity, show only demos from 1 December onward.
4. Run `EXPLAIN SELECT * FROM activity_log WHERE completed_at > now() - interval '30 days' ORDER BY completed_at DESC;`
   on Postgres with `flask sql` and read the plan.
5. Run this stage's tests: `pytest tests/test_team_view.py -v`.

## Words to know

- **KPI**: a number someone acts on.
- **Aggregate / GROUP BY**: one result row per group (per deal and type).
- **Index**: a lookup structure that avoids reading the whole table.
- **N+1 queries**: one query per row of another query; avoid it.
- **Filter then limit**: apply access rules before cutting to the top N.
- **Defence in depth**: more than one independent safeguard.
