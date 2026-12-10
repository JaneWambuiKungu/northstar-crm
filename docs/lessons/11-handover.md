# Lesson 11: Handover (support, change management, presenting, extending)

**Goal of this lesson:** Northstar is built. Now make it *used*, *supported*
and *changeable* by you, and present it to Bob. This lesson is about people
as much as code.

**What you need:** the guides in `docs/guides/`, and a laptop with the
training data (`flask demo-data`, see the admin guide).

---

## Part 1. Software nobody uses is a failed project

Most CRM projects that fail do so because people keep their spreadsheet.
A simple model for change, **ADKAR**, names what each person needs, in
order:

| Step | Question in their head | What you do for Northstar |
|---|---|---|
| **Awareness** | Why change? | Bob explains: management needs dates, and the Summary didn't add up |
| **Desire** | What's in it for me? | No more weekly sheet updates; your tasks in one place; exports any time |
| **Knowledge** | How? | 30-minute session per group on the training data; the user guide |
| **Ability** | Can I do it on my own? | First week: you sit with each specialist for their first log |
| **Reinforcement** | Does it stick? | Bob uses the Team screen in the Monday meeting, not the spreadsheet |

The last row matters most: if management reads Northstar, everyone keeps
it up to date.

## Part 2. Cutover plan: from Excel to Northstar

| When | What |
|---|---|
| Go-live −2 weeks | Demo to Bob (`docs/guides/demo-script.md`); agree date; data protection decisions |
| −1 week | Training sessions: specialists, AMs, management (separate, 30 min each, training data) |
| Friday before | Last workbook update; **final import and reconciliation** (`load-data.ps1`) on a fresh database; the workbook is made **read-only** and archived |
| Monday | Go live. Everyone signs in; admins assign roles in the morning |
| First 2 weeks | Daily 10-minute check: Team → "Done, last 7 days" per specialist. Help whoever is at zero |
| +1 month | Review with Bob: what's missing, what's annoying. Plan small changes |

**Never run both in parallel.** Two sources of truth means neither is
trusted. Freeze the workbook on the Friday.

## Part 3. Support model

| Level | Who | Handles |
|---|---|---|
| 1 | The user guide; Jane | "How do I…", roles, access |
| 2 | Jane (runbook) | Errors, alerts, exports, data fixes |
| 3 | CRAG IT; Microsoft support | Entra sign-in, Azure platform issues |

Ask people to report problems with **what they clicked and the time**:
the time finds the request in Application Insights in seconds.

Track how it's going with numbers Northstar already has: activities logged
per week (Team), share of open deals that aren't quiet, and the number of
help requests. Show them at the one-month review.

## Part 4. Presenting to a decision maker

The demo script follows a structure that works for any technical demo:

1. **One-sentence story** first, so every screen has a reason.
2. **Their words**: each section is one of Bob's original requirements,
   named as he said it.
3. **Show, don't tell**: do the thing live (log a demo, then see it on the
   Team screen).
4. **Proof over claims**: "it matches to the cent" plus the report; "tested
   on every change" plus the test count.
5. **End with an ask**: dates and decisions, not "any questions?".

Rehearse twice: once alone, once with a friend playing Bob and asking the
questions in the table at the end of the script.

## Part 5. Changing Northstar yourself: a worked example

Say Bob asks for a **Competitor** field on deals. Every change follows the
same path. Do it on a branch, on your laptop:

```powershell
git switch -c add-competitor
```

1. **Model** (`app/models.py`), in `Opportunity`:
   `competitor = db.Column(db.String(120), nullable=True)`
2. **Migration**: `flask db migrate -m "competitor on deals"`. Read the
   generated file in `migrations/versions/`, then `flask db upgrade`. Check
   it reverses: `flask db downgrade` then `flask db upgrade`.
3. **Form** (`app/forms.py`, `OpportunityForm`):
   `competitor = StringField("Competitor", validators=[Optional(), Length(max=120)])`
   and in `app/routes/records.py` `_apply`: `opp.competitor = form.competitor.data or None`.
4. **Screens**: add `{{ field(form.competitor) }}` to
   `opportunities/form.html` and a `<dt>/<dd>` pair to `opportunities/detail.html`.
5. **Export**: add `("Competitor", 20, None)` to `DEAL_COLUMNS` in
   `app/routes/export.py` and `d.competitor` in the same position in the row.
6. **Power BI**: views are a contract, so add the column with a **new**
   migration that does `CREATE OR REPLACE VIEW reporting.deal AS ...` with
   the extra column at the end (Postgres only allows adding columns at the
   end of a view this way).
7. **Test**: in `tests/test_data_entry.py`, post the form with a competitor
   and assert it's saved and appears in history.
8. Run `pytest`, push the branch, open a pull request, read the CI result,
   merge. GitHub Actions deploys; `startup.sh` runs the migration.

The change history records the new field automatically once you add it to
the audited fields list for `Opportunity` in `app/audit.py`.

## Part 6. Keeping Northstar healthy for years

| Every | Do |
|---|---|
| Month | Read `pip-audit` in CI; Dependabot-style updates of `requirements.txt` |
| Quarter | Restore drill; review admins and leavers |
| Year | Rotate the database password; check the Python version is still supported by App Service (3.12 is supported until October 2028 by Python itself) |
| Before it expires | Entra client secret renewal with IT |

## Part 7. What you've learned, and what's next

Across eleven stages you've worked with: Python and Flask; relational
modelling, SQL and migrations; ETL and reconciliation; authentication with
OpenID Connect and role-based authorisation; testing, including access
matrices and mutation checks; Azure App Service, Postgres, Key Vault,
Bicep and CI/CD; web forms, validation and usability; query design and
indexes; Excel and Power BI with DAX and row-level security; security
headers, monitoring and backups; and Kenya's data protection law.

Certifications that match this work, in a sensible order (check current
names and exam codes on Microsoft Learn; they change):

1. **Azure Fundamentals (AZ-900)**: the cloud concepts from Lessons 5 and 10.
2. **Power BI Data Analyst (PL-300)**: Lesson 9, in depth.
3. **Azure Developer Associate (AZ-204)**: building and deploying apps like Northstar.
4. Later: security (SC-900, then SC-200) or data engineering.

The best evidence of skill is Northstar itself: keep the repository, the
lessons and the reconciliation report. They show a real problem, solved
end to end, in production.

## Exercises

1. Run the training environment and do the whole demo script once, timed.
2. Do the Competitor change from Part 5 on a branch. Don't merge it unless
   Bob asks for it.
3. Write the cutover dates for your real go-live into a calendar.
4. Explain ADKAR's five steps for Northstar to a colleague in two minutes.

## Words to know

- **Change management / ADKAR**: helping people move from the old way to the new.
- **Cutover**: the moment the old system stops and the new one starts.
- **Support tiers**: who handles which kind of problem.
- **Adoption metrics**: numbers that show whether people use the system.
- **Feature branch / pull request**: making a change safely and reviewing it before it goes live.
