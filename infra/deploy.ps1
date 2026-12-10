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
  [switch]$AllowMyIp   # temporarily let this laptop reach the database (for the workbook import)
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
$account = az account show 2>$null | ConvertFrom-Json
if (-not $account) { az login | Out-Null; $account = az account show | ConvertFrom-Json }
Write-Host "    Subscription: $($account.name) ($($account.id))"
$answer = Read-Host "    Deploy Northstar into this subscription? (y/n)"
if ($answer -ne "y") { Write-Host "Stopped. Use 'az account set --subscription <name>' and run again."; exit 1 }
$adminObjectId = az ad signed-in-user show --query id -o tsv

Write-Host "`n2/6 Registering the Azure services Northstar uses (first time only)..." -ForegroundColor Cyan
foreach ($ns in "Microsoft.Web", "Microsoft.DBforPostgreSQL", "Microsoft.KeyVault") {
  az provider register --namespace $ns 2>$null | Out-Null
}

Write-Host "`n3/6 Resource group $ResourceGroup in $Location..." -ForegroundColor Cyan
az group create --name $ResourceGroup --location $Location --tags app=northstar | Out-Null

Write-Host "`n4/6 Secrets: reusing existing ones if this is a re-deploy..." -ForegroundColor Cyan
$vault = az keyvault list -g $ResourceGroup --query "[0].name" -o tsv 2>$null
$dbPassword = $null; $flaskKey = $null; $aadSecret = ""
if ($vault) {
  $dbPassword = az keyvault secret show --vault-name $vault -n db-admin-password --query value -o tsv 2>$null
  $flaskKey   = az keyvault secret show --vault-name $vault -n flask-secret-key  --query value -o tsv 2>$null
  $aadSecret  = az keyvault secret show --vault-name $vault -n aad-client-secret --query value -o tsv 2>$null
  if ($aadSecret -eq "not-set-yet") { $aadSecret = "" }
}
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

Write-Host "`n6/6 Saving the GitHub deployment credential..." -ForegroundColor Cyan
$profilePath = Join-Path (Get-Location) "publish-profile.xml"
az webapp deployment list-publishing-profiles -g $ResourceGroup -n $out.webAppName.value --xml | Set-Content -Path $profilePath -Encoding utf8

Write-Host "`nDone." -ForegroundColor Green
Write-Host "  App:            $($out.webAppUrl.value)"
Write-Host "  Health check:   $($out.webAppUrl.value)/healthz"
Write-Host "  Redirect URI for CRAG IT to add:  $($out.entraRedirectUri.value)"
Write-Host "  Key Vault:      $($out.keyVaultName.value)"
Write-Host ""
Write-Host "Next, in GitHub (repo > Settings > Secrets and variables > Actions):" -ForegroundColor Yellow
Write-Host "  Secret   AZURE_WEBAPP_PUBLISH_PROFILE = the whole content of $profilePath"
Write-Host "  Variable AZURE_WEBAPP_NAME   = $($out.webAppName.value)"
Write-Host "  Variable AZURE_WEBAPP_URL    = $($out.webAppUrl.value)"
Write-Host "  Variable AZURE_DEPLOY_ENABLED = true"
Write-Host "Then DELETE $profilePath : it is a password." -ForegroundColor Yellow
