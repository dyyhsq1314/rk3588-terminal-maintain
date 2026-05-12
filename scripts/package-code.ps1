$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$stageRoot = Join-Path $projectRoot "runtime\code-package"
$zipPath = Join-Path (Split-Path -Parent $projectRoot) "edge_maintain_win_prj_code_package.zip"

Remove-Item $stageRoot -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $zipPath -Force -ErrorAction SilentlyContinue

New-Item -ItemType Directory -Path $stageRoot | Out-Null
$packageRoot = Join-Path $stageRoot "edge_maintain_win_prj"
New-Item -ItemType Directory -Path $packageRoot | Out-Null

$dirsToCopy = @(
    "app",
    "data",
    "scripts",
    "web"
)

foreach ($dir in $dirsToCopy) {
    Copy-Item -Path (Join-Path $projectRoot $dir) -Destination (Join-Path $packageRoot $dir) -Recurse -Force
}

Get-ChildItem -Path $packageRoot -Directory -Recurse -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $packageRoot -File -Recurse -Include "*.pyc","*.pyo" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

$playwrightSource = Join-Path $projectRoot "playwright-tests"
$playwrightTarget = Join-Path $packageRoot "playwright-tests"
New-Item -ItemType Directory -Path $playwrightTarget | Out-Null
Copy-Item -Path (Join-Path $playwrightSource "tests") -Destination (Join-Path $playwrightTarget "tests") -Recurse -Force
Copy-Item -Path (Join-Path $playwrightSource "package.json") -Destination $playwrightTarget -Force
Copy-Item -Path (Join-Path $playwrightSource "package-lock.json") -Destination $playwrightTarget -Force
Copy-Item -Path (Join-Path $playwrightSource "playwright.config.cjs") -Destination $playwrightTarget -Force

$filesToCopy = @(
    "README.md",
    "requirements.txt",
    "run-edge-maintain-win-server.ps1",
    "start-edge-maintain-win.cmd",
    "start-edge-maintain-win.ps1",
    "stop-edge-maintain-win.cmd",
    "stop-edge-maintain-win.ps1",
    "一键启动边缘计算管理模块运维系统.cmd",
    "一键停止边缘计算管理模块运维系统.cmd"
)

foreach ($file in $filesToCopy) {
    Copy-Item -Path (Join-Path $projectRoot $file) -Destination $packageRoot -Force
}

Compress-Archive -Path (Join-Path $stageRoot "*") -DestinationPath $zipPath -Force

Get-Item $zipPath | Select-Object FullName, Length, LastWriteTime | Format-List
