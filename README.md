# Northstar CRM

Custom replacement for the `SS_Northstar_Reporting_template` workbook: one
Postgres system of record instead of 7 independently-edited Excel tabs, a
real timestamped activity audit trail, two-axis RBAC (Solution Area +
per-AM), and the original workbook kept alive as a read-only export.

Architecture decision and the three options considered are in the
"Northstar CRM — Architecture Options Analysis" doc. This repo implements
**Option A**: Flask + Postgres, hosted on Azure, Entra ID SSO.

## What's real right now vs. what's stubbed

**Built and tested (against the actual attached workbook, not synthetic data):**
- Normalized schema (`app/models.py`) — 546 opportunities, 15 deduplicated
  account managers (from 17 raw name strings), 303 accounts imported clean
  from the real file.
- Two-axis RBAC (`app/rbac.py`) — covered by `tests/test_rbac.py`, 4/4 passing.
- Timestamped activity logging (`app/routes/opportunities.py`) — every
  stage/activity change writes an audited `ActivityLog` row in the same
  transaction as the state change.
- Read-only Excel export (`app/excel_export.py`) — regenerates the familiar
  workbook shape from the database, one-way only.
- Migration script (`scripts/seed_from_excel.py`) that imports the real
  workbook, dedupes known AM name variants, and writes a
  `data_quality_report.csv` for every row it had to clean or couldn't trust
  (8 such rows in the attached file — missing AM, a corrupted Quarter
  value, and one Revenue cell typed as currency text).
- Alembic migration generated and verified against a clean database
  (`migrations/versions/`).
- Dockerfile, docker-compose (local Postgres), GitHub Actions CI running
  the test suite, and an Azure Bicep template for the infrastructure.

**Stubbed / not yet built — needs real Azure access to finish:**
- The Entra ID app registration itself (client ID/secret, tenant ID) —
  `app/auth.py` is written against MSAL's real authorization-code flow and
  will work as soon as those three values exist; it cannot be tested from
  this build environment because it has no route to `login.microsoftonline.com`.
- The admin screen for assigning a brand-new login's role (Specialist / AM
  / Management) and linking them to their `Specialist`/`AccountManager`
  row — currently that's a manual database update.
- A real frontend beyond the one dashboard template — the API
  (`/api/opportunities`) is complete; the UI is minimal on purpose until
  the data model is confirmed with Roy's team and Bob.
- Azure Container Registry, the App Service and the Postgres server
  themselves — the Bicep template provisions them, but nobody has run
  `az deployment group create` yet because that needs your Azure credentials.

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

## Deploying to Azure (once you have tenant credentials)

1. **Create the Entra ID App Registration**
   - Azure Portal → Entra ID → App registrations → New registration.
   - Redirect URI: `https://<your-app-name>.azurewebsites.net/auth/callback`.
   - Certificates & secrets → new client secret → copy it immediately.
   - Token configuration → Add groups claim (Security groups) so
     `MANAGEMENT_GROUP_IDS` can be checked at login.
   - Note the **Application (client) ID**, **Directory (tenant) ID**, and
     the client secret you just created.

2. **Provision the infrastructure**
   ```bash
   az login
   az group create -n northstar-crm-rg -l <your-region>
   az deployment group create -g northstar-crm-rg -f infra/main.bicep \
     --parameters appName=northstar-crm dbAdminPassword='<a strong secret>'
   ```

3. **Set the App Service's configuration** (App Settings), from the deployment outputs:
   ```bash
   az webapp config appsettings set -g northstar-crm-rg -n northstar-crm-web --settings \
     DATABASE_URL="postgresql://northstaradmin:<password>@<postgresHost output>/northstar?sslmode=require" \
     SECRET_KEY="$(openssl rand -hex 32)" \
     AAD_CLIENT_ID="<from step 1>" \
     AAD_CLIENT_SECRET="<from step 1>" \
     AAD_TENANT_ID="<from step 1>" \
     MANAGEMENT_GROUP_IDS="<Bob/leadership Entra security-group object id(s)>"
   ```

4. **Build and push the container, then deploy** — either run the steps in
   `.github/workflows/deploy.yml` manually once, or push to `main` with
   `AZURE_CREDENTIALS` and `AZURE_RESOURCE_GROUP` set as GitHub secrets and
   let CI do it.

5. **Run the migration and seed the real data**
   ```bash
   az webapp ssh --name northstar-crm-web -g northstar-crm-rg \
     --command "flask db upgrade && python -m scripts.seed_from_excel /path/to/workbook.xlsx"
   ```

6. **Assign the first management user's role** directly in the database
   (there's no admin UI yet — see "Stubbed" above) so Bob's first login
   lands with `role = management` instead of the default `pending` specialist.

## Project layout

```
app/
  __init__.py        app factory
  config.py           environment-driven settings
  models.py            the normalized schema
  auth.py             Entra ID (MSAL) login
  rbac.py              the two-axis access filter — the enforcement point
  excel_export.py      read-only Excel export job
  routes/
    opportunities.py   API: list/get/log-activity
    dashboard.py        role-scoped dashboard
  templates/
scripts/
  seed_from_excel.py   one-time import from the real workbook
migrations/            Alembic migration history
infra/main.bicep       Azure infrastructure as code
tests/test_rbac.py     the two-axis access model, tested without Azure
```
