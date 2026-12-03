$ErrorActionPreference = 'Stop'

$RootDir     = $PSScriptRoot
$SecretsPath = Join-Path $RootDir 'config\secrets.json'

Write-Host '================================================' -ForegroundColor Cyan
Write-Host '        AgentNotifier v1.1 一键安装向导         ' -ForegroundColor Cyan
Write-Host '================================================' -ForegroundColor Cyan

# 1. Check Python & pythonw
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) {
    Write-Error '未检测到 python，请先安装 Python 3.10+ 并加入系统 PATH。'
}
$pyVer = & $pyCmd.Source --version 2>&1
Write-Host "[OK] 检测到 Python: $pyVer ($($pyCmd.Source))" -ForegroundColor Green

$pywCmd = Get-Command pythonw -ErrorAction SilentlyContinue
if (-not $pywCmd) {
    $cand = Join-Path (Split-Path $pyCmd.Source -Parent) 'pythonw.exe'
    if (-not (Test-Path -LiteralPath $cand)) {
        Write-Warning '未找到 pythonw.exe，无黑窗后台模式可能受限。'
    }
}

# 2. Configure ServerChan3 SendKey
$needKey = $true
if (Test-Path -LiteralPath $SecretsPath) {
    $ans = Read-Host '检测到已存在 config/secrets.json，是否保留现有 SendKey？(Y/n)'
    if ([string]::IsNullOrWhiteSpace($ans) -or $ans -match '^[Yy]') {
        $needKey = $false
    }
}

if ($needKey) {
    Write-Host "`n请在手机安装 Server酱³ App 并获取 SendKey（格式：sctp<数字>t...）" -ForegroundColor Yellow
    $sendKey = (Read-Host '请输入你的 Server酱³ SendKey').Trim()
    if ($sendKey -notmatch '^sctp\d+t') {
        Write-Error 'SendKey 格式不正确，应以 sctp<数字>t 开头。'
    }
    $cfgObj = @{ serverchan3_sendkey = $sendKey } | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText($SecretsPath, $cfgObj + "`n", (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "[OK] 已保存密钥至 $SecretsPath（已被 .gitignore 忽略）" -ForegroundColor Green
}

# 3. Connectivity Test
$testAns = Read-Host "`n是否立即发送一条测试消息到手机？(Y/n)"
if ([string]::IsNullOrWhiteSpace($testAns) -or $testAns -match '^[Yy]') {
    Write-Host '正在发送测试推送...' -ForegroundColor Cyan
    & $pyCmd.Source (Join-Path $RootDir 'channels\serverchan.py')
}

# 4. Choose Run Mode
Write-Host "`n请选择运行模式：" -ForegroundColor Cyan
Write-Host '  [1] 锁屏自动启动 / 解锁自动停止（强烈推荐：在电脑前 0 进程、0% CPU）'
Write-Host '  [2] 立即无黑窗后台常驻启动（并可选开机自启）'
Write-Host '  [3] 暂不启动，仅完成配置'
$modeAns = (Read-Host '请输入选项 [1/2/3]，默认 1').Trim()
if ([string]::IsNullOrWhiteSpace($modeAns)) { $modeAns = '1' }

switch ($modeAns) {
    '1' {
        & powershell -ExecutionPolicy Bypass -File (Join-Path $RootDir 'install_lock_triggers.ps1')
        Write-Host '[OK] 已启用锁屏触发模式：按 Win+L 离开电脑时自动启动，回来解锁自动停止。' -ForegroundColor Green
    }
    '2' {
        & powershell -ExecutionPolicy Bypass -File (Join-Path $RootDir 'start_daemon.ps1')
        $autoAns = Read-Host '是否同时添加 Windows 登录开机自启？(y/N)'
        if ($autoAns -match '^[Yy]') {
            & powershell -ExecutionPolicy Bypass -File (Join-Path $RootDir 'install_autostart.ps1')
        }
    }
    default {
        Write-Host '已跳过启动。后续可随时运行 start_daemon.ps1 或 install_lock_triggers.ps1。' -ForegroundColor Yellow
    }
}

# 5. Optional Antigravity Stop Hook
$hookAns = Read-Host "`n是否一键安装 Antigravity Stop Hook（获取 fullyIdle 与异常状态）？(Y/n)"
if ([string]::IsNullOrWhiteSpace($hookAns) -or $hookAns -match '^[Yy]') {
    & powershell -ExecutionPolicy Bypass -File (Join-Path $RootDir 'install_agy_hook.ps1')
}

Write-Host "`n================================================" -ForegroundColor Green
Write-Host '            AgentNotifier 安装完成！            ' -ForegroundColor Green
Write-Host '================================================' -ForegroundColor Green
