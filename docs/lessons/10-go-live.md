# Lesson 10: Go live (production operations, security, data protection)

**Goal of this lesson:** understand what turns a working app into a
*production service*: defence against web attacks, monitoring and alerts,
deploys without passwords, backups you've proven you can restore, and the
law on personal data. Then go live with the checklist at the end.

**What you need:** the Azure deployment from Lesson 5, about 3 hours, and
CRAG's data protection lead for Part 7.

---

## Part 1. Defending the browser: security headers and CSP

Every response now carries security headers (`app/security.py`):

| Header | Stops |
|---|---|
| `Content-Security-Policy` | Injected scripts. Only scripts, styles and images from Northstar itself may load, and **no inline script** may run |
| `Strict-Transport-Security` | Downgrade to plain HTTP. Browsers use HTTPS for a year |
| `X-Frame-Options: DENY`, `frame-ancestors 'none'` | Clickjacking: another site showing Northstar in an invisible frame and tricking your clicks |
| `X-Content-Type-Options: nosniff` | The browser guessing a file is a script |
| `Referrer-Policy: same-origin` | Other sites seeing Northstar addresses |
| `Cache-Control: no-store` | Client data left in shared or back-button caches |

**Cross-site scripting (XSS)** means getting your script to run in someone
else's browser, for example by typing `<script>` into a deal description.
Northstar has two locks against it: templates escape everything they show
(Jinja does it by default), and the CSP refuses to run any script that
isn't a file from Northstar. To make the CSP possible, every `onclick=`,
`onchange=` and `<script>` block moved into `app/static/js/app.js`. A test
reads every template and fails if inline script or style comes back.

Try it: open any page, press F12 → **Network**, click the page, and read
**Response Headers**.

Also new: friendly error pages that never show a stack trace, and an 8-hour
idle sign-out.

## Part 2. Dependencies are code you didn't write

`requirements.txt` pins exact versions so every install is identical. But
pinned versions grow old and vulnerabilities get found. This stage added
**pip-audit** to CI. Its first run found 17 known vulnerabilities in Flask
3.0.3, python-dotenv 1.0.1 and cryptography 45 (pulled in by MSAL 1.31).
Upgrading Flask, python-dotenv and MSAL, and pinning cryptography,
fixed them all, and the 206 tests still passed. From now on, a push with a
known-vulnerable package fails the pipeline.

## Part 3. Monitoring: knowing before Bob tells you

```mermaid
flowchart LR
    A[Northstar app] -->|requests, errors, SQL timings, log lines| AI[Application Insights]
    W[App Service] -->|HTTP, console, platform logs| LA[(Log Analytics workspace)]
    P[(Postgres)] -->|server logs, metrics| LA
    AI --> LA
    LA --> AL[Alert rules] -->|email| You
```

- **Application Insights** receives every request, error and slow database
  call through OpenTelemetry (`configure_azure_monitor` in
  `app/__init__.py`). It turns on only when Azure provides its connection
  string, so your laptop and the tests send nothing.
- **Log Analytics** keeps 30 days of logs, with a 1 GB/day cap so a bad day
  can't produce a surprise bill. Query it with **KQL** (examples in
  `docs/runbook.md` §3).
- **Four alerts**: app unhealthy, more than 5 server errors in 5 minutes,
  database CPU above 80%, database storage above 80%. Each has a written
  first response in the runbook.
- **Privacy**: visitors' IP addresses are masked, everything stays in South
  Africa North, and the monitoring library's own usage statistics to
  Microsoft (which, in testing, tried to reach a US endpoint) are switched
  off.

## Part 4. Deploying without a password (OpenID Connect)

Until now GitHub deployed with a *publish profile*: a password stored as a
GitHub secret. If it leaks, anyone can replace Northstar.

**OpenID Connect (OIDC)** removes the password:

1. When the production deploy job runs, GitHub gives it a short-lived token
   that says "I am the `production` environment of
   `JaneWambuiKungu/northstar-crm`".
2. Azure has a **federated credential** on a managed identity
   (`northstar-deploy-xxxxxx`) that trusts exactly that statement.
3. Azure swaps the token for a 1-hour access token. Nothing long-lived is
   stored anywhere.

`main.bicep` creates the identity and its federated credential. The one
step a Contributor can't do is give the identity permission on the web app
(a *role assignment*). `deploy.ps1` tries; if you're Contributor, it prints
the exact command for someone with Owner rights to run once. Then:

1. Add the GitHub variables it prints: `AZURE_CLIENT_ID`,
   `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`. These are identifiers, not
   secrets.
2. Push any change. The deploy log shows "Sign in to Azure without a
   password".
3. Delete the `AZURE_WEBAPP_PUBLISH_PROFILE` secret, and run
   `.\infra\deploy.ps1 -NoBasicPublishing` so the password can't be used.

## Part 5. Backups you've actually restored

Azure keeps 35 days of continuous backups. That's only useful if a restore
works and you know how long it takes. The **restore drill**:

```powershell
.\infra\restore-test.ps1
```

It restores the database as it was an hour ago onto a temporary server,
compares it with live table by table (`scripts/compare_databases.py`),
deletes the copy, and prints a line for the drill log in
`docs/runbook.md`. Do it before go-live and every quarter.

Two terms to know: **RPO** (recovery point objective: how much data you can
afford to lose; here, minutes, because restores can pick any point in
time) and **RTO** (recovery time objective: how long you can be down; the
drill measures it).

## Part 6. The network decision

The database accepts connections from any Azure service
(`AllowAzureServices`), because both the web app and the Power BI service
need to reach it. That's a wider door than ideal. What protects it:

- a strong password, which is never in code or GitHub,
- TLS required on every connection,
- Power BI's login can read only the reporting views, read-only,
- database logs go to Log Analytics.

The stronger design is **private networking**: the app reaches the
database over a private Azure network and the database has no public
address. Its costs: Power BI then needs a **data gateway** (a Windows VM in
the network, or a Fabric/Premium capacity for a virtual network gateway),
and the database server must be recreated. For 15 users and non-sensitive
sales data, staying public with the protections above is a reasonable
choice. Record it as an accepted risk, and revisit it if Northstar starts
holding more sensitive data.

## Part 7. The law: Kenya's Data Protection Act

Read `docs/data-protection.md` with CRAG's data protection lead. In short:

- Northstar mostly holds **business data**, plus staff names, emails and
  activity, and possibly client contact names in free text.
- Hosting in South Africa is a **cross-border transfer**. CRAG needs a
  recorded basis (appropriate safeguards through Microsoft's data
  protection terms, or legitimate interest) and a written record of the
  transfer, **before** go-live.
- The "keep a copy in Kenya" rule covers listed public-interest systems,
  not a private sales CRM. CRAG should confirm.
- A breach with real risk of harm must be reported to the ODPC **within 72
  hours**. The runbook (§5) has the Northstar steps.
- CRAG must be **registered** with the ODPC (10+ staff or Ksh 5M+ turnover)
  and should agree **retention periods**.

## Part 8. Go-live checklist

**Technical** (you):

- [ ] `.\infra\deploy.ps1 -AlertEmail <your CRAG email>` runs clean
- [ ] Entra sign-in works for Bob and you; roles assigned in Admin → Users
- [ ] Workbook loaded and reconciled (`load-data.ps1`); laptop firewall rule removed
- [ ] Passwordless deploys working; publish profile deleted; `-NoBasicPublishing`
- [ ] Restore drill passed and logged
- [ ] A test alert received (portal: Monitor → Alerts → Action groups → northstar-alerts → **Test**)
- [ ] `https://<app>/healthz` ok; F12 shows the security headers
- [ ] Power BI connected with `powerbi_reader` and RLS tested with "View as" (Lesson 9)
- [ ] The Excel workbook archived read-only, with a note: "Replaced by Northstar on <date>"

**Organisational** (with CRAG):

- [ ] Data protection decisions recorded (`docs/data-protection.md` §3)
- [ ] Entra client secret expiry date in your calendar
- [ ] A second admin named (Bob) who knows where the runbook is
- [ ] Users told: what changes, where to get help (Stage 11 guides)

## Exercises

1. Run `curl.exe -I https://<app>/` and read the headers.
2. Type `<script>alert(1)</script>` into a deal description. Check it shows
   as text, and that nothing pops up.
3. In Log Analytics, run the "slowest pages" query from the runbook.
4. Run the restore drill and add the line to the runbook.
5. Read `pip-audit`'s output in the latest GitHub Actions run.

## Words to know

- **XSS**: making a victim's browser run an attacker's script.
- **CSP**: a header listing what a page is allowed to load and run.
- **Clickjacking**: tricking clicks through an invisible frame.
- **Telemetry**: data an app sends about its own health.
- **KQL**: the query language of Log Analytics.
- **OIDC / federated credential**: trust a token from GitHub instead of storing a password.
- **RPO / RTO**: how much data and how much time you can afford to lose.
- **Cross-border transfer**: personal data stored or processed outside Kenya.
