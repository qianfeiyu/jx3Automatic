# Register the "flight demo capture" scheduled task (requires admin).
# Called by setup_flight_task.bat, which self-elevates first.
$ErrorActionPreference = "Stop"
$root = "F:\work\jx3Automatic"
$log = Join-Path $root "debug\task_setup_flight.log"
"=== setup flight task $(Get-Date -Format o) ===" | Out-File -FilePath $log -Encoding utf8

try {
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(1)

    $pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
    $script = Join-Path $root "tools\flight_record_task.py"
    if (-not (Test-Path $pythonw)) { throw "pythonw not found: $pythonw" }
    if (-not (Test-Path $script)) { throw "recorder not found: $script" }

    $arg = "`"$script`" --seconds 120 --countdown 6 --wait-window 30 --quest"
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument $arg -WorkingDirectory $root

    Register-ScheduledTask -TaskName "JX3-Flight-Record" -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
    "registered JX3-Flight-Record (RunLevel=Highest, Interactive)" | Out-File -FilePath $log -Append -Encoding utf8
    "SETUP_OK" | Out-File -FilePath $log -Append -Encoding utf8
} catch {
    "SETUP_FAIL $($_.Exception.Message)" | Out-File -FilePath $log -Append -Encoding utf8
}
