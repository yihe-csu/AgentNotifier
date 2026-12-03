$ErrorActionPreference = 'Stop'

$RootDir   = $PSScriptRoot
$HookPy    = Join-Path $RootDir 'adapters\agy_hook.py'
$PythonExe = (Get-Command python -ErrorAction Stop).Source
$HooksPath = Join-Path $env:USERPROFILE '.gemini\config\hooks.json'

$parentDir = Split-Path -Parent $HooksPath
if (-not (Test-Path -LiteralPath $parentDir)) {
    New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
}

$data = @{}
if (Test-Path -LiteralPath $HooksPath) {
    $existing = Get-Content -LiteralPath $HooksPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($existing) {
        foreach ($prop in $existing.PSObject.Properties) {
            $data[$prop.Name] = $prop.Value
        }
    }
}

$data['agent-notifier-stop'] = @{
    enabled = $true
    Stop    = @(
        @{
            type    = 'command'
            command = "`"$PythonExe`" `"$HookPy`""
            timeout = 5
        }
    )
}

$json = $data | ConvertTo-Json -Depth 10
[System.IO.File]::WriteAllText($HooksPath, $json + "`n", (New-Object System.Text.UTF8Encoding($false)))
Write-Output "已写入 Antigravity Stop Hook: $HooksPath"
