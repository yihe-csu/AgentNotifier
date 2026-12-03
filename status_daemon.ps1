$RootDir = $PSScriptRoot
$LogFile = Join-Path $RootDir 'logs\notifier.log'

$procs = Get-CimInstance Win32_Process -Filter "Name like 'python%.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*AgentNotifier*notifier_daemon.py*' }

if ($procs) {
    foreach ($p in $procs) {
        Write-Output "状态: 运行中 (PID=$($p.ProcessId), Process=$($p.Name))"
    }
} else {
    Write-Output "状态: 未运行"
}

if (Test-Path -LiteralPath $LogFile) {
    Write-Output "`n--- 最近 10 行日志 ---"
    Get-Content -LiteralPath $LogFile -Encoding UTF8 -Tail 10
}
