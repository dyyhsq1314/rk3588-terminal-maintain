$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

& (Join-Path $projectRoot "stop-edge-maintain-win.ps1")

$targets = @(
    (Join-Path $projectRoot "data\node_state.json"),
    (Join-Path $projectRoot "data\trace_records.json"),
    (Join-Path $projectRoot "data\upgrade_tasks.json"),
    (Join-Path $projectRoot "data\table_tasks.json"),
    (Join-Path $projectRoot "data\edge_app_profile.json"),
    (Join-Path $projectRoot "logs\edge-maintain-win.log"),
    (Join-Path $projectRoot "logs\edge-function-service.log"),
    (Join-Path $projectRoot "logs\uvicorn-console.log"),
    (Join-Path $projectRoot "logs\uvicorn-error.log"),
    (Join-Path $projectRoot "runtime\upgrade-smoke"),
    (Join-Path $projectRoot "runtime\tables")
)

foreach ($target in $targets) {
    Remove-Item $target -Recurse -Force -ErrorAction SilentlyContinue
}

foreach ($folder in @("uploads", "backups", "logs\bundles")) {
    Get-ChildItem (Join-Path $projectRoot $folder) -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}

& (Join-Path $projectRoot "start-edge-maintain-win.ps1") -NoBrowser
