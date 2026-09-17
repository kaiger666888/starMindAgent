# starMindAgent 全栈保活任务注册脚本（登录触发 + 每 5 分钟周期触发，无需管理员）
# 幂等：-Force 覆盖同名任务。注册后可用 Get-ScheduledTask 验证。
# 入口用 wscript 跑 VBS 隐藏启动器：交互式任务直接跑 bash.exe 会弹黑窗（S4U 后台
# 模式可免窗但注册需管理员，非提升会话被拒），VBS 方案免管理员且全程无窗口。
$workdir = 'C:\Kais_Projects\Git_Projects\Github\starMindAgent'
$action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\wscript.exe" `
  -Argument "`"$workdir\start_all_hidden.vbs`"" -WorkingDirectory $workdir

# 触发器 1：用户登录（开机自启）
$logonTrigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
# 触发器 2：每 5 分钟兜底（进程挂掉后自动拉起；脚本幂等，存活服务直接跳过）
# Duration 上限不能用 [TimeSpan]::MaxValue（TaskScheduler 报 out of range），3650 天近似无限
$repeatTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date) `
  -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)

# IgnoreNew：上一轮未结束时跳过本轮，避免 Docker 等待期间的重叠启动
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName 'starMindAgent 全栈自启' -Action $action `
  -Trigger $logonTrigger, $repeatTrigger -Settings $settings -Force | Out-Null

$t = Get-ScheduledTask -TaskName 'starMindAgent 全栈自启'
Write-Host "State: $($t.State)"
Write-Host "Execute: $($t.Actions[0].Execute)"
Write-Host "Argument: $($t.Actions[0].Arguments)"
Write-Host "WorkDir: $($t.Actions[0].WorkingDirectory)"
$i = 0
foreach ($trig in $t.Triggers) {
  Write-Host "Trigger[$i]: $($trig.CimClass.CimClassName) Repetition=$($trig.Repetition.Interval)"
  $i++
}
