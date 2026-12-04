# Prepare the ANPR environment on Windows. Run as administrator:
#   powershell -ExecutionPolicy Bypass -File C:\anpr\setup_env.ps1
# Idempotent: a second run does not break a working install. No reboot required.
$ErrorActionPreference = "Stop"
$root = "C:\anpr"
$venv = "$root\venv"

Write-Host "== ANPR setup ==" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $root, "$root\data", "$root\data\frames", "$root\logs" | Out-Null

# Exclude the work folder from Defender (downloads of models/NSSM and the service should not be blocked)
try { Add-MpPreference -ExclusionPath $root -ErrorAction Stop; Write-Host "Defender: $root added to exclusions" }
catch { Write-Host "Defender: could not add exclusion ($_) — not critical" -ForegroundColor Yellow }

# 1. Python 3.11+
$py = Get-Command python -ErrorAction SilentlyContinue
$okVer = $false
if ($py) {
    $v = (& python -c "import sys;print('%d.%d'%sys.version_info[:2])") 2>$null
    if ($v -and [version]$v -ge [version]"3.11") { $okVer = $true; Write-Host "Python $v found" }
}
if (-not $okVer) {
    Write-Host "Python 3.11+ not found. Downloading the installer from python.org..." -ForegroundColor Yellow
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $exe = "$env:TEMP\python-3.11.9-amd64.exe"
    Invoke-WebRequest -Uri "https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe" -OutFile $exe
    # silent all-users install, add to PATH, no test suite
    Start-Process -FilePath $exe -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0" -Wait
    Remove-Item $exe -ErrorAction SilentlyContinue
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("Path","User")
    $py2 = Get-Command python -ErrorAction SilentlyContinue
    if (-not $py2) { $env:Path += ";C:\Program Files\Python311;C:\Program Files\Python311\Scripts" }
}

# 2. venv
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    Write-Host "Creating venv $venv" -ForegroundColor Cyan
    & python -m venv $venv
}
$vpy = "$venv\Scripts\python.exe"

# 3. torch CPU + the rest
& $vpy -m pip install --upgrade pip
Write-Host "Installing torch (CPU)..." -ForegroundColor Cyan
& $vpy -m pip install torch --index-url https://download.pytorch.org/whl/cpu
Write-Host "Installing ANPR dependencies..." -ForegroundColor Cyan
& $vpy -m pip install -r "$root\requirements.txt"

Write-Host "Done. Import check:" -ForegroundColor Green
& $vpy -c "import cv2, yaml, ultralytics; print('cv2', cv2.__version__); import fast_alpr; print('fast_alpr OK')"
