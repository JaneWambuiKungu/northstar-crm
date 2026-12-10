# Northstar operations runbook

For whoever looks after Northstar: Jane first, then CRAG IT or a successor.
Commands are PowerShell on Windows, from the project folder, signed in to
Azure (`az login`). Resource group: `northstar-rg`, South Africa North.

## 1. What runs where

| Part | Azure resource | Notes |
|---|---|---|
| Web app | App Service `northstar-web-xxxxxx` (B1 Linux, Python 3.12) | Health check `/healthz` every minute; restarts itself if unhealthy |
| Database | Postgres Flexible Server `northstar-pg-xxxxxx` (16, B1ms) | Backups kept 35 days, any point in time |
| Secrets | Key Vault `northstar-kv-xxxxxx` | database-url, db-admin-password, flask-secret-key, aad-client-secret, powerbi-reader-password |
| Logs and metrics | Log Analytics `northstar-logs-xxxxxx`, Application Insights `northstar-ai-xxxxxx` | 30 days; 1 GB/day cap |
| Alerts | `northstar-app-unhealthy`, `-app-server-errors`, `-db-cpu-high`, `-db-storage-high` | Email to the address given to `deploy.ps1 -AlertEmail` |
| Deploys | GitHub Actions on every push to `main` | Tests, then deploy, then waits for `/healthz` |
| Sign-in | Entra ID app registration (owned by CRAG IT) | Client secret expires: note the date IT gives you |

## 2. Routine checks

| When | Check |
|---|---|
| Weekly | Azure portal → Application Insights → **Failures**: any new errors? |
| Monthly | Admin → Users: deactivate leavers; check who has admin |
| Monthly | Cost Management for `northstar-rg` (expected roughly USD 30 to 40 a month) |
| Quarterly | Restore drill (§8) |
| Quarterly | Review `pip-audit` results in GitHub Actions; update packages |
| Before the date | Entra client secret renewal with CRAG IT (§4) |

## 3. When an alert arrives

| Alert | First steps |
|---|---|
| **app-unhealthy** | Open `https://<app>/healthz`. If it says the database is unreachable, check the Postgres server in the portal (stopped? maintenance?). Else App Service → **Log stream** for errors, then **Restart** |
| **app-server-errors** | Application Insights → Failures → the top exception and its stack trace. If it started right after a deploy, roll back (§7) |
| **db-cpu-high** | Application Insights → Performance → slowest dependencies (SQL). Lesson 8 on indexes. If it's steady growth, move to the next tier |
| **db-storage-high** | Storage grows automatically. Check what grew: `flask sql "SELECT relname, pg_size_pretty(pg_total_relation_size(relid)) FROM pg_catalog.pg_statio_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 10"` |

Useful log queries (Log Analytics → Logs):

```kusto
// Errors in the last day
AppServiceConsoleLogs | where TimeGenerated > ago(1d) | where ResultDescription has "ERROR" | take 50

// Who exported what
AppTraces | where Message startswith "export" | project TimeGenerated, Message | order by TimeGenerated desc

// Slowest pages
AppRequests | where TimeGenerated > ago(7d) | summarize p95 = percentile(DurationMs, 95), n = count() by Name | order by p95 desc
```

## 4. Common tasks

**New person.** They sign in once (they appear as Pending), then an admin
gives them a role in Admin → Users. Or add them beforehand with **Add person**.

**Leaver.** Admin → Users → **Deactivate**. They're signed out on their next
click. Their history stays. Also remove them from CRAG's Entra ID as usual.

**Second admin.** Admin → Users → **Make admin**. From a laptop:
`flask grant-admin someone@crag.co.ke` (needs database access).

**Entra client secret renewal.** Before it expires, IT creates a new one. Run
`.\infra\deploy.ps1 -AadTenantId ... -AadClientId ...` and paste it when
asked. Or set Key Vault secret `aad-client-secret`, then restart the app.

**Rotate the database password** (yearly, or if it may have leaked):

```powershell
$new = "Ns" + [guid]::NewGuid().ToString("N") + "7"
az postgres flexible-server update -g northstar-rg -n <pg-name> --admin-password $new
$url = az keyvault secret show --vault-name <kv> -n database-url --query value -o tsv
$old = az keyvault secret show --vault-name <kv> -n db-admin-password --query value -o tsv
az keyvault secret set --vault-name <kv> -n database-url --value $url.Replace($old, $new) --output none
az keyvault secret set --vault-name <kv> -n db-admin-password --value $new --output none
az webapp restart -g northstar-rg -n <web-name>
Remove-Variable new, url, old
```

**Rotate the session key** (signs everyone out): set a new random
`flask-secret-key` in Key Vault and restart the app.

**Rotate the Power BI password:** `.\infra\powerbi-reader.ps1`, then update
the credentials in the Power BI service (Lesson 9, Part 8).

## 5. Security incident or personal data breach

1. **Contain.** Deactivate the affected user(s). If credentials leaked,
   rotate them (§4). If the app itself is at fault, stop it:
   `az webapp stop -g northstar-rg -n <web-name>`.
2. **Preserve evidence.** Don't delete logs. Export the relevant Log
   Analytics results and `field_change` rows for the period.
3. **Assess.** What data, whose, how many people, real risk of harm?
   `field_change` and `activity_log` show who changed what and when;
   AppTraces shows exports.
4. **Notify.** Tell CRAG's data protection lead **at once**. Where there's a
   real risk of harm, the ODPC must be told **within 72 hours** of CRAG
   becoming aware, and affected people in writing within a reasonably
   practical period (see `docs/data-protection.md`, item 10).
5. **Fix and review.** Fix the cause, add a test that would have caught it,
   write a short post-incident note.

## 6. Data subject requests

| Request | How |
|---|---|
| "What do you hold about me?" (staff) | `flask sql "SELECT * FROM app_user WHERE lower(email) = lower('x@crag.co.ke')"` plus their activity and change history |
| Correction | Through the normal edit screens (recorded) |
| Deletion of a client contact's details from free text | Edit the deal or task text. Note that `field_change` keeps the old text: an admin with database access must also clear `old_value`/`new_value` in the matching rows, and record that they did |

## 7. Deploys and rollback

Every push to `main` is tested and deployed. **To roll back**, revert the bad
commit in GitHub (or `git revert <sha>` and push): the pipeline redeploys
the previous code in about 5 minutes.

Database migrations run at start-up (`startup.sh`). They only add things in
normal changes. Never downgrade a production migration without a fresh
backup check (§8) and a reason, because a downgrade can drop columns.

## 8. Backups and restore

Azure keeps continuous backups for 35 days. To **recover** (for example after
a bad bulk change at 14:05 Nairobi time = 11:05 UTC):

1. Restore to a new server, just before the mistake:
   `az postgres flexible-server restore -g northstar-rg --name <pg-name>-restored --source-server <pg-name> --restore-time 2026-12-10T11:00:00Z`
2. Check it: `python -m scripts.compare_databases --live <url> --restored <url-with-new-host>`
3. Either copy the lost rows back, or point the app at the restored server
   by updating Key Vault `database-url` with the new host, then restart.

**Restore drills** (`.\infra\restore-test.ps1`, every quarter):

| Date | Point in time | Result | Duration | By |
|---|---|---|---|---|
| | | | | |
