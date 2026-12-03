$RootDir = $PSScriptRoot
$PidFile = Join-Path $RootDir 'data\notifier.pid'
$stopped = $false

if (Test-Path -LiteralPath $PidFile) {
    $pidText = (Get-Content -LiteralPath $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
    if ($pidText -match '^\d+$') {
        $proc = Get-Process -Id ([int]$pidText) -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -like 'python*') {
            Stop-Process -Id ([int]$pidText) -Force
            Write-Output "已停止 AgentNotifier (PID=$pidText)。"
            $stopped = $true
        }
    }
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
}

$extra = Get-CimInstance Win32_Process -Filter "Name like 'python%.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*AgentNotifier*notifier_daemon.py*' }
foreach ($e in $extra) {
    Stop-Process -Id $e.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Output "已清理残留 AgentNotifier 进程 (PID=$($e.ProcessId))。"
    $stopped = $true
}

if (-not $stopped) {
    Write-Output "AgentNotifier 当前未在运行。"
}
