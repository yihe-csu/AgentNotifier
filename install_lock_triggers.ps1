$ErrorActionPreference = 'Stop'

$RootDir  = $PSScriptRoot
$DaemonPy = Join-Path $RootDir 'core\notifier_daemon.py'
$StopPy   = Join-Path $RootDir 'core\stop_helper.py'
$UserId   = "$env:USERDOMAIN\$env:USERNAME"

$pyCmd = Get-Command pythonw -ErrorAction SilentlyContinue
if ($pyCmd) {
    $PythonW = $pyCmd.Source
} else {
    $py = (Get-Command python -ErrorAction Stop).Source
    $PythonW = Join-Path (Split-Path $py -Parent) 'pythonw.exe'
}
if (-not (Test-Path -LiteralPath $PythonW)) {
    throw "未找到 pythonw.exe，请确保 Python 已加入 PATH。"
}

$svc = New-Object -ComObject 'Schedule.Service'
$svc.Connect()
$rootFolder = $svc.GetFolder('\')

function Register-SessionTask {
    param(
        [string]$TaskName,
        [int]$StateChange,
        [string]$ScriptPath,
        [string]$Description
    )
    $td = $svc.NewTask(0)
    $td.RegistrationInfo.Description = $Description
    $td.RegistrationInfo.Author = $UserId

    $td.Principal.UserId = $UserId
    $td.Principal.LogonType = 3
    $td.Principal.RunLevel = 0

    $td.Settings.Enabled = $true
    $td.Settings.Hidden = $true
    $td.Settings.DisallowStartIfOnBatteries = $false
    $td.Settings.StopIfGoingOnBatteries = $false
    $td.Settings.ExecutionTimeLimit = 'PT0S'
    $td.Settings.MultipleInstances = 2

    $trigger = $td.Triggers.Create(11)
    $trigger.StateChange = $StateChange
    $trigger.UserId = $UserId
    $trigger.Enabled = $true

    $action = $td.Actions.Create(0)
    $action.Path = $PythonW
    $action.Arguments = "`"$ScriptPath`""
    $action.WorkingDirectory = $RootDir

    $null = $rootFolder.RegisterTaskDefinition($TaskName, $td, 6, $null, $null, 3)
    Write-Output "已注册计划任务: $TaskName (StateChange=$StateChange)"
}

Register-SessionTask -TaskName 'AgentNotifier-OnLock' `
    -StateChange 7 `
    -ScriptPath $DaemonPy `
    -Description '工作站锁屏 (Win+L) 时自动无黑窗启动 AgentNotifier 手机推送服务'

Register-SessionTask -TaskName 'AgentNotifier-OnUnlock' `
    -StateChange 8 `
    -ScriptPath $StopPy `
    -Description '工作站解锁时自动停止 AgentNotifier，保持办公期间 0 进程 0 占用'
