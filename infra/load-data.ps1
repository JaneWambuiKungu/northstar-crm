<#
.SYNOPSIS
  One-time: load the workbook into the Azure database, check it reconciles,
  and make the first admins. Run from the project folder with the virtual
  environment active, after deploy.ps1 -AllowMyIp.

.EXAMPLE
  .\infra\load-data.ps1 -Workbook "data\Northstar.xlsx" -AdminEmails "bob@crag.co.ke","jane@crag.co.ke"
#>
param(
  [Parameter(Mandatory)] [string]$Workbook,
  [Parameter(Mandatory)] [string[]]$AdminEmails,
  [string]$ResourceGroup = "northstar-rg"
)
$ErrorActionPreference = "Stop"
$vault = az keyvault list -g $ResourceGroup --query "[0].name" -o tsv
$env:DATABASE_URL = az keyvault secret show --vault-name $vault -n database-url --query value -o tsv
$env:FLASK_APP = "wsgi.py"
$env:FLASK_ENV = "development"   # local tools only; the app in Azure runs as production
$env:DEV_LOGIN_ENABLED = "false"
try {
  flask db upgrade
  python -m scripts.seed_from_excel $Workbook --report data\azure_data_quality_report.csv
  if ($LASTEXITCODE -ne 0) { throw "Import stopped. Read the message above." }
  python -m scripts.reconcile_workbook $Workbook --out data\azure_reconciliation_report.md
  if ($LASTEXITCODE -ne 0) { throw "Reconciliation FAILED: the database does not match the workbook." }
  foreach ($email in $AdminEmails) { flask grant-admin $email }
} finally {
  Remove-Item Env:DATABASE_URL
}
Write-Host "`nLoaded and reconciled. Now close the laptop's database access:" -ForegroundColor Green
$pg = az postgres flexible-server list -g $ResourceGroup --query "[0].name" -o tsv
Write-Host "  az postgres flexible-server firewall-rule delete -g $ResourceGroup -n $pg --rule-name AdminLaptop --yes"
