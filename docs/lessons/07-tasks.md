# Lesson 7: Account manager tasks (workflow design, CRM concepts)

**Goal of this lesson:** understand how a CRM turns "things people must
remember to do" into records with owners, dates and an audit trail, and
how the tasks screens enforce who sees what.

**What you need:** the app on your laptop (Lesson 1). About 60 minutes.

---

## Part 1. Why a CRM has tasks

The workbook records *deals*. It doesn't record the small promises that
move a deal: "send the revised quote", "chase the PO", "book the demo
room". Those live in people's heads and inboxes, so they get lost when
someone is on leave.

A CRM fixes that with three kinds of record. Northstar now has all three:

| Record | Question it answers | Table |
|---|---|---|
| **Activity** | What already happened, and exactly when? | `activity_log` |
| **Planned activity** | Which TOR, meeting or demo is coming up on this deal? | `planned_activity` |
| **Task** | What must this person do, by when? | `task` |

Rule of thumb: a *planned activity* is customer-facing work that becomes an
activity when done. A *task* is any to-do, often internal, and can exist
without a deal.

## Part 2. Anatomy of a task

| Field | Why it exists |
|---|---|
| `title` | One line that says what to do. Starts with a verb |
| `assigned_to` | Exactly one owner. A task with two owners has none |
| `created_by` | Who asked. They can follow it up |
| `due_date` | Optional. Drives Overdue, Today, Next 7 days, Later |
| `priority` | Low, Normal, High. High is marked in red |
| `opportunity`, `account` | Optional link to the deal, and its customer |
| `status` | Open, Done, Cancelled. Nothing is ever deleted |
| `created_at`, `completed_at` | Exact UTC times it was set and finished |

Because the audit hook from Lesson 2 watches the `task` table, every
reassignment, new due date or status change is in `field_change` with who
and when.

## Part 3. A small workflow (state machine)

```mermaid
stateDiagram-v2
    [*] --> Open: New task
    Open --> Done: Done (sets completed_at)
    Open --> Cancelled: Cancel
    Done --> Open: Reopen (clears completed_at)
    Cancelled --> Open: Reopen
```

Writing the states and arrows first is called **workflow design**. It
stops impossible situations, such as a "Done" task with no completion
time. The code that enforces this diagram is `_set_status` in
`app/routes/tasks.py`.

## Part 4. Who sees which task

| Person | Sees |
|---|---|
| Anyone with a role | Tasks assigned to them, and tasks they gave to others |
| Management (Bob) | Every task, filterable by person ("Everyone" tab) |
| Pending or deactivated | Nothing (403) |

Two rules stop tasks from leaking deals:

1. You can only attach a task to a deal **you** can see.
2. A task about a deal can only go to someone **who can see that deal**.
   So Anne can't hand Ted (Security) a task about Mary's AI deal, because
   the task would reveal the deal to him. The rule is `can_be_assigned` in
   `app/rbac.py`.

Opening someone else's task gives **404 Not Found**, not 403 Forbidden.
That way the app doesn't even confirm the task exists.

## Part 5. Office time versus server time

Times are stored in UTC (Lesson 2). But "overdue" depends on *today in
Nairobi*. Between midnight and 03:00 Nairobi time, UTC is still on the
previous day, so a task due today would not show as due yet. `local_today()` in
`app/models.py` uses the `APP_TIMEZONE` setting (default `Africa/Nairobi`).
On Windows, Python needs the `tzdata` package for this, which is now in
`requirements.txt`. Run `pip install -r requirements.txt` again after you
pull this stage.

## Part 6. Where tasks show up

- **My tasks** in the menu, with a count. The count turns red when one is
  overdue.
- **Dashboard**: your next five open tasks.
- **Deal page**: a Tasks panel with an Add task button, showing only
  tasks you may see.

## Part 7. Bugs found while building this stage

- **Reassignment wasn't in the history.** Setting `task.assigned_to = person`
  changes the relationship, but the column `assigned_to_user_id` is only
  filled in at save time, after the audit hook has looked. The fix sets
  the column too. This is the same lesson as the Stage 6 customer merge:
  *when an audit hook reads columns, change the columns*.
- **Deal rows only opened with a mouse click.** The customer name is now a
  real link, so keyboard and screen-reader users can open a deal.
- **Mutation check:** making either task-access rule always say "yes"
  makes a test fail, so the tests do guard those rules.

## Exercises

1. As the test AM, add three tasks: one due yesterday, one today, one with
   no date. Check the groups and the red count in the menu.
2. From a deal page, add a task and look at who you're allowed to give it
   to. Sign in as a specialist from another area and confirm you can't see it.
3. As Bob, open My tasks, then the Everyone tab, and filter by person.
4. Mark a task done, then run:
   `flask sql "SELECT field_name, old_value, new_value, changed_at FROM field_change WHERE table_name='task' ORDER BY id DESC LIMIT 5"`
5. Run this stage's tests: `pytest tests/test_tasks.py -v`.

## Words to know

- **Task**: one owner, one action, optional due date.
- **Workflow / state machine**: the allowed states and moves between them.
- **Least privilege**: show each person only what their job needs.
- **Information leak**: revealing data through a side door, such as a
  task title about a deal someone may not see.
- **UTC vs local time**: store in UTC, decide "today" in the office's zone.
