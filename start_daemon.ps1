$ErrorActionPreference = 'Stop'

$RootDir = $PSScriptRoot
$Daemon  = Join-Path $RootDir 'core\notifier_daemon.py'
$PidFile = Join-Path $RootDir 'data\notifier.pid'
$LogFile = Join-Path $RootDir 'logs\notifier.log'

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

if (Test-Path -LiteralPath $PidFile) {
    $existingPid = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
    if ($existingPid -match '^\d+$') {
        $proc = Get-Process -Id ([int]$existingPid) -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -like 'python*') {
            Write-Output "AgentNotifier 已在后台运行 (PID=$existingPid)，无需重复启动。"
            exit 0
        }
    }
}

$res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine      = "`"$PythonW`" `"$Daemon`""
    CurrentDirectory = $RootDir
}
if ($res.ReturnValue -ne 0) {
    throw "启动失败，Win32_Process.Create ReturnValue=$($res.ReturnValue)"
}

Start-Sleep -Milliseconds 800
if (Get-Process -Id $res.ProcessId -ErrorAction SilentlyContinue) {
    Write-Output "AgentNotifier 已无黑窗独立启动 (PID=$($res.ProcessId))。"
    Write-Output "日志文件: $LogFile"
} else {
    Write-Error "AgentNotifier 启动后立即退出，请检查 $LogFile"
}
