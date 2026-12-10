# Lesson 5: Going to the cloud (Azure, DevOps, CI/CD)

**Goal of this lesson:** put Northstar on CRAG's Azure in South Africa
North, understand every resource it uses and why, and set up the pipeline
that deploys every tested change automatically.

**What you need:** CRAG's Azure subscription (Contributor role is enough),
about one hour, and later the sign-in details from CRAG IT. You can do
Parts 1 to 6 before IT replies. Sign-in starts working the moment you add
their details (Part 7).

---

## Part 1. The architecture

```mermaid
flowchart LR
    U[Staff browser] -->|HTTPS| W[App Service<br/>northstar-web-xxxxxx<br/>Python 3.12, gunicorn]
    W -->|sign-in| E[Microsoft Entra ID]
    W -->|SQL over TLS| P[(PostgreSQL 16<br/>Flexible Server)]
    W -->|managed identity| K[Key Vault<br/>passwords and keys]
    G[GitHub Actions] -->|tests pass, then deploy| W
    L[Your laptop] -.->|one-time import, then closed| P
```

| Resource | What it is | Why this choice | Rough cost |
|---|---|---|---|
| **Resource group** `northstar-rg` | A folder for all Northstar resources | Delete or audit the whole system in one place; your Contributor access can be limited to it | free |
| **App Service plan B1 (Linux)** | The server Northstar runs on | Fully managed: Microsoft patches the OS. B1 has "always on", so the first visit each morning isn't slow | about USD 13 a month |
| **App Service web app** | Northstar itself, Python 3.12 | Built-in HTTPS, health checks, deploy slots later | included |
| **PostgreSQL Flexible Server B1ms** | The database | The same engine as every migration test; automatic daily backups kept 14 days | about USD 15 a month |
| **Key Vault** | A safe for secrets | No password is ever in code, GitHub or app settings | cents |

Check current prices for South Africa North with the
[Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/)
before you show Bob a number. They change.

## Part 2. Infrastructure as code

Everything in that table is described in one file, `infra/main.bicep`,
written in **Bicep**, Azure's own language for resources. Clicking through
the Azure portal works once. A file:

- can be reviewed, like code, before anything changes,
- can rebuild the whole system identically (a test copy, or a disaster),
- is versioned in Git, so you know exactly what changed and when.

Read `infra/main.bicep` from top to bottom. Every block is one resource,
and every setting has a comment saying why. Some to notice:

- `uniqueString(resourceGroup().id)`: web app and Key Vault names must be
  unique across all of Azure. This adds a stable 6-character suffix.
- `httpsOnly`, `minTlsVersion: '1.2'`, `ftpsState: 'Disabled'`: secure
  defaults, set once, never forgotten.
- `healthCheckPath: '/healthz'`: Azure calls it every minute. The app
  answers 200 only if it can reach the database (`app/health.py`).
- `@Microsoft.KeyVault(SecretUri=...)`: app settings that point *into* Key
  Vault instead of holding the secret.

GitHub compiles this file on every push (the `infra` job), so a typo is
caught before it reaches Azure.

## Part 3. Secrets, and the managed identity

The app needs four secrets: the database password, the session signing
key, the Entra client secret, and the full database address. The rule:
**a secret lives in exactly one place, Key Vault.**

How does the app read Key Vault without a password to open it? A
**managed identity**: Azure gives the web app its own identity in Entra
ID. `main.bicep` grants that identity read-only access to the vault. App
Service then fetches each `@Microsoft.KeyVault(...)` setting for the app at
start-up. No key to leak, nothing to rotate.

`deploy.ps1` generates the database password and session key with a
cryptographic random generator, hands them to Azure in a temporary file
that is deleted at once, and never prints them. On a re-deploy it reads
them back from Key Vault, so running it again never changes them.

The app also checks itself: in production it **refuses to start** with a
weak session key, a non-Postgres database or insecure cookies
(`_check_production_config` in `app/__init__.py`, with tests). A loud
failure at start beats a quiet security hole.

## Part 4. Deploy the infrastructure

On your laptop, in PowerShell, in the project folder:

```powershell
winget install -e --id Microsoft.AzureCLI     # then close and reopen PowerShell
cd $HOME\code\northstar-crm
git pull
.\infra\deploy.ps1 -AllowMyIp
```

It signs you in, asks you to confirm the subscription, then runs six
numbered steps. The database takes 5 to 10 minutes the first time. At the
end it prints the app's address, the redirect URI for IT, and what to put
in GitHub.

Open the health check it prints (`.../healthz`). You should see
`{"status":"ok"}`. The app is running in Azure, and connected to its
database through Key Vault.

If it fails, read the red error. Common ones:

| Error contains | Meaning | Fix |
|---|---|---|
| `AuthorizationFailed` | Your role can't create something | Ask the subscription owner for Contributor on `northstar-rg` |
| `MissingSubscriptionRegistration` | A service isn't switched on for the subscription | Run the script again in 2 minutes, or ask the owner to register it |
| `LocationIsOfferRestricted` or `SkuNotAvailable` | That size isn't offered in the region | Tell Claude: switch the database size in `main.bicep` |
| `VaultAlreadyExists` / soft-deleted vault | A deleted vault with that name is held for 30 days | Run with `-AppName northstar2` |

## Part 5. Load the data

`-AllowMyIp` opened the database to your laptop's public address, for this
step only. With your virtual environment active:

```powershell
.\.venv\Scripts\Activate.ps1
.\infra\load-data.ps1 -Workbook "data\<workbook>.xlsx" -AdminEmails "<bob's work email>","<your work email>"
```

It creates the tables, imports the workbook, runs the reconciliation from
Lesson 3 **against the Azure database** and stops if anything doesn't
match. Then it makes Bob and you admins. Finally, it prints the command
that closes your laptop's access. Run it. Least privilege again: access
that isn't needed any more is removed.

## Part 6. Continuous delivery with GitHub Actions

`.github/workflows/deploy.yml` runs on every push:

```mermaid
flowchart LR
    P[push to main] --> T[test: 99 tests<br/>+ migrations on Postgres 16]
    P --> I[infra: compile Bicep]
    T --> D{both green and<br/>deploy enabled?}
    I --> D
    D -->|yes| Z[zip the app code] --> A[deploy to App Service] --> H[wait for /healthz = ok]
    D -->|no| S[stop: nothing deployed]
```

- **Continuous integration (CI):** every change is tested automatically.
- **Continuous delivery (CD):** every change that passes is deployed
  automatically, the same way every time.
- On start-up in Azure, `startup.sh` runs `flask db upgrade` before
  starting the web server, so the database structure always matches the
  code that's running.
- The deploy waits for `/healthz`. If the new version can't reach its
  database, the pipeline goes red and you hear about it.

Switch it on, in GitHub: your repo, **Settings**, **Secrets and variables**,
**Actions**.

1. **Secrets** tab, **New repository secret**: name
   `AZURE_WEBAPP_PUBLISH_PROFILE`, value: open `publish-profile.xml` in
   Notepad, copy everything, paste.
2. **Variables** tab: add `AZURE_WEBAPP_NAME` and `AZURE_WEBAPP_URL` (the
   script printed both), and `AZURE_DEPLOY_ENABLED` = `true`.
3. **Delete `publish-profile.xml`** from your laptop. It's a password.
4. In GitHub, **Actions**, pick the latest run, **Re-run all jobs**. Watch
   the deploy job go green.

The publish profile is a password-based credential, chosen because it
works with the Contributor role alone. Stage 10 replaces it with
**OpenID Connect**: GitHub proves who it is to Azure with a short-lived
token, and there is no stored secret at all.

## Part 7. Turning on Microsoft sign-in

Send IT the redirect URI the script printed
(`https://northstar-web-xxxxxx.azurewebsites.net/auth/callback`) to add to
the app registration. When they send the tenant ID, client ID, group ID and
client secret:

```powershell
.\infra\deploy.ps1 -AadTenantId <tenant id> -AadClientId <client id> -ManagementGroupIds <group object id>
```

It asks for the client secret with hidden typing and stores it straight
in Key Vault. Then open the app and sign in with your CRAG account.

Behind Azure's front end, the app receives plain HTTP. `ProxyFix` in
`app/__init__.py` trusts Azure's `X-Forwarded-Proto: https` header, so the
redirect URI the app sends Microsoft starts with `https://` and matches
exactly what IT registered. Without it, sign-in fails with a "redirect URI
mismatch" error, one of the most common Entra ID problems. There is a test
for this.

## Part 8. Bugs this stage caught

1. **The November template could never have worked.** It pointed the web
   app at a container registry that didn't exist, gave Key Vault no access
   rule for the app, and never passed the database address or session key
   to the app. The app would have started with the development fallbacks:
   no database, and a guessable session key. Now the template is complete,
   the app refuses unsafe settings, and both are tested.
2. **A full rollback left the database un-rebuildable.** Rolling back every
   migration left Postgres enum types behind, so building again failed.
   Found by making CI do upgrade, downgrade to nothing, upgrade, on every
   push. Fixed in the first migration.

## Exercises

1. In `main.bicep`, find the setting that stops FTP uploads. Why is FTP a
   risk?
2. Why does the Key Vault use access policies instead of Azure RBAC here?
   (Hint: read the comment, then look up what role is needed to create a
   role assignment.)
3. Run `.\infra\deploy.ps1` a second time. Which steps changed anything?
   What does "idempotent" mean here?
4. In the Azure portal, open the web app, then **Configuration**. Find
   `DATABASE_URL`. Is the password visible? What does the green tick next
   to it mean?
5. Break a test on a branch, push, and open a pull request. What does
   GitHub show? Did anything deploy?

## Words to know

| Term | Meaning |
|---|---|
| Resource group | A container for related Azure resources |
| Infrastructure as code (IaC) | Cloud resources described in versioned files |
| Bicep | Azure's language for infrastructure as code |
| PaaS | Platform as a service: Azure runs the server, you run the app |
| Managed identity | An identity Azure gives a resource, so it needs no password |
| Key Vault reference | An app setting that points to a secret instead of holding it |
| CI / CD | Test every change automatically / deploy every passing change automatically |
| Health check | A URL the platform calls to know the app is alive |
| Reverse proxy | A front server that receives traffic and passes it on (Azure's front end) |
