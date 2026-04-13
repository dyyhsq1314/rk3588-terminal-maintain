$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
$stdoutLog = Join-Path $projectRoot "logs\uvicorn-console.log"
$stderrLog = Join-Path $projectRoot "logs\uvicorn-error.log"

if (-not (Test-Path $venvPython)) {
    throw "Virtual environment is missing: $venvPython"
}

New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot "logs") | Out-Null
Set-Location $projectRoot

$commandLine = "`"$venvPython`" -m uvicorn app.main:app --host 127.0.0.1 --port 8081 1>> `"$stdoutLog`" 2>> `"$stderrLog`""
& cmd.exe /d /c $commandLine
