# Lesson 9: Reporting (Excel export, data warehousing, Power BI, DAX)

**Goal of this lesson:** get data *out* of Northstar safely: as Excel
files people can open today, and as a Power BI report that refreshes
itself. You'll also learn the ideas behind reporting systems: OLTP versus
OLAP, star schemas, and row-level security.

**What you need:** the app on your laptop for Part 1. For Parts 3 to 8,
Northstar on Azure (Lesson 5) and **Power BI Desktop** (free, Microsoft
Store) on your Windows laptop, plus your CRAG Power BI Pro licence. About 3
hours in total, spread over two or three sittings.

---

## Part 1. Export to Excel

Two buttons:

| Button | Where | Who | What's in the file |
|---|---|---|---|
| **Export to Excel** | Opportunities | Everyone with a role | The deals on screen (same stage and area filters), their activities, your tasks, and an About sheet |
| **Export to Excel** | Team → All activity | Management | The activity feed with its filters |

What makes these files better than copying the screen:

- **Typed values.** Revenue is a number shown as dollars, dates are
  dates. You can sum, sort and pivot straight away.
- **Excel tables.** Each sheet is a formatted table with filters, a frozen
  header row, and sized columns.
- **Same access rules.** Mary's file holds AI and FastTrack deals only.
  The export calls the same `scoped_opportunities` filter as the screen.
- **Nairobi time.** Excel has no time zones, so times are written as local.
- **An About sheet** says who exported it, when, with which filters, and
  reminds the reader that it holds client data.
- **A log line** for every export (who, what, how many rows), so data
  leaving the system is on record (Stage 10 sends these to monitoring).

### Formula injection

In Excel, a cell that starts with `=`, `+`, `-` or `@` is a formula. If a
user typed `=HYPERLINK("http://evil.example","click")` into a deal
description, an export that wrote it naively would put a live link in
Bob's spreadsheet. This attack is called **CSV/formula injection**.
`app/exports.py` stores every such value as plain text. The test
`test_text_that_looks_like_a_formula_stays_text` proves it, and a mutation
check (removing the guard) makes it fail. Note that a phone number like
`+254 700 000000` is also kept as text, which is what you want.

## Part 2. Why reporting needs its own design

| | The app's database (OLTP) | A reporting model (OLAP) |
|---|---|---|
| Built for | Many small writes: "log this demo" | Big reads: "demos per month per specialist" |
| Shape | Normalised: ids pointing at other tables | Denormalised: names in place, ready to group |
| Changes | Whenever the app needs | Rarely, as a published contract |

Northstar keeps one database but adds a **reporting layer**: a schema
called `reporting` with five read-only **views** (saved queries that look
like tables). They're created by the migration
`a9c4e2f1b7d3_stage_9_reporting_views.py`.

| View | One row per | Notes |
|---|---|---|
| `deal` | deal | Customer, AM, area, specialist and stage as names. `is_open` flag |
| `activity` | logged activity | Readable label, Nairobi time and date, `is_work` (false for stage changes) |
| `planned_activity` | planned activity | Status Open, Done or Cancelled |
| `task` | task | |
| `user_deal_access` | (person, deal they may see) | Drives row-level security (Part 7) |

This is a small **star schema**: `deal` is a *dimension* (things you
describe and group by), `activity`, `planned_activity` and `task` are
*facts* (events you count), and you'll add a `Date` dimension in Power BI.

The views are a **contract**: if the app's tables change, the migration
that changes them must keep the views' columns the same, so the report
doesn't break. When Northstar outgrows this (millions of rows, other
systems joining in), the next step is a proper **data warehouse**, such as
Microsoft Fabric, loaded on a schedule. For 550 deals, views are the right
size.

## Part 3. A login that can only read reports

Power BI needs a database login. It must not be the admin login. Run this
once, from the project folder in PowerShell, with the virtual environment
active and your laptop allowed through the database firewall
(`deploy.ps1 -AllowMyIp`):

```powershell
.\infra\powerbi-reader.ps1
```

It creates the login `powerbi_reader`, which:

- can read the `reporting` views and **nothing else** (not even the
  `app_user` table),
- has every session forced to read-only,
- can open at most 5 connections,
- has a random 43-character password stored only in Key Vault.

Running it again rotates the password. Then update it in Power BI (Part 8).
`tests/test_reporting.py` logs in as this user on Postgres in every CI run
and checks it can read `reporting.deal` but not `opportunity` or `app_user`,
and can't create tables.

## Part 4. Connect Power BI Desktop

1. Open Power BI Desktop → **Get data** → **PostgreSQL database**.
2. Server: the server name that `powerbi-reader.ps1` printed (ends in
   `.postgres.database.azure.com`). Database: `northstar`.
   Data connectivity mode: **Import**.
3. When asked for credentials, choose **Database**. User `powerbi_reader`,
   and paste the password from the `az keyvault secret show ...` command
   the script printed.
4. In the Navigator, tick the five tables under `reporting` and click
   **Load**.

If you get an error about encryption or certificates, see "Troubleshooting"
at the end.

Power Query writes this behind the scenes for each table (Home → Advanced
editor). Reading it is a good start in the **M** language:

```m
let
    Source = PostgreSQL.Database("northstar-db-xxxxxx.postgres.database.azure.com", "northstar"),
    deal = Source{[Schema = "reporting", Item = "deal"]}[Data]
in
    deal
```

## Part 5. Model and measures (DAX)

Open [docs/powerbi/northstar-measures.dax](../powerbi/northstar-measures.dax).
It has, in order:

1. A **Date table** made with DAX `CALENDAR`. Mark it as a date table.
2. The **relationships** to draw in Model view.
3. **Measures**: Open Pipeline USD, Win Rate, Activities Done, TORs,
   Meetings and Demos Done, Activities Last 30 Days, Last Activity, Days
   Since Last Activity, Overdue Plans, Open and Overdue Tasks.

### Columns versus measures

A **calculated column** is computed once per row at refresh and stored.
A **measure** is computed when someone looks at a visual, in the context
of that visual's filters. "Revenue of open deals" must be a measure, so
the same formula gives the right answer per specialist, per month or in
total.

### Reading one measure

```dax
Activities Last 30 Days =
CALCULATE ( [Activities Done], DATESINPERIOD ( 'Date'[Date], TODAY (), -30, DAY ) )
```

`CALCULATE` takes an expression and *changes the filters* it runs under.
Here it keeps whatever the visual filters (say, one specialist) and adds
"dates in the last 30 days". `CALCULATE` is the most important function in
DAX. Most of DAX is learning how filters flow.

## Part 6. A first report

A suggested three-page report:

| Page | Visuals |
|---|---|
| **Pipeline** | Cards: Open Deals, Open Pipeline USD, Win Rate. Bar: Open Pipeline USD by solution_area. Table: deals by stage and specialist |
| **Specialist activity** | Matrix: specialist (rows) × Month (columns), value Activities Done. Clustered bar: TORs, Meetings, Demos Done by specialist. Slicer on Date |
| **Follow-up** | Table of open deals with Days Since Last Activity, sorted highest first. Cards: Overdue Plans, Overdue Tasks |

Use the same colours as Northstar's screens for meaning: red for overdue,
amber for quiet. Leave everything else neutral.

## Part 7. Row-level security (RLS)

If Mary opens the report she must see only AI and FastTrack, exactly as in
the app. Power BI does this with **row-level security**:

- The `user_deal_access` view lists each person's email and each deal they
  may see. It's built from the same rules as `app/rbac.py`.
  `test_power_bi_access_matches_the_app` checks, on Postgres, that the view
  and the app agree for management, specialists, AMs, new and deactivated
  users.
- In Power BI, the role **Northstar access** filters that table to
  `LOWER(USERPRINCIPALNAME())`, the email of whoever is signed in.
- The relationship to `deal` filters in both directions, so the filter
  flows on to deals and from there to activities and plans.

Test it before publishing: **Modeling → View as → Other user**, type Mary's
CRAG email, and tick the role.

Two rules people often miss:

1. RLS does **not** apply to workspace Admins, Members or Contributors.
   Give report readers **Viewer** access or share the report or app only.
2. The emails in Northstar must be people's CRAG sign-in names (UPNs).
   They are, because Northstar signs people in with Entra ID.

Tasks without a deal aren't covered by the deal filter. Keep task visuals
on management-only reports.

## Part 8. Publish and schedule refresh

1. **Publish** to a CRAG workspace (Home → Publish).
2. In the Power BI service, open the semantic model's **Settings** →
   **Data source credentials** → edit → Authentication **Basic**, user
   `powerbi_reader` and the password. Privacy level **Organizational**.
   Keep encrypted connections on.
3. **Scheduled refresh**: on with Pro you can refresh up to 8 times a
   day. 07:00, 12:00 and 17:00 Nairobi time is a sensible start.
4. **Security** on the semantic model: add the people (or a CRAG group)
   to the role **Northstar access**.

No gateway is needed now, because the database accepts connections from
Azure services (`AllowAzureServices` in `infra/main.bicep`) and the Power
BI service runs in Azure. Stage 10 reviews that firewall rule. If CRAG
decides to make the database fully private, Power BI then needs a data
gateway, and that design will be part of Stage 10.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| "The remote certificate is invalid" | Make sure you typed the server name exactly as printed, ending in `.postgres.database.azure.com` |
| "password authentication failed" | Password rotated or mistyped. Copy it again from Key Vault |
| Timeout from Desktop | Your laptop's IP isn't allowed. Run `deploy.ps1 -AllowMyIp` again, and remove the rule afterwards |
| Refresh fails in the service, works in Desktop | Re-enter the data source credentials in the service |
| A specialist sees everything | They're a workspace Member/Contributor, or not added to the role correctly |

## Exercises

1. Export Opportunities as Mary and as Bob. Compare row counts with the
   screen. Open the About sheet.
2. Type `=1+1` as a deal description, export, and check the cell shows the
   text `=1+1`, not `2`.
3. On the Azure database, run `flask sql "SELECT * FROM reporting.deal LIMIT 5"`.
4. Build the Specialist activity page and use **View as** to check Mary
   sees only her areas.
5. Add a measure **Demos Last 30 Days** using `CALCULATE` twice, or
   `[Demos Done]` inside `DATESINPERIOD`.

## Words to know

- **OLTP / OLAP**: systems for doing work versus systems for analysing it.
- **View**: a saved query that behaves like a read-only table.
- **Star schema**: facts (events) in the middle, dimensions (descriptions) around.
- **Semantic model**: the tables, relationships and measures behind a Power BI report.
- **DAX**: Power BI's formula language. **M**: Power Query's language.
- **Measure**: a calculation evaluated in the filter context of a visual.
- **Row-level security (RLS)**: each reader sees only their rows.
- **Formula injection**: a text value that runs as a formula in a spreadsheet.
- **Least privilege**: a login that can do only what its job needs.
