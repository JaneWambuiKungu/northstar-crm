<#
.SYNOPSIS
  Create or update Northstar's Azure resources. Safe to run again: it reuses
  the existing passwords and keys instead of changing them.

.EXAMPLE
  # first deploy, before CRAG IT has sent the sign-in details
  .\infra\deploy.ps1

.EXAMPLE
  # after IT sends them (you will be asked for the client secret, it is never shown)
  .\infra\deploy.ps1 -AadTenantId <tenant-id> -AadClientId <client-id> -ManagementGroupIds <group-object-id>

.EXAMPLE
  # go-live (Lesson 10): alerts to your inbox, and switch off password deploys
  # once GitHub deploys without one
  .\infra\deploy.ps1 -AlertEmail you@crag.co.ke -NoBasicPublishing

.NOTES
  Needs the Azure CLI (winget install -e --id Microsoft.AzureCLI) and the
  Contributor role on the resource group (or subscription). Lesson 5 walks
  through every step.
#>
param(
  [string]$ResourceGroup = "northstar-rg",
  [string]$Location = "southafricanorth",
  [string]$AppName = "northstar",
  [string]$AadTenantId = "",
  [string]$AadClientId = "",
  [string]$ManagementGroupIds = "",
  [string]$AlertEmail = "",   # who gets "Northstar is down" emails
  [switch]$AllowMyIp,         # temporarily let this laptop reach the database (for the workbook import)
  [switch]$NoBasicPublishing  # turn off publish-profile deploys (after passwordless deploys work)
)
$ErrorActionPreference = "Stop"

function New-Secret([int]$Length) {
  # Letters and digits only: safe inside a database URL, and with upper case,
  # lower case and digits it meets Postgres' password complexity rules.
  $chars = [char[]]"ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
  $bytes = [byte[]]::new($Length)
  # Create().GetBytes works in both Windows PowerShell 5.1 and PowerShell 7
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $s = -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
  return "Ns" + $s + "7"   # guarantees upper, lower and digit
}

Write-Host "`n1/6 Checking Azure sign-in..." -ForegroundColor Cyan
# Windows PowerShell 5.1 turns any error text from a program into a script-
# stopping error while ErrorActionPreference is "Stop", even with 2>$null.
# Where a failure is expected and handled, relax it briefly.
$ErrorActionPreference = "Continue"
$account = az account show 2>$null | ConvertFrom-Json
$ErrorActionPreference = "Stop"
if (-not $account) { az login | Out-Null; $account = az account show | ConvertFrom-Json }
Write-Host "    Subscription: $($account.name) ($($account.id))"
$answer = Read-Host "    Deploy Northstar into this subscription? (y/n)"
if ($answer -ne "y") { Write-Host "Stopped. Use 'az account set --subscription <name>' and run again."; exit 1 }
$adminObjectId = az ad signed-in-user show --query id -o tsv

Write-Host "`n2/6 Registering the Azure services Northstar uses (first time only)..." -ForegroundColor Cyan
foreach ($ns in "Microsoft.Web", "Microsoft.DBforPostgreSQL", "Microsoft.KeyVault",
                "Microsoft.OperationalInsights", "Microsoft.Insights", "Microsoft.ManagedIdentity") {
  az provider register --namespace $ns 2>$null | Out-Null
}

Write-Host "`n3/6 Resource group $ResourceGroup in $Location..." -ForegroundColor Cyan
az group create --name $ResourceGroup --location $Location --tags app=northstar | Out-Null

Write-Host "`n4/6 Secrets: reusing existing ones if this is a re-deploy..." -ForegroundColor Cyan
$ErrorActionPreference = "Continue"
$vault = az keyvault list -g $ResourceGroup --query "[0].name" -o tsv 2>$null
$dbPassword = $null; $flaskKey = $null; $aadSecret = ""
if ($vault) {
  $dbPassword = az keyvault secret show --vault-name $vault -n db-admin-password --query value -o tsv 2>$null
  $flaskKey   = az keyvault secret show --vault-name $vault -n flask-secret-key  --query value -o tsv 2>$null
  $aadSecret  = az keyvault secret show --vault-name $vault -n aad-client-secret --query value -o tsv 2>$null
  if ($aadSecret -eq "not-set-yet") { $aadSecret = "" }
}
$ErrorActionPreference = "Stop"
if (-not $dbPassword) { $dbPassword = New-Secret 28; Write-Host "    New database password generated (stored only in Key Vault)" }
if (-not $flaskKey)   { $flaskKey   = New-Secret 48; Write-Host "    New session signing key generated (stored only in Key Vault)" }
if ($AadClientId -and -not $aadSecret) {
  $secure = Read-Host "    Paste the client secret from CRAG IT (input hidden)" -AsSecureString
  $aadSecret = [System.Net.NetworkCredential]::new("", $secure).Password
}
$myIp = ""
if ($AllowMyIp) { $myIp = (Invoke-RestMethod "https://api.ipify.org").Trim(); Write-Host "    Allowing this laptop ($myIp) to reach the database" }

# Secure values go in a parameters file that is deleted straight after,
# so they never appear in the command history or the process list.
$paramFile = Join-Path $env:TEMP "northstar-params-$([guid]::NewGuid()).json"
@{
  '$schema' = "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#"
  contentVersion = "1.0.0.0"
  parameters = @{
    appName            = @{ value = $AppName }
    location           = @{ value = $Location }
    dbAdminPassword    = @{ value = $dbPassword }
    flaskSecretKey     = @{ value = $flaskKey }
    aadTenantId        = @{ value = $AadTenantId }
    aadClientId        = @{ value = $AadClientId }
    aadClientSecret    = @{ value = $aadSecret }
    managementGroupIds = @{ value = $ManagementGroupIds }
    adminObjectId      = @{ value = $adminObjectId }
    adminClientIp      = @{ value = $myIp }
    alertEmail         = @{ value = $AlertEmail }
    allowBasicPublishing = @{ value = (-not $NoBasicPublishing.IsPresent) }
  }
} | ConvertTo-Json -Depth 5 | ForEach-Object {
  # UTF-8 without a byte-order mark: Windows PowerShell 5.1's Set-Content
  # would add one, which can confuse the Azure CLI's JSON reader.
  [System.IO.File]::WriteAllText($paramFile, $_)
}

Write-Host "`n5/6 Deploying (the database takes 5 to 10 minutes the first time)..." -ForegroundColor Cyan
try {
  $out = az deployment group create -g $ResourceGroup -n "northstar-$(Get-Date -Format yyyyMMdd-HHmmss)" `
    --template-file "$PSScriptRoot\main.bicep" --parameters "@$paramFile" `
    --query properties.outputs | ConvertFrom-Json
} finally {
  Remove-Item $paramFile -ErrorAction SilentlyContinue
}
if (-not $out) { throw "Deployment failed. Read the error above; Lesson 5 lists the common ones." }

Write-Host "`n6/6 Letting GitHub deploy without a password..." -ForegroundColor Cyan
# Needs Owner or User Access Administrator. A Contributor gets "authorization
# failed": that's expected, and the fallback below keeps you deploying.
$ErrorActionPreference = "Continue"
az role assignment create --assignee-object-id (az identity show -g $ResourceGroup -n "$AppName-deploy-$($out.resourceSuffix.value)" --query principalId -o tsv) `
  --assignee-principal-type ServicePrincipal --role "Website Contributor" `
  --scope (az webapp show -g $ResourceGroup -n $out.webAppName.value --query id -o tsv) --output none 2>$null
$passwordless = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = "Stop"

Write-Host "`nDone." -ForegroundColor Green
Write-Host "  App:            $($out.webAppUrl.value)"
Write-Host "  Health check:   $($out.webAppUrl.value)/healthz"
Write-Host "  Redirect URI for CRAG IT to add:  $($out.entraRedirectUri.value)"
Write-Host "  Key Vault:      $($out.keyVaultName.value)"
Write-Host ""
Write-Host "In GitHub (repo > Settings > Secrets and variables > Actions > Variables):" -ForegroundColor Yellow
Write-Host "  AZURE_WEBAPP_NAME    = $($out.webAppName.value)"
Write-Host "  AZURE_WEBAPP_URL     = $($out.webAppUrl.value)"
Write-Host "  AZURE_DEPLOY_ENABLED = true"
if ($passwordless) {
  Write-Host "  AZURE_CLIENT_ID       = $($out.deployClientId.value)"
  Write-Host "  AZURE_TENANT_ID       = $($out.tenantId.value)"
  Write-Host "  AZURE_SUBSCRIPTION_ID = $($out.subscriptionId.value)"
  Write-Host "These three are identifiers, not passwords. GitHub now deploys with no stored secret." -ForegroundColor Green
  Write-Host "Delete the AZURE_WEBAPP_PUBLISH_PROFILE secret if you added one, then run again with -NoBasicPublishing."
} elseif (-not $NoBasicPublishing) {
  $profilePath = Join-Path (Get-Location) "publish-profile.xml"
  az webapp deployment list-publishing-profiles -g $ResourceGroup -n $out.webAppName.value --xml | Set-Content -Path $profilePath -Encoding utf8
  Write-Host "  Secret AZURE_WEBAPP_PUBLISH_PROFILE = the whole content of $profilePath"
  Write-Host "Then DELETE $profilePath : it is a password." -ForegroundColor Yellow
  Write-Host ""
  Write-Host "To deploy without a password later, ask someone with Owner rights to run:" -ForegroundColor Yellow
  Write-Host "  $($out.deployGrantCommand.value)"
  Write-Host "then run this script again."
}
