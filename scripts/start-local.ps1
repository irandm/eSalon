param([int]$Port = 3000)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not (Test-Path -LiteralPath 'node_modules/next/dist/bin/next')) {
    throw 'Dependencies missing. Run pnpm install --frozen-lockfile in this project first.'
}
if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
    New-Item -ItemType Directory -Force -Path '.local' | Out-Null
    $nodePath = (Get-Command node -ErrorAction Stop).Source
    $process = Start-Process -FilePath $nodePath -ArgumentList 'node_modules/next/dist/bin/next','dev','--hostname','127.0.0.1','--port',$Port -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput '.local/dev.stdout.log' -RedirectStandardError '.local/dev.stderr.log' -PassThru
    $process.Id | Set-Content -LiteralPath '.local/dev.pid'
}
for ($attempt=0; $attempt -lt 30; $attempt++) {
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        Write-Output "e Salon: http://127.0.0.1:$Port/"
        Write-Output "Customers: http://127.0.0.1:$Port/customer/"
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
throw 'Server did not start. Inspect .local/dev.stderr.log.'
