# Run the watcher every 20 minutes on Windows (Task Scheduler), hidden, while you are signed in.
# Remove with: Unregister-ScheduledTask -TaskName "5242 price watch" -Confirm:$false
$dir = Split-Path -Parent $PSScriptRoot
$py = Join-Path $dir ".venv\Scripts\pythonw.exe"          # pythonw: no console window every 20 minutes
if (-not (Test-Path $py)) { $py = Join-Path $dir ".venv\Scripts\python.exe" }
if (-not (Test-Path $py)) { $py = (Get-Command python).Source }
$action = New-ScheduledTaskAction -Execute $py -Argument "-m towerwatch check" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 20)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "5242 price watch" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "Installed: '5242 price watch' runs every 20 minutes. One line per check goes to $dir\data\checks.log"
