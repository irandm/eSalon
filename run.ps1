<#
.SYNOPSIS
    Create (if needed), activate, and run Rabo in a Conda environment on Windows.

.EXAMPLE
    .\run.ps1
    .\run.ps1 -Reinstall          # force dependency reinstall
    .\run.ps1 -SkipModels         # skip the model-weights fetch
    .\run.ps1 -NoRun              # set up but don't launch
#>

[CmdletBinding()]
param(
    [string]$EnvName = "rasaboom",
    [string]$PythonVersion = "3.11",
    [switch]$Reinstall,
    [switch]$SkipModels,
    [switch]$NoRun
)

# System-level packages from conda-forge: ffmpeg (Opus codec), webrtcvad (VAD).
$CondaForgePackages = @("ffmpeg", "webrtcvad")

# Don't set $ErrorActionPreference = "Stop" globally: in PowerShell 5.1 it turns
# any native program's stderr into a terminating error. We check $LASTEXITCODE
# after each native command instead.

Set-Location -Path $PSScriptRoot -ErrorAction Stop

function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }

# 1. conda available?
if (-not (Get-Command conda -ErrorAction SilentlyContinue)) {
    Write-Error "'conda' was not found on your PATH. Install Miniconda/Anaconda, or open an 'Anaconda PowerShell Prompt' and re-run this script. Download: https://docs.conda.io/en/latest/miniconda.html"
    exit 1
}

# Load conda's PowerShell hook so `conda activate` works inside this script.
$condaBase = (& conda info --base).Trim()
$hook = Join-Path $condaBase "shell\condabin\conda-hook.ps1"
if (Test-Path $hook) { & $hook }

# 2. Create the env if needed
$envExists = (& conda env list) -match "(^|[\\/])$([regex]::Escape($EnvName))\s"

if (-not $envExists) {
    Write-Step "Conda env '$EnvName' not found - creating it (Python $PythonVersion)..."
    # --override-channels avoids the 'defaults' channel (HTTP 403 under Anaconda's
    # commercial-use terms).
    & conda create -y -n $EnvName -c conda-forge --override-channels "python=$PythonVersion"
    if ($LASTEXITCODE -ne 0) { throw "conda create failed." }
    $freshInstall = $true
} else {
    Write-Step "Conda env '$EnvName' already exists - reusing it."
    $freshInstall = $false
}

# 3. Activate
Write-Step "Activating '$EnvName'..."
conda activate $EnvName
if ($LASTEXITCODE -ne 0) { throw "Failed to activate conda env '$EnvName'." }

# 4. Install dependencies (fresh env, -Reinstall, or a half-built env)
$needsInstall = $freshInstall -or $Reinstall
if (-not $needsInstall) {
    python -c "import rasa, ultralytics" 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Step "Core packages missing - (re)installing dependencies..."
        $needsInstall = $true
    }
}

if ($needsInstall) {
    Write-Step "Installing system-level dependencies via conda-forge ($($CondaForgePackages -join ', '))..."
    & conda install -y -n $EnvName -c conda-forge --override-channels @CondaForgePackages
    if ($LASTEXITCODE -ne 0) { throw "conda install of system dependencies failed." }

    Write-Step "Installing Python dependencies..."
    python -m pip install --upgrade pip

    $pipNet = @("--timeout", "120", "--retries", "10")

    Write-Step "Installing CUDA PyTorch (torch, torchvision, torchaudio) from the cu126 index..."
    python -m pip install @pipNet --index-url https://download.pytorch.org/whl/cu126 torch torchvision torchaudio
    if ($LASTEXITCODE -ne 0) { throw "pip install of CUDA torch/torchvision/torchaudio failed." }
    python -c "import torch; print('Torch', torch.__version__, '| CUDA available:', torch.cuda.is_available())"

    # Everything else from PyPI. torch is already satisfied, so these won't pull a
    # CPU wheel over the CUDA one.
    Write-Step "Installing the remaining requirements from PyPI..."
    python -m pip install @pipNet -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install -r requirements.txt failed." }

    Write-Step "Installing the package (editable)..."
    python -m pip install -e .
    if ($LASTEXITCODE -ne 0) { throw "pip install -e . failed." }

    # Pre-fetch the ffmpeg binary so the first audio turn doesn't stall on it.
    Write-Step "Pre-warming the imageio-ffmpeg binary..."
    python -c "import imageio_ffmpeg; print('ffmpeg ready:', imageio_ffmpeg.get_ffmpeg_exe())"
} else {
    Write-Step "Dependencies assumed installed (pass -Reinstall to force)."
}

# 5. Ensure .env exists
if (-not (Test-Path ".env")) {
    Write-Step ".env not found - copying from .env.example."
    Copy-Item ".env.example" ".env" -ErrorAction Stop
    Write-Host "  ! Edit .env and add your GEMINI_API_KEY before the app will work." -ForegroundColor Yellow
}

# 6. Fetch model weights if missing
if (-not $SkipModels) {
    Write-Step "Fetching model weights..."
    python scripts/setup_models.py
}

# 7. Run
if ($NoRun) {
    Write-Step "Setup complete. Skipping launch (-NoRun). Run it with:  python -m rasa"
    exit 0
}

Write-Step "Starting Rabo...  (avatar: http://localhost:8000/  |  dashboard: http://localhost:8000/dashboard.html)"
python -m rasa
