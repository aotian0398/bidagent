param(
    [switch]$OneFile,
    [string]$Python = ""
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

if (-not (Test-Path 'run_gui.py')) {
    throw '请在 bid-agent 目录下运行本脚本'
}
if (-not $Python) {
    if ($env:BID_AGENT_PYTHON) {
        $Python = $env:BID_AGENT_PYTHON
    } else {
        $cmd = Get-Command python -ErrorAction SilentlyContinue
        if (-not $cmd) {
            throw '未找到 python。请安装 Python 3.10+ 并加入 PATH，或使用 -Python 指定 python.exe 完整路径。'
        }
        $Python = $cmd.Source
    }
}
Write-Host "Using Python: $Python"

# 仓库不提交 xlsx；首次构建时用代码生成空白资产库模板。
if (-not (Test-Path 'assets\资产库模板.xlsx')) {
    Write-Host 'Generating blank asset template ...'
    & $Python -m bidagent.cli assets init --dir assets
    if ($LASTEXITCODE -ne 0) {
        throw "生成空白资产库模板失败（exit $LASTEXITCODE）"
    }
}

$pyArgs = @(
    '--noconfirm',
    '--clean',
    '--name', 'BidAgent',
    '--windowed',
    '--icon', 'assets\bidagent.ico',
    '--add-data', 'rules;rules',
    '--add-data', 'assets\资产库模板.xlsx;assets',
    '--collect-all', 'rapidocr_onnxruntime',
    '--collect-all', 'onnxruntime',
    '--paths', '.',
    '--exclude-module', 'tk_native_win',
    'run_gui.py'
)
if ($OneFile) {
    $pyArgs = @('--onefile') + $pyArgs
} else {
    $pyArgs = @('--onedir') + $pyArgs
}

Write-Host 'Building BidAgent ...'
& $Python -m PyInstaller @pyArgs
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Copy-Item 'assets\资产库模板.xlsx' 'dist\BidAgent\资产库模板.xlsx' -Force
Copy-Item 'docs\使用说明.txt' 'dist\BidAgent\使用说明.txt' -Force

Write-Host ''
Write-Host 'Build done:'
Write-Host '  dist\BidAgent\BidAgent.exe'

$ver = (& $Python -c "import bidagent; print(bidagent.__version__)").Trim()
$zip = "dist\BidAgent-v$ver-win64.zip"
$zipOk = $false
for ($i = 1; $i -le 5; $i++) {
    if (Test-Path $zip) { Remove-Item $zip -Force -ErrorAction SilentlyContinue }
    try {
        Compress-Archive -Path 'dist\BidAgent' -DestinationPath $zip -Force -ErrorAction Stop
        $zipOk = $true
        break
    } catch {
        Write-Host "  zip attempt $i failed: $($_.Exception.Message)"
        Start-Sleep -Seconds 3
    }
}
if (-not $zipOk) { throw 'Zip failed after 5 attempts' }
Write-Host "Zip: $zip"

Write-Host ''
Write-Host 'Smoke test:'
$ok = $false
for ($i = 1; $i -le 3; $i++) {
    $smoke = Start-Process -FilePath 'dist\BidAgent\BidAgent.exe' -ArgumentList '--smoke-test' -PassThru -Wait
    Write-Host "  attempt $i exit code: $($smoke.ExitCode)"
    if ($smoke.ExitCode -eq 0) { $ok = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ok) {
    throw 'Smoke test failed after 3 attempts'
}
