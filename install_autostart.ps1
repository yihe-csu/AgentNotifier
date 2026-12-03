$ErrorActionPreference = 'Stop'

$RootDir      = $PSScriptRoot
$Daemon       = Join-Path $RootDir 'core\notifier_daemon.py'
$StartupDir   = [Environment]::GetFolderPath('Startup')
$ShortcutPath = Join-Path $StartupDir 'AgentNotifier.lnk'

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

$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($ShortcutPath)
$sc.TargetPath = $PythonW
$sc.Arguments = "`"$Daemon`""
$sc.WorkingDirectory = $RootDir
$sc.WindowStyle = 7
$sc.Description = 'AgentNotifier (Codex & Antigravity ServerChan3 background daemon)'
$sc.Save()

Write-Output "已安装开机自启快捷方式: $ShortcutPath"
