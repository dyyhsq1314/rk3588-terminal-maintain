$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$apiBase = "http://127.0.0.1:8081/action"
$profileFile = Join-Path $projectRoot "data\lung_app_profile.json"
$backupProfile = Get-Content -Path $profileFile -Raw -ErrorAction SilentlyContinue

function Invoke-EdgeMaintainJson([string]$Uri, [string]$Method = "Get", $Form = $null) {
    if ($Form) {
        $fileItem = $Form["file"]
        if ($null -ne $fileItem) {
            $responseText = & curl.exe -s -X $Method -F ("file=@" + $fileItem.FullName) $Uri
            return $responseText | ConvertFrom-Json
        }
        if ((Get-Command Invoke-RestMethod).Parameters.ContainsKey("Form")) {
            return Invoke-RestMethod -Method $Method -Uri $Uri -Form $Form -TimeoutSec 60
        }
    }
    return Invoke-RestMethod -Method $Method -Uri $Uri -TimeoutSec 60
}

try {
    $testRoot = Join-Path $projectRoot "runtime\upgrade-smoke"
    $installDir = Join-Path $testRoot "install-app"
    $packageV2 = Join-Path $testRoot "package-v2"
    $packageV3 = Join-Path $testRoot "package-v3"
    $zipV2 = Join-Path $testRoot "lung-upgrade-v2.zip"
    $zipV3 = Join-Path $testRoot "lung-upgrade-v3.zip"
    $versionFile = Join-Path $installDir "version.txt"
    $runtimeLog = Join-Path $installDir "runtime.log"
    $restartMarker = Join-Path $installDir "restart-marker.txt"

    Remove-Item $testRoot -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $installDir, $packageV2, $packageV3 | Out-Null

    Set-Content -Path $versionFile -Value "1.0.0" -Encoding utf8
    Set-Content -Path $runtimeLog -Value "[INFO] old runtime" -Encoding utf8

    Set-Content -Path (Join-Path $packageV2 "version.txt") -Value "2.0.0" -Encoding utf8
    Set-Content -Path (Join-Path $packageV2 "runtime.log") -Value "[INFO] upgraded runtime v2" -Encoding utf8
    Set-Content -Path (Join-Path $packageV3 "version.txt") -Value "3.0.0" -Encoding utf8
    Set-Content -Path (Join-Path $packageV3 "runtime.log") -Value "[INFO] upgraded runtime v3" -Encoding utf8

    Compress-Archive -Path (Join-Path $packageV2 "*") -DestinationPath $zipV2 -Force
    Compress-Archive -Path (Join-Path $packageV3 "*") -DestinationPath $zipV3 -Force

    $startupCommand = ('cmd /c echo restarted>"{0}"' -f $restartMarker)
    $inferenceCommand = ('cmd /c type "{0}"' -f $versionFile)
    $params = [ordered]@{}
    $params["appName"] = "LungFunctionApp"
    $params["processPattern"] = "lung|pulmonary|spiro|respir"
    $params["executablePath"] = ""
    $params["installDir"] = $installDir
    $params["versionFile"] = $versionFile
    $params["startupCommand"] = $startupCommand
    $params["inferenceCommand"] = $inferenceCommand
    $params["inferenceWorkDir"] = $installDir
    $params["inferenceExpectPattern"] = "2.0.0"
    $params["inferenceTimeoutSec"] = "30"
    $params["autoInferenceAfterUpgrade"] = "true"
    $params["notes"] = "smoke upgrade test"
    $params["logPaths"] = $runtimeLog
    $query = ($params.GetEnumerator() | ForEach-Object {
        "{0}={1}" -f [uri]::EscapeDataString([string]$_.Key), [uri]::EscapeDataString([string]$_.Value)
    }) -join "&"
    Invoke-EdgeMaintainJson -Uri "$apiBase/lungAppProfile?$query" | Out-Null

    Invoke-EdgeMaintainJson -Method "Post" -Uri "$apiBase/upgradePackage" -Form @{ file = Get-Item $zipV2 } | Out-Null
    $successResult = Invoke-EdgeMaintainJson -Uri "$apiBase/maintenanceAction?action=local-upgrade"

    $afterSuccess = [ordered]@{
        status = $successResult.datas.status
        version = (Get-Content -Path $versionFile -Raw).Trim()
        restartMarker = Test-Path $restartMarker
        runtimeLog = (Get-Content -Path $runtimeLog -Raw).Trim()
        inferenceStatus = $successResult.datas.output -match "2.0.0"
        inferenceSummary = $successResult.datas.summary
    }

    $queryFail = ($params.GetEnumerator() | ForEach-Object {
        if ($_.Key -eq "startupCommand") {
            "{0}={1}" -f [uri]::EscapeDataString([string]$_.Key), ""
        } else {
            "{0}={1}" -f [uri]::EscapeDataString([string]$_.Key), [uri]::EscapeDataString([string]$_.Value)
        }
    }) -join "&"
    Invoke-EdgeMaintainJson -Uri "$apiBase/lungAppProfile?$queryFail" | Out-Null

    Invoke-EdgeMaintainJson -Method "Post" -Uri "$apiBase/upgradePackage" -Form @{ file = Get-Item $zipV3 } | Out-Null
    $failedMessage = ""
    try {
        Invoke-EdgeMaintainJson -Uri "$apiBase/maintenanceAction?action=local-upgrade" | Out-Null
        $failedMessage = "unexpected-success"
    } catch {
        $failedMessage = $_.Exception.Message
    }

    [ordered]@{
        success = $afterSuccess
        rollback = [ordered]@{
            versionAfterFailure = (Get-Content -Path $versionFile -Raw).Trim()
            runtimeLogAfterFailure = (Get-Content -Path $runtimeLog -Raw).Trim()
            response = $failedMessage
        }
    } | ConvertTo-Json -Compress -Depth 5
} finally {
    if ($backupProfile) {
        Set-Content -Path $profileFile -Value $backupProfile -Encoding utf8
    }
}
