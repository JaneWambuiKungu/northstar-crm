# Northstar CRM

Custom replacement for the `SS_Northstar_Reporting_template` workbook: one
Postgres system of record instead of 7 independently-edited Excel tabs, a
real timestamped activity audit trail, two-axis RBAC (Solution Area +
per-AM), and the original workbook kept alive as a read-only export.

Architecture decision and the three options considered are in the
"Northstar CRM — Architecture Options Analysis" doc. This repo implements
**Option A**: Flask + Postgres, hosted on Azure, Entra ID SSO.

## Status

Built in stages, each with a lesson in [docs/lessons](docs/lessons/README.md).

| Stage | Status |
|---|---|
| 1. Foundations, local run on Windows | Done |
| 2. Data model: planned activities, tasks, automatic change history | Done |
| 3. Lossless workbook import and reconciliation | Done |
| 4. Access control, admins, CSRF, hardened sign-in | Done |
| 5. Azure infrastructure and CI/CD | Built and tested; first live deploy waits on CRAG IT's Entra app registration |
| 6. Data entry: new/edit deals, planned activities, customers, merge, search, change history | Done |
| 7. Tasks: my list, hand-outs, overdue, deal tasks, management view of all tasks | Done |
| 8. Management view: each specialist's work, latest TOR/meeting/demo dates per deal, activity feed, Nairobi time | Done |
| 9. Export to Excel (typed, scoped, injection-safe); Power BI reporting views, read-only login, model, DAX and row-level security | Done |
| 10. Go-live hardening: strict CSP and security headers, monitoring and alerts, passwordless deploys, dependency audit, restore drill, runbook, data protection checklist | Done |
| 11. Handover: [user guide](docs/guides/user-guide.md), [admin guide](docs/guides/admin-guide.md), [demo script](docs/guides/demo-script.md), fictional training data (`flask demo-data`) | Done |

Every push runs the tests (unit, a role-by-route access matrix, migrations
up/down/up on Postgres 16) and compiles the Azure template.

## Local development

On Windows, follow [Lesson 1](docs/lessons/01-foundations.md) step by step:
it runs the app on SQLite with a laptop-only sign-in page, no Docker needed.
The course for every stage is in [docs/lessons](docs/lessons/README.md).

With Docker instead:

```bash
cp .env.example .env            # fill in what you have; AAD_* can stay blank for now
docker compose up --build       # starts Postgres + the app on :8000
docker compose exec app flask db upgrade
docker compose exec app python -m scripts.seed_from_excel /path/to/workbook.xlsx
```

Run the test suite (no Azure/Postgres needed — it's fully isolated):

```bash
pip install -r requirements.txt pytest
DATABASE_URL="sqlite://" AAD_TENANT_ID="" python -m pytest tests/ -v
```

## Deploying to Azure

Follow [Lesson 5](docs/lessons/05-azure-deploy.md). In short, from Windows PowerShell:

```powershell
.\infra\deploy.ps1 -AllowMyIp            # creates everything in South Africa North
.\infra\load-data.ps1 -Workbook data\<workbook>.xlsx -AdminEmails bob@...,jane@...
```

Then add the publish profile and three variables in GitHub, and every push
to `main` that passes the tests deploys automatically.
