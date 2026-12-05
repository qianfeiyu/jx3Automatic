# 注册 JX3-Shenxing 计划任务（只需管理员跑一次）。
# 作用：让神行千里以后可以由普通权限的 schtasks /run 拉起，不再每次点 UAC。
# 用法（管理员 PowerShell）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File F:\work\jx3Automatic\tools\setup_shenxing_task.ps1
#
# 参照 JX3-Login 的注册方式：任务直接执行 run_shenxing.cmd，无触发器，
# 只靠 schtasks /run 手动拉起。
$ErrorActionPreference = "Stop"
$root = "F:\work\jx3Automatic"
$taskName = "JX3-Shenxing"
$cmd = Join-Path $root "run_shenxing.cmd"
$log = Join-Path $root "debug\shenxing_setup.log"

function Write-Log([string]$text) {
    $line = "$(Get-Date -Format o) $text"
    $line | Out-File -FilePath $log -Append -Encoding utf8
    Write-Host $line
}

"scheduled task setup $(Get-Date -Format o)" | Out-File -FilePath $log -Encoding utf8
Write-Log "PowerShell $($PSVersionTable.PSVersion)"

$elevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Log "elevated=$elevated"
if (-not $elevated) {
    Write-Log "SETUP_FAIL 不是管理员权限。请在「管理员 PowerShell」里运行（Win+X → 终端(管理员)）。"
    "SETUP_FAIL 不是管理员权限：请用管理员 PowerShell 运行"
    exit 1
}

try {
    if (-not (Test-Path $cmd)) { throw "找不到 $cmd" }
    $user = "$env:USERDOMAIN\$env:USERNAME"
    Write-Log "user=$user cmd=$cmd"

    $registered = $false
    try {
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet `
            -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -MultipleInstances IgnoreNew `
            -Hidden
        $action = New-ScheduledTaskAction -Execute $cmd -WorkingDirectory $root
        Register-ScheduledTask -TaskName $taskName -Action $action `
            -Principal $principal -Settings $settings -Force | Out-Null
        $registered = $true
        Write-Log "registered via Register-ScheduledTask (no trigger)"
    } catch {
        Write-Log "Register-ScheduledTask 失败：$_"
    }

    if (-not $registered) {
        Write-Log "SETUP_FAIL 注册失败，请把上面的报错发出来"
        "SETUP_FAIL 注册失败"
        exit 1
    }

    & schtasks /query /tn $taskName *> $null
    if ($LASTEXITCODE -ne 0) { throw "任务 $taskName 查询不到，注册可能没生效" }
    $info = (& schtasks /query /tn $taskName /fo LIST /v 2>&1 | Out-String).Trim()
    Write-Log "query: $info"
    Write-Log "SETUP_OK"
    "SETUP_OK"
} catch {
    Write-Log "SETUP_FAIL $_"
    "SETUP_FAIL $_"
    exit 1
}
