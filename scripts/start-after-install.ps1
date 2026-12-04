$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $projectRoot
$installers = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and $_.CommandLine -like '*pip install*requirements-demo.txt*'
}
foreach ($installer in $installers) {
    Wait-Process -Id $installer.ProcessId -ErrorAction SilentlyContinue
}
$env:PYTHONPATH = Join-Path $projectRoot 'src'
$env:PYTHONUTF8 = '1'
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
& $python -c 'import openai, aiohttp, numpy, sounddevice, imageio_ffmpeg, cv2, torch, ultralytics, websockets, dotenv'
if ($LASTEXITCODE -ne 0) {
    'Installation incomplete. See the installation output.' | Set-Content 'data\demo-check\startup-status.txt'
    exit 1
}
'Starting robot at http://localhost:8000/' | Set-Content 'data\demo-check\startup-status.txt'
& $python -u -m rasa 1> 'data\demo-check\robot.stdout.log' 2> 'data\demo-check\robot.stderr.log'
"Robot exited with code $LASTEXITCODE" | Set-Content 'data\demo-check\startup-status.txt'
