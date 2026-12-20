# One-command setup for Windows: install, phone alerts, first check, check every 20 minutes.
# In PowerShell, from the project folder:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
param([switch]$NoSchedule)
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $PSScriptRoot
Set-Location $dir
function Say($t) { Write-Host ""; Write-Host $t -ForegroundColor Cyan }

$pyExe = $null; $pyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) { $pyExe = "py"; $pyArgs = @("-3") }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $pyExe = "python" }
elseif (Get-Command python3 -ErrorAction SilentlyContinue) { $pyExe = "python3" }
if (-not $pyExe) { Write-Host "Python is not installed. Get it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') and run this again."; exit 1 }
& $pyExe @pyArgs -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) { Write-Host "Python 3.10 or newer is needed. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH')"; exit 1 }

Say "1/5  Installing (a few minutes the first time)"
if (-not (Test-Path ".venv")) { & $pyExe @pyArgs -m venv .venv }
$py = Join-Path $dir ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = Join-Path $dir ".venv/bin/python" }   # PowerShell on Mac/Linux
& $py -m pip install -q --upgrade pip
& $py -m pip install -q -r requirements.txt
if ($env:CHROMIUM_PATH) { Write-Host "Using the Chromium at CHROMIUM_PATH" } else { & $py -m playwright install chromium }

Say "2/5  Phone alerts"
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
$envText = Get-Content ".env"
if (-not ($envText | Where-Object { $_ -match '^NTFY_TOPIC=.+' })) {
  $rand = & $py -c "import secrets; print(secrets.token_hex(6))"
  $envText = $envText -replace '^NTFY_TOPIC=.*', "NTFY_TOPIC=5242-watch-$rand"
  Set-Content ".env" $envText
}
$topicLine = (Get-Content ".env") | Where-Object { $_ -match '^NTFY_TOPIC=' } | Select-Object -First 1
$topic = ($topicLine -split "=", 2)[1]
if (-not (Test-Path "config.yaml")) { Set-Content "config.yaml" "alerts:`n  channels:`n    ntfy: {enabled: true}" }
Write-Host "On your phone: install the free 'ntfy' app, tap +, and subscribe to this topic:"
Write-Host ""
Write-Host "    $topic" -ForegroundColor Yellow
Write-Host ""
Write-Host "(Keep it private: anyone who knows the topic name can read your alerts.)"
if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) { Read-Host "Press Enter once you have subscribed" | Out-Null }

Say "3/5  Sending a test alert"
& $py -m towerwatch test-alert
if ($LASTEXITCODE -ne 0) { Write-Host "The test alert did not reach ntfy. Check the topic in the app and in .env." }

Say "4/5  First price check (takes a few minutes)"
& $py -m towerwatch check

if (-not $NoSchedule) {
  Say "5/5  Checking every 20 minutes from now on"
  & (Join-Path $PSScriptRoot "install_windows.ps1")
} else { Say "5/5  Skipped the schedule (-NoSchedule)" }
Write-Host ""
Write-Host "Done. Dashboard: $dir\data\report.html   (open it any time: .venv\Scripts\python -m towerwatch report --open)"
