<#
.SYNOPSIS
  Create the read-only database login Power BI uses, with a random password
  kept in Key Vault. Safe to run again: it rotates the password.
  Run from the project folder with the virtual environment active, after
  deploy.ps1 -AllowMyIp (your laptop needs database access for this step).

.EXAMPLE
  .\infra\powerbi-reader.ps1
#>
param([string]$ResourceGroup = "northstar-rg")
$ErrorActionPreference = "Stop"

$vault = az keyvault list -g $ResourceGroup --query "[0].name" -o tsv
$pg = az postgres flexible-server list -g $ResourceGroup --query "[0].fullyQualifiedDomainName" -o tsv

# 32 random bytes -> URL-safe text. Works in Windows PowerShell 5.1 and PowerShell 7.
$bytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$password = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_').TrimEnd('=')

$env:DATABASE_URL = az keyvault secret show --vault-name $vault -n database-url --query value -o tsv
$env:POWERBI_READER_PASSWORD = $password
$env:FLASK_APP = "wsgi.py"
try {
  flask db upgrade
  flask reporting-reader
  if ($LASTEXITCODE -ne 0) { throw "Could not create the Power BI login. Read the message above." }
  az keyvault secret set --vault-name $vault -n powerbi-reader-password --value $password --output none
} finally {
  Remove-Item Env:DATABASE_URL, Env:POWERBI_READER_PASSWORD
}

Write-Host "`nPower BI connection details:" -ForegroundColor Green
Write-Host "  Server:   $pg"
Write-Host "  Database: northstar"
Write-Host "  User:     powerbi_reader"
Write-Host "  Password: in Key Vault '$vault', secret 'powerbi-reader-password'. Show it with:"
Write-Host "    az keyvault secret show --vault-name $vault -n powerbi-reader-password --query value -o tsv"
Write-Host "  Paste it straight into Power BI. Don't save it in a file or chat."
