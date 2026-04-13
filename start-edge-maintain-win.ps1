param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $projectRoot ".venv\\Scripts\\python.exe"
$pidFile = Join-Path $projectRoot "runtime\\server.pid"
$runnerScript = Join-Path $projectRoot "run-edge-maintain-win-server.ps1"
$hostPowerShell = Join-Path $env:SystemRoot "System32\\WindowsPowerShell\\v1.0\\powershell.exe"

function Stop-ExistingEdgeMaintainWin {
    if (Test-Path $pidFile) {
        try {
            $oldPid = Get-Content $pidFile | Select-Object -First 1
            if ($oldPid) {
                taskkill /PID ([int]$oldPid) /T /F 2>$null | Out-Null
            }
        } catch {
        }
        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    }

    $processIds = @(Get-CimInstance Win32_Process |
        Where-Object {
            ($_.Name -eq "python.exe" -and $_.CommandLine -like "*edge_maintain_win_prj*" -and $_.CommandLine -like "*uvicorn*") -or
            ($_.Name -in @("pwsh.exe", "powershell.exe") -and $_.CommandLine -like "*run-edge-maintain-win-server.ps1*")
        } |
        Select-Object -ExpandProperty ProcessId |
        Sort-Object -Descending -Unique)

    foreach ($processId in $processIds) {
        try {
            taskkill /PID ([int]$processId) /T /F 2>$null | Out-Null
        } catch {
        }
    }
}

if (-not (Test-Path $venvPython)) {
    python -m venv (Join-Path $projectRoot ".venv")
}

& $venvPython -m pip install --upgrade pip | Out-Null
& $venvPython -m pip install -r (Join-Path $projectRoot "requirements.txt") | Out-Null

New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot "runtime") | Out-Null

Stop-ExistingEdgeMaintainWin

$argumentLine = "-NoProfile -ExecutionPolicy Bypass -File `"$runnerScript`""
$process = Start-Process -FilePath $hostPowerShell -ArgumentList $argumentLine -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru
$process.Id | Set-Content -Path $pidFile -Encoding ascii

$url = "http://127.0.0.1:8081/index.html"
$deadline = (Get-Date).AddSeconds(60)
$ready = $false

while ((Get-Date) -lt $deadline) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8081/health" -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
    }
    Start-Sleep -Milliseconds 500
}

if (-not $ready) {
    Write-Error "Service did not become ready: $url"
    exit 1
}

Write-Host "Service ready: $url"
if (-not $NoBrowser) {
    Start-Process $url
}
