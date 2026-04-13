$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $projectRoot "runtime\\server.pid"

if (Test-Path $pidFile) {
    try {
        $pid = Get-Content $pidFile | Select-Object -First 1
        if ($pid) {
            taskkill /PID ([int]$pid) /T /F 2>$null | Out-Null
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

Write-Host "edge_maintain_win_prj stopped"
