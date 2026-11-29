$ErrorActionPreference = "Stop"
$root = "F:\work\jx3Automatic"
$log = Join-Path $root "debug\task_setup.log"
"=== setup tasks $(Get-Date -Format o) ===" | Out-File -FilePath $log -Encoding utf8

try {
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(1)

    $tasks = @(
        @{ Name = "JX3-Huaelou-Probe"; Script = "run_probe.cmd" },
        @{ Name = "JX3-Huaelou-Signin"; Script = "run_huaelou_signin.cmd" },
        @{ Name = "JX3-Chabing-Daily"; Script = "run_chabing.cmd" },
        @{ Name = "JX3-Login"; Script = "run_login.cmd" }
    )
    foreach ($task in $tasks) {
        $action = New-ScheduledTaskAction -Execute (Join-Path $root $task.Script) -WorkingDirectory $root
        Register-ScheduledTask -TaskName $task.Name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
        "registered $($task.Name)" | Out-File -FilePath $log -Append -Encoding utf8
    }
    "SETUP_OK" | Out-File -FilePath $log -Append -Encoding utf8
} catch {
    "SETUP_FAIL $_" | Out-File -FilePath $log -Append -Encoding utf8
}
