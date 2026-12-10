<#
.SYNOPSIS
  Backup restore drill: restore the database to a new, temporary server as
  it was one hour ago, check the data is there, then delete the copy.
  Do this before go-live and then every quarter, and write the result in
  docs/runbook.md. A backup nobody has restored is only a hope.

.EXAMPLE
  .\infra\restore-test.ps1            # restore, compare, delete the copy
  .\infra\restore-test.ps1 -Keep      # keep the copy to look around (costs about USD 0.50 a day)
#>
param(
  [string]$ResourceGroup = "northstar-rg",
  [int]$HoursAgo = 1,
  [switch]$Keep
)
$ErrorActionPreference = "Stop"
$started = Get-Date

$source = az postgres flexible-server list -g $ResourceGroup --query "[0].name" -o tsv
$vault = az keyvault list -g $ResourceGroup --query "[0].name" -o tsv
$copy = "$source-drill-$(Get-Date -Format yyyyMMddHHmm)"
$pointInTime = (Get-Date).ToUniversalTime().AddHours(-$HoursAgo).ToString("yyyy-MM-ddTHH:mm:ssZ")

Write-Host "1/4 Restoring $source as it was at $pointInTime (UTC) into $copy (10 to 20 minutes)..." -ForegroundColor Cyan
az postgres flexible-server restore -g $ResourceGroup --name $copy --source-server $source --restore-time $pointInTime --output none
if ($LASTEXITCODE -ne 0) { throw "Restore failed. Read the error above." }

Write-Host "2/4 Letting this laptop reach the copy..." -ForegroundColor Cyan
$myIp = (Invoke-RestMethod "https://api.ipify.org").Trim()
az postgres flexible-server firewall-rule create -g $ResourceGroup --name $copy --rule-name DrillLaptop `
  --start-ip-address $myIp --end-ip-address $myIp --output none

Write-Host "3/4 Comparing the copy with live..." -ForegroundColor Cyan
$live = az keyvault secret show --vault-name $vault -n database-url --query value -o tsv
$copyHost = az postgres flexible-server show -g $ResourceGroup --name $copy --query fullyQualifiedDomainName -o tsv
$sourceHost = az postgres flexible-server show -g $ResourceGroup --name $source --query fullyQualifiedDomainName -o tsv
$restored = $live.Replace($sourceHost, $copyHost)
try {
  python -m scripts.compare_databases --live $live --restored $restored
  $passed = ($LASTEXITCODE -eq 0)
} finally {
  Remove-Variable live, restored
}

if ($Keep) {
  Write-Host "4/4 Keeping $copy. Delete it when done:" -ForegroundColor Yellow
  Write-Host "  az postgres flexible-server delete -g $ResourceGroup --name $copy --yes"
} else {
  Write-Host "4/4 Deleting the copy $copy..." -ForegroundColor Cyan
  az postgres flexible-server delete -g $ResourceGroup --name $copy --yes --output none
}
$minutes = [int]((Get-Date) - $started).TotalMinutes
$result = if ($passed) { "PASSED" } else { "FAILED" }
Write-Host "`nAdd this line to docs/runbook.md under 'Restore drills':" -ForegroundColor Green
Write-Host "| $(Get-Date -Format yyyy-MM-dd) | point in time $pointInTime | $result | $minutes min | $env:USERNAME |"
if (-not $passed) { exit 1 }
