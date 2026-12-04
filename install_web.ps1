# Register ANPR web UI as a Windows service via NSSM. ASCII-only. Run as administrator.
$ErrorActionPreference = "Stop"
$root = "C:\anpr"
$venv = "$root\venv"
$svc  = "ANPR-Web"
$nssm = "$root\nssm\nssm.exe"
$port = 8080

# firewall rule for LAN access (idempotent)
if (-not (Get-NetFirewallRule -Name "ANPR-Web" -EA SilentlyContinue)) {
    New-NetFirewallRule -Name "ANPR-Web" -DisplayName "ANPR Web UI" -Enabled True `
        -Direction Inbound -Protocol TCP -LocalPort $port -Action Allow | Out-Null
}

$exists = $false
try { & $nssm status $svc *>$null; if ($LASTEXITCODE -eq 0) { $exists = $true } } catch {}
if ($exists) { & $nssm stop $svc *>$null; & $nssm remove $svc confirm *>$null }

& $nssm install $svc "$venv\Scripts\python.exe" "$root\web.py"
& $nssm set $svc AppDirectory $root
& $nssm set $svc AppEnvironmentExtra "ANPR_CONFIG=$root\config.yaml" "ANPR_WEB_PORT=$port"
& $nssm set $svc Start SERVICE_AUTO_START
& $nssm set $svc AppExit Default Restart
& $nssm set $svc AppRestartDelay 5000
& $nssm set $svc AppStdout "$root\logs\web.out.log"
& $nssm set $svc AppStderr "$root\logs\web.err.log"
& $nssm set $svc AppRotateFiles 1
& $nssm set $svc AppRotateBytes 10485760
& $nssm start $svc
Start-Sleep -Seconds 4
$state = (& $nssm status $svc)
Write-Host ("Service {0} status: {1}" -f $svc, $state)
