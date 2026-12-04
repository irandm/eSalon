param([Parameter(Mandatory=$true)][ValidatePattern('^[a-z0-9]{20}$')][string]$ProjectRef)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not (Get-Command supabase -ErrorAction SilentlyContinue)) {
    throw 'Supabase CLI is required. See docs/RELEASE.fa.md. No files were deployed.'
}
# Uses the authenticated CLI session and supabase/config.toml. Secrets are never
# passed in process arguments, printed, or included in the browser build.
foreach ($functionName in @('payment-create','payment-status','payment-callback')) {
    & supabase functions deploy $functionName --project-ref $ProjectRef
    if ($LASTEXITCODE -ne 0) { throw "Deployment failed: $functionName" }
}
Write-Output 'Payment functions deployed. Complete the acceptance checks before accepting live payments.'
