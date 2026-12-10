# Demo script: Northstar for Bob (20 minutes)

**Goal:** show Bob that every requirement from the original brief is met,
on screen, in his words, and agree the go-live date.

**Before the meeting (30 minutes):**

- Rehearse once on the training data (`flask demo-data`, admin guide), and
  decide whether to show live data or training data. Live data is more
  convincing; training data is safer if anything confidential could be on
  screen in the room.
- Sign in on two browsers: yourself as management, and a private window as
  a specialist (or use the training test users).
- Have the reconciliation report and `docs/data-protection.md` §3 open.
- Close email and chat notifications.

## The story (one sentence)

"The Excel sheet told us *what* the deals were. Northstar also tells us
*who did what, and exactly when*, and each person sees only their part."

## 1. The problem (2 minutes)

Open the old workbook briefly. Point out: seven tabs with different
columns, no dates on activities, AM names typed different ways, and a
Summary tab that didn't add up.

> "We checked every number. The database matches the raw tabs to the cent:
> 552 deals, USD 56,577,979.75. The Summary tab was wrong in two places: one
> row sat below the Excel table, and one revenue was typed as text."

## 2. Requirement: "see what each specialist is doing" (5 minutes)

As management: **Team**.

- Walk one row: open deals, revenue, work done in 30 days, last activity.
- Switch the period to 7 days.
- Point at **Overdue plans** (red) and **Quiet 30+ days** (amber): "these
  are the deals to ask about on Monday."
- Click a specialist. "For every deal: the date of the last TOR, meeting,
  demo, presentation and PoC, and what's next."
- **All activity** → filter Demos, this month → **Export to Excel**. Open
  the file: real dates, dollars, a table ready to pivot.

## 3. Requirement: "exactly when a TOR, meeting or demo was completed" (3 minutes)

Switch to the specialist window. Open a deal → **Log activity** → Demo →
Save. Switch back to management, refresh **Team**: it's there with today's
time.

Plan a TOR for next week on the same deal; show **Coming up**. "When it
happens, one click on Done records it."

## 4. Requirement: "account managers have their own tasks" (3 minutes)

As an AM (or show the screenshot): **My tasks**, the overdue group, the red
count in the menu, giving a task to a specialist about a deal.

## 5. Requirement: "Mary sees AI only, Ted Security only" (2 minutes)

In the specialist window, show the deal list and search: only their areas.
Search for a customer that only has Security deals: nothing comes back.

> "This is tested automatically on every change: every screen, for every
> kind of user. Power BI uses the same rules."

## 6. Trust: audit, security, data protection (2 minutes)

- Open a deal's **Change history**: who changed what and when, written
  automatically.
- One sentence each: Microsoft sign-in; hosted in CRAG's Azure in South
  Africa; backups for 35 days, restore tested; alerts if it's down.
- Data protection: hosting in South Africa is a cross-border transfer; show
  the short list of decisions CRAG needs to record (§3).

## 7. The ask (3 minutes)

1. **Go-live date.** Suggest a Monday; the Friday before, freeze the Excel
   file read-only.
2. **Admin**: confirm Bob as second admin.
3. **Data protection**: who signs off the §3 decisions?
4. **Who's next**: Fresiah and senior management as management users?

## If something goes wrong

- A page errors: say "that's what the alerts are for", open the next screen,
  and look at Application Insights after the meeting.
- Sign-in fails: use the training data on your laptop.

## Questions Bob may ask

| Question | Answer |
|---|---|
| What does it cost? | About USD 30 to 40 a month in Azure (app, database, logs). Check the current figure in Cost Management |
| What if Jane is away? | The runbook covers the routine tasks; Bob is a second admin; IT owns the sign-in |
| Can we still get Excel? | Yes: Export to Excel on deals and activity, any time |
| Power BI? | Ready: reporting views, a read-only login and row-level security. Connect it with Lesson 9 |
| Can we add a field? | Yes: a small change with a migration, tested and deployed the same day (Lesson 11) |
