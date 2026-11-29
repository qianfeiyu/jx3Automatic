# 注册 JX3-KeyServer 计划任务（只需管理员跑一次）。
# 作用：让提权按键服务以后可以由普通权限的 schtasks /run 拉起，不再每次点 UAC。
# 用法（管理员 PowerShell）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File F:\work\jx3Automatic\tools\setup_keyserver_task.ps1 -StartNow
#
# 2026-11-22 记：New-ScheduledTaskTrigger -Once -At 在本机 PowerShell 上返回 null
# （Register-ScheduledTask 报「参数 Trigger 为 Null」），所以改成注册「无触发器」任务，
# 只靠 schtasks /run 手动拉起；再失败就退回 schtasks /create /xml。
param(
    [switch]$StartNow
)
$ErrorActionPreference = "Stop"
$root = "F:\work\jx3Automatic"
$taskName = "JX3-KeyServer"
$log = Join-Path $root "debug\keyserver_setup.log"

function Write-Log([string]$text) {
    $line = "$(Get-Date -Format o) $text"
    $line | Out-File -FilePath $log -Append -Encoding utf8
    Write-Host $line
}

"scheduled task setup $(Get-Date -Format o)" | Out-File -FilePath $log -Encoding utf8
Write-Log "PowerShell $($PSVersionTable.PSVersion) 宿主=$([System.Diagnostics.Process]::GetCurrentProcess().ProcessName)"

# 先确认真的提权了：非管理员时 Register-ScheduledTask 只会报「拒绝访问」，
# 而 schtasks /create /rl HIGHEST 也一样被拒，早点说清楚省得白忙。
$elevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Log "elevated=$elevated"
if (-not $elevated) {
    Write-Log "SETUP_FAIL 不是管理员权限。请在「管理员 PowerShell」里运行（Win+X → 终端(管理员)）。"
    "SETUP_FAIL 不是管理员权限：请用管理员 PowerShell 运行"
    exit 1
}

try {
    $python = Join-Path $root ".venv\Scripts\pythonw.exe"
    if (-not (Test-Path $python)) { throw "找不到 pythonw.exe: $python" }
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $arguments = "`"$root\tools\keyserver_launcher.py`" --seconds 14400"
    Write-Log "user=$user pythonw=$python"

    $registered = $false
    try {
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet `
            -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -MultipleInstances IgnoreNew `
            -Hidden
        $action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
        # 不传 -Trigger：无触发器任务只能用 schtasks /run 拉，正是我们要的
        Register-ScheduledTask -TaskName $taskName -Action $action `
            -Principal $principal -Settings $settings -Force | Out-Null
        $registered = $true
        Write-Log "registered via Register-ScheduledTask (no trigger)"
    } catch {
        Write-Log "Register-ScheduledTask 失败：$_  → 退回 XML 方案"
    }

    if (-not $registered) {
        $xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>JX3 elevated PS/2 key server (on demand)</Description>
  </RegistrationInfo>
  <Triggers />
  <Principals>
    <Principal id="Author">
      <UserId>$user</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$python</Command>
      <Arguments>$arguments</Arguments>
      <WorkingDirectory>$root</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@
        $xmlPath = Join-Path $root "debug\JX3-KeyServer.xml"
        [System.IO.File]::WriteAllText($xmlPath, $xml, [System.Text.UnicodeEncoding]::new($false, $true))
        # 2>&1 必须带上：schtasks 的错误走 stderr，漏了就会「静默失败还报成功」
        $out = (& schtasks /create /tn $taskName /xml $xmlPath /f 2>&1 | Out-String).Trim()
        $code = $LASTEXITCODE
        Write-Log "schtasks /create exit=$code out=$out"
        if (Test-Path $xmlPath) { Remove-Item $xmlPath -Force }
        if ($code -ne 0) { throw "schtasks /create 失败（exit=$code）：$out" }
        $registered = $true
        Write-Log "registered via schtasks /xml"
    }

    # 注册后必须复核：任务真的在，才算成功
    & schtasks /query /tn $taskName *> $null
    if ($LASTEXITCODE -ne 0) { throw "任务 $taskName 查询不到，注册可能没生效" }
    $info = (& schtasks /query /tn $taskName /fo LIST /v 2>&1 | Out-String).Trim()
    Write-Log "query: $info"

    if ($StartNow) {
        # 先清掉旧的 pythonw（只认本项目的解释器），避免多开
        Get-Process pythonw -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -and $_.Path.StartsWith($root) } |
            Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
        $runOut = (& schtasks /run /tn $taskName 2>&1 | Out-String).Trim()
        Write-Log "schtasks /run exit=$LASTEXITCODE out=$runOut"
        Start-Sleep -Seconds 4
        $state = (& schtasks /query /tn $taskName /fo LIST 2>&1 | Out-String).Trim()
        Write-Log "state: $state"
        $logServer = Join-Path $root "debug\key_server.log"
        if (Test-Path $logServer) {
            # key_server.log 是 UTF-8，PowerShell 默认按 GBK 读会乱码，这里显式指定
            $tail = (Get-Content $logServer -Tail 3 -Encoding UTF8) -join " | "
            Write-Log "key_server.log 尾部: $tail"
            if ($tail -notmatch [regex]::Escape("服务启动")) {
                Write-Log "警告：日志里没看到「服务启动」，检查 debug/key_server_stdout.log"
            }
        }
    }
    Write-Log "SETUP_OK"
    "SETUP_OK"
} catch {
    Write-Log "SETUP_FAIL $_"
    "SETUP_FAIL $_"
    exit 1
}
