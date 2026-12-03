$StartupDir   = [Environment]::GetFolderPath('Startup')
$ShortcutPath = Join-Path $StartupDir 'AgentNotifier.lnk'

if (Test-Path -LiteralPath $ShortcutPath) {
    Remove-Item -LiteralPath $ShortcutPath -Force
    Write-Output "已移除开机自启快捷方式: $ShortcutPath"
} else {
    Write-Output "未发现开机自启快捷方式。"
}
