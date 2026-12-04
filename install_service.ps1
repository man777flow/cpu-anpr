# Register ANPR as a Windows service via NSSM. Run as administrator.
#   powershell -ExecutionPolicy Bypass -File C:\anpr\install_service.ps1
# ASCII-only on purpose: Windows PowerShell 5.1 reads .ps1 as ANSI, non-ASCII breaks parsing.
# Downloads NSSM if missing. Auto-start on boot + auto-restart on crash. No reboot needed.
$ErrorActionPreference = "Stop"
$root = "C:\anpr"
$venv = "$root\venv"
$svc  = "ANPR"
$nssmDir = "$root\nssm"
$nssm = "$nssmDir\nssm.exe"

# 1. NSSM
if (-not (Test-Path $nssm)) {
    Write-Host "Downloading NSSM..."
    New-Item -ItemType Directory -Force -Path $nssmDir | Out-Null
    $zip = "$env:TEMP\nssm.zip"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri "https://nssm.cc/release/nssm-2.24.zip" -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath "$env:TEMP\nssm_x" -Force
    Copy-Item "$env:TEMP\nssm_x\nssm-2.24\win64\nssm.exe" $nssm -Force
    Remove-Item $zip, "$env:TEMP\nssm_x" -Recurse -Force -ErrorAction SilentlyContinue
}

# 2. recreate service cleanly
$exists = $false
try { & $nssm status $svc *>$null; if ($LASTEXITCODE -eq 0) { $exists = $true } } catch {}
if ($exists) {
    Write-Host "Service ${svc} exists - recreating"
    & $nssm stop $svc *>$null
    & $nssm remove $svc confirm *>$null
}
& $nssm install $svc "$venv\Scripts\python.exe" "$root\main.py"
& $nssm set $svc AppDirectory $root
& $nssm set $svc AppEnvironmentExtra "ANPR_CONFIG=$root\config.yaml"
& $nssm set $svc Start SERVICE_AUTO_START
& $nssm set $svc AppExit Default Restart
& $nssm set $svc AppRestartDelay 5000
& $nssm set $svc AppStdout "$root\logs\service.out.log"
& $nssm set $svc AppStderr "$root\logs\service.err.log"
& $nssm set $svc AppRotateFiles 1
& $nssm set $svc AppRotateBytes 10485760

# 3. start + verify
& $nssm start $svc
Start-Sleep -Seconds 4
$state = (& $nssm status $svc)
Write-Host ("Service {0} status: {1}" -f $svc, $state)
if ($state -notmatch "RUNNING") {
    Write-Host "WARNING: service not RUNNING. Check $root\logs\service.err.log"
    exit 1
}
Write-Host "OK"
