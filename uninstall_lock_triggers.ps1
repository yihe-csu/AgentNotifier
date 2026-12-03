$ErrorActionPreference = 'SilentlyContinue'

$svc = New-Object -ComObject 'Schedule.Service'
$svc.Connect()
$rootFolder = $svc.GetFolder('\')

foreach ($name in @('AgentNotifier-OnLock', 'AgentNotifier-OnUnlock')) {
    try {
        $rootFolder.DeleteTask($name, 0)
        Write-Output "已移除计划任务: $name"
    } catch {
        Write-Output "未找到计划任务: $name"
    }
}
