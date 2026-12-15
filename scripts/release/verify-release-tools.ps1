#requires -Version 7.0
<#
.SYNOPSIS
  End-to-end self-test for the per-user distribution tooling in scripts/release.
.DESCRIPTION
  Builds two synthetic bundles with -SkipBuild, then verifies hash validation before
  install, idempotent install, update from a local source with mirror fallback,
  rollback, and uninstall with data retention. All work happens under a temp root.
.NOTES
  Run from anywhere: pwsh -File scripts/release/verify-release-tools.ps1
  Use -KeepTemp to keep the work directory for inspection.
#>
[CmdletBinding()]
param(
    [string]$WorkRoot = '',
    [switch]$KeepTemp
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$releaseRoot = Join-Path $repositoryRoot 'scripts/release'
$script:results = New-Object System.Collections.Generic.List[object]
$created = $false
$registryRoot = 'HKCU:\Software\MusicRecognitionSelftest'
$workRoot = $WorkRoot
$startTime = Get-Date

function Write-TestHeading([string]$Name) {
    Write-Host ''
    Write-Host ('== ' + $Name) -ForegroundColor Cyan
}

function Add-TestResult([string]$Name, [bool]$Ok, [string]$Detail = '') {
    $script:results.Add([pscustomobject]@{ Name = $Name; Ok = $Ok; Detail = $Detail })
    if ($Ok) { Write-Host ('[PASS] ' + $Name) -ForegroundColor Green }
    else { Write-Host ('[FAIL] ' + $Name + ' :: ' + $Detail) -ForegroundColor Red }
}

function Assert-True([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw $Message }
}

function Invoke-ReleaseScript([string]$Path, [string[]]$Arguments) {
    $output = & pwsh -NoProfile -ExecutionPolicy Bypass -File $Path @Arguments 2>&1 | Out-String
    return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = $output }
}

function Get-ReleaseScriptResult($Run) {
    foreach ($line in ($Run.Output -split "\r?\n")) {
        $trimmed = $line.Trim()
        if ($trimmed.StartsWith('MUSICRECOGNITION_RESULT ')) {
            $json = $trimmed.Substring('MUSICRECOGNITION_RESULT '.Length)
            try { return ($json | ConvertFrom-Json) } catch { return $null }
        }
    }
    return $null
}

function Get-InstallState([string]$Root) {
    $path = Join-Path $Root 'app/state.json'
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
    return (Get-Content -LiteralPath $path -Raw | ConvertFrom-Json)
}

function Test-JunctionPointsTo([string]$Pointer, [string]$Expected) {
    if (!(Test-Path -LiteralPath $Pointer)) { return $false }
    $resolved = $null
    try { $resolved = [System.IO.Directory]::ResolveLinkTarget($Pointer, $false) } catch { }
    if ($resolved) {
        return ((Resolve-Path -LiteralPath $resolved.FullName).Path -eq (Resolve-Path -LiteralPath $Expected).Path)
    }
    $item = Get-Item -LiteralPath $Pointer -Force
    return ([bool]($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint))
}

function New-FakeModule([string]$Path, [string]$Marker) {
    $directory = Split-Path -Parent $Path
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
    [System.IO.File]::WriteAllText($Path, ('fake binary ' + $Marker + [Environment]::NewLine), [System.Text.UTF8Encoding]::new($false))
}

function New-FakeStaging([string]$StagingRoot, [string]$Marker) {
    $app = Join-Path $StagingRoot 'app'
    New-FakeModule (Join-Path $app 'api/MusicRecognition.Api.dll') $Marker
    New-FakeModule (Join-Path $app 'worker/MusicRecognition.Worker.dll') $Marker
    New-FakeModule (Join-Path $app 'agent/MusicRecognition.Agent.dll') $Marker
    New-FakeModule (Join-Path $app 'web/server/index.mjs') $Marker
    New-Item -ItemType Directory -Force -Path (Join-Path $app 'web/public') | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $app 'web/package.json'), ('{"name":"fake-web","marker":"' + $Marker + '"}' + [Environment]::NewLine))
}

try {
    Assert-True ($PSVersionTable.PSVersion.Major -ge 7) 'PowerShell 7 or newer is required.'
    Assert-True ($env:OS -eq 'Windows_NT') 'This harness runs on Windows only.'

    $required = @(
        'build-local-bundle.ps1', 'install-local.ps1', 'update-local.ps1', 'uninstall-local.ps1',
        'launcher.ps1', 'start-local.bundle.ps1', 'lib/release-common.ps1', 'local-release.example.json'
    )
    $missing = @()
    foreach ($name in $required) {
        if (!(Test-Path -LiteralPath (Join-Path $releaseRoot $name) -PathType Leaf)) { $missing += $name }
    }
    foreach ($relative in @('docs/local/local-distribution.md', 'THIRD-PARTY-NOTICES.md', 'LICENSES/Audiveris-AGPL-3.0.txt', 'scripts/local/stop-local.ps1')) {
        if (!(Test-Path -LiteralPath (Join-Path $repositoryRoot $relative) -PathType Leaf)) { $missing += $relative }
    }
    if ($missing.Count -gt 0) { throw ('Missing required inputs: ' + ($missing -join ', ')) }

    if (!$workRoot) {
        $tempBase = $env:TEMP
        if (!$tempBase) { $tempBase = [System.IO.Path]::GetTempPath() }
        if (!$tempBase -or !(Test-Path -LiteralPath $tempBase -PathType Container)) { throw 'No usable TEMP directory.' }
        $suffix = [Guid]::NewGuid().ToString('N').Substring(0, 8)
        $workRoot = Join-Path $tempBase ('MusicRecognition-release-selftest-' + $suffix)
    }
    if (Test-Path -LiteralPath $workRoot) { Remove-Item -LiteralPath $workRoot -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $workRoot | Out-Null
    $created = $true
    Write-Host ('Work root: ' + $workRoot) -ForegroundColor DarkGray

    $installRoot = Join-Path $workRoot 'install'
    $tamperInstallRoot = Join-Path $workRoot 'install-tampered'
    $menuRoot = Join-Path $workRoot 'menu'
    $out1 = Join-Path $workRoot 'out-0.1.0'
    $out2 = Join-Path $workRoot 'out-0.2.0'
    $staging1 = Join-Path $workRoot 'staging-0.1.0'
    $staging2 = Join-Path $workRoot 'staging-0.2.0'
    $registryRoot = 'HKCU:\Software\MusicRecognitionSelftest'
    $registryKey = Join-Path $registryRoot 'MusicRecognition'
    if (Test-Path -LiteralPath $registryRoot) { Remove-Item -LiteralPath $registryRoot -Recurse -Force }
    $shortcutPath = Join-Path $menuRoot 'Programs/MusicRecognition.lnk'
    $script:build1 = $null
    $script:build2 = $null

    Write-TestHeading '1. Build fails clearly when staging is missing'
    $failOut = Invoke-ReleaseScript (Join-Path $releaseRoot 'build-local-bundle.ps1') @('-Version', '9.9.9', '-SkipBuild', '-OutputRoot', (Join-Path $workRoot 'out-missing'), '-StagingRoot', (Join-Path $workRoot 'staging-missing'), '-Force', '-Quiet')
    $failResult = Get-ReleaseScriptResult $failOut
    $failCode = if ($failResult) { [string]$failResult.code } else { '' }
    Add-TestResult 'build fails on missing staging with a clear code' (($failOut.ExitCode -ne 0) -and ($failCode -in @('STAGING_MISSING', 'STAGING_OUTPUT_MISSING', 'PREREQUISITE_MISSING'))) ('exit=' + $failOut.ExitCode + ' code=' + $failCode)

    Write-TestHeading '2. Build synthetic bundles 0.1.0 and 0.2.0 with -SkipBuild'
    New-FakeStaging $staging1 'v1'
    $build1Run = Invoke-ReleaseScript (Join-Path $releaseRoot 'build-local-bundle.ps1') @('-Version', '0.1.0', '-SkipBuild', '-OutputRoot', $out1, '-StagingRoot', $staging1, '-Force', '-Zip', '-ReleaseUrl', (Join-Path $out1 'MusicRecognition-0.1.0-win-x64.zip'), '-Quiet')
    $script:build1 = Get-ReleaseScriptResult $build1Run
    $bundle1 = Join-Path $out1 'MusicRecognition-0.1.0-win-x64'
    Add-TestResult 'bundle 0.1.0 built and manifest written' (($build1Run.ExitCode -eq 0) -and (Test-Path -LiteralPath (Join-Path $bundle1 'bundle-manifest.json')) -and (Test-Path -LiteralPath (Join-Path $out1 'MusicRecognition-0.1.0-win-x64.zip'))) ('exit=' + $build1Run.ExitCode + ' output=' + (($build1Run.Output -split "\r?\n") | Select-Object -Last 3 | Out-String).Trim())

    New-FakeStaging $staging2 'v2'
    $build2Run = Invoke-ReleaseScript (Join-Path $releaseRoot 'build-local-bundle.ps1') @('-Version', '0.2.0', '-SkipBuild', '-OutputRoot', $out2, '-StagingRoot', $staging2, '-Force', '-Zip', '-ReleaseUrl', (Join-Path $out2 'MusicRecognition-0.2.0-win-x64.zip'), '-Quiet')
    $script:build2 = Get-ReleaseScriptResult $build2Run
    $bundle2 = Join-Path $out2 'MusicRecognition-0.2.0-win-x64'
    $releasePath = Join-Path $out2 'MusicRecognition-0.2.0-win-x64-release.json'
    Add-TestResult 'bundle 0.2.0 built with release manifest' (($build2Run.ExitCode -eq 0) -and (Test-Path -LiteralPath $releasePath)) ('exit=' + $build2Run.ExitCode)

    Write-TestHeading '2b. Build with -IncludeRuntime records runtime sizes and hashes'
    $runtimeSource = Join-Path $workRoot 'runtime-source'
    New-FakeModule (Join-Path $runtimeSource 'bin/tool.exe') 'runtime'
    [System.IO.File]::WriteAllText((Join-Path $runtimeSource 'runtime.json'), ('{"status":"ready","engine":{"version":"5.11.0"}}' + [Environment]::NewLine))
    $outRuntime = Join-Path $workRoot 'out-0.3.0'
    $runtimeBuildRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'build-local-bundle.ps1') @('-Version', '0.3.0', '-SkipBuild', '-OutputRoot', $outRuntime, '-StagingRoot', $staging1, '-RuntimeRoot', $runtimeSource, '-IncludeRuntime', '-Force', '-Quiet')
    $runtimeBundle = Join-Path $outRuntime 'MusicRecognition-0.3.0-win-x64'
    $runtimeManifestPath = Join-Path $runtimeBundle 'bundle-manifest.json'
    $runtimeOk = $false
    $runtimeDetail = 'exit=' + $runtimeBuildRun.ExitCode
    if (Test-Path -LiteralPath $runtimeManifestPath -PathType Leaf) {
        $runtimeManifest = Get-Content -LiteralPath $runtimeManifestPath -Raw | ConvertFrom-Json
        $runtimeInfo = $runtimeManifest.runtime
        $runtimeFile = Join-Path $runtimeBundle 'runtime/runtime.json'
        $runtimeActualHash = if (Test-Path -LiteralPath $runtimeFile -PathType Leaf) { (Get-FileHash -LiteralPath $runtimeFile -Algorithm SHA256).Hash.ToLowerInvariant() } else { '' }
        $runtimeOk = ($runtimeBuildRun.ExitCode -eq 0) -and ($runtimeBuildRun.ExitCode -eq 0) -and [bool]$runtimeInfo.included -and ([int]$runtimeInfo.fileCount -eq 2) -and ([long]$runtimeInfo.totalBytes -gt 0) -and ([string]$runtimeInfo.manifestSha256 -eq $runtimeActualHash) -and (Test-Path -LiteralPath (Join-Path $runtimeBundle 'runtime/bin/tool.exe') -PathType Leaf)
        $runtimeDetail = 'exit=' + $runtimeBuildRun.ExitCode + ' included=' + $runtimeInfo.included + ' fileCount=' + $runtimeInfo.fileCount + ' bytes=' + $runtimeInfo.totalBytes + ' hashOk=' + ([string]$runtimeInfo.manifestSha256 -eq $runtimeActualHash)
    }
    Add-TestResult 'runtime-inclusive bundle records runtime file count, bytes and manifest hash' $runtimeOk $runtimeDetail

    Write-TestHeading '3. Install 0.1.0 per user and verify state, launcher, shortcut and HKCU entry'
    $installRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'install-local.ps1') @('-BundlePath', $bundle1, '-InstallRoot', $installRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-Quiet')
    $installResult = Get-ReleaseScriptResult $installRun
    $state = Get-InstallState $installRoot
    $appVersionDir = Join-Path $installRoot 'app/0.1.0'
    $ok = ($installRun.ExitCode -eq 0) -and ($installResult -and [string]$installResult.status -eq 'installed') -and ($state -and [string]$state.current -eq '0.1.0') -and (Test-Path -LiteralPath (Join-Path $installRoot 'bin/launcher.ps1') -PathType Leaf) -and (Test-Path -LiteralPath $shortcutPath -PathType Leaf) -and (Test-Path -LiteralPath $registryKey) -and (Test-Path -LiteralPath $appVersionDir -PathType Container) -and (Test-JunctionPointsTo (Join-Path $installRoot 'app/current') $appVersionDir)
    Add-TestResult 'install validates hashes, writes state, junction, shortcut and HKCU entry' $ok ('exit=' + $installRun.ExitCode + ' status=' + $(if ($installResult) { [string]$installResult.status } else { 'no-result' }))

    Write-TestHeading '3b. Installed launcher reports status without starting services'
    $launcherRun = Invoke-ReleaseScript (Join-Path $installRoot 'bin/launcher.ps1') @('-InstallRoot', $installRoot, '-Status')
    $launcherResult = Get-ReleaseScriptResult $launcherRun
    $launcherOk = ($launcherRun.ExitCode -eq 0) -and ($launcherResult -and [string]$launcherResult.status -eq 'ready') -and ([string]$launcherResult.version -eq '0.1.0')
    Add-TestResult 'installed launcher reports ready status' $launcherOk ('exit=' + $launcherRun.ExitCode + ' status=' + $(if ($launcherResult) { [string]$launcherResult.status } else { 'no-result' }))

    Write-TestHeading '4. Reinstall is idempotent'
    $installAgain = Invoke-ReleaseScript (Join-Path $releaseRoot 'install-local.ps1') @('-BundlePath', $bundle1, '-InstallRoot', $installRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-Quiet')
    $againResult = Get-ReleaseScriptResult $installAgain
    $versionDirs = @(Get-ChildItem -LiteralPath (Join-Path $installRoot 'app') -Directory -Force | Where-Object { $_.Name -match '^\d+\.\d+\.\d+$' })
    Add-TestResult 'second install of the same bundle is idempotent' (($installAgain.ExitCode -eq 0) -and ($versionDirs.Count -eq 1) -and ((Get-InstallState $installRoot).current -eq '0.1.0')) ('exit=' + $installAgain.ExitCode + ' versionDirs=' + $versionDirs.Count + ' status=' + $(if ($againResult) { [string]$againResult.status } else { 'no-result' }))

    Write-TestHeading '4b. -RequireSignature refuses an unsigned bundle'
    $signedInstallRoot = Join-Path $workRoot 'install-signed'
    $signatureRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'install-local.ps1') @('-BundlePath', $bundle1, '-InstallRoot', $signedInstallRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-RequireSignature', '-Quiet')
    $signatureResult = Get-ReleaseScriptResult $signatureRun
    $signatureCode = if ($signatureResult) { [string]$signatureResult.code } else { '' }
    Add-TestResult 'unsigned bundle is refused when -RequireSignature is used' (($signatureRun.ExitCode -ne 0) -and ($signatureCode -eq 'SIGNATURE_REQUIRED') -and !(Test-Path -LiteralPath (Join-Path $signedInstallRoot 'app/0.1.0'))) ('exit=' + $signatureRun.ExitCode + ' code=' + $signatureCode)

    Write-TestHeading '5. Tampered bundle is rejected before install'
    $tampered = Join-Path $workRoot 'tampered-bundle'
    Copy-Item -LiteralPath $bundle1 -Destination $tampered -Recurse -Force
    $dll = Join-Path $tampered 'app/api/MusicRecognition.Api.dll'
    $original = Get-Item -LiteralPath $dll
    Add-Content -LiteralPath $dll -Value 'tampered' -NoNewline
    $tamperRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'install-local.ps1') @('-BundlePath', $tampered, '-InstallRoot', $tamperInstallRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-Quiet')
    $tamperResult = Get-ReleaseScriptResult $tamperRun
    $tamperCode = if ($tamperResult) { [string]$tamperResult.code } else { '' }
    $tamperRejected = ($tamperRun.ExitCode -ne 0) -and ($tamperCode -in @('BUNDLE_FILE_SIZE_MISMATCH', 'BUNDLE_FILE_HASH_MISMATCH', 'BUNDLE_MANIFEST_INVALID'))
    $nothingInstalled = !(Test-Path -LiteralPath (Join-Path $tamperInstallRoot 'app/0.1.0'))
    Add-TestResult 'tampered file is rejected and nothing is installed' ($tamperRejected -and $nothingInstalled) ('exit=' + $tamperRun.ExitCode + ' code=' + $tamperCode + ' installed=' + (!$nothingInstalled))

    Write-TestHeading '6. Update 0.1.0 to 0.2.0 with a dead primary source and a local mirror'
    $release = Get-Content -LiteralPath $releasePath -Raw | ConvertFrom-Json
    $realZip = Join-Path $out2 'MusicRecognition-0.2.0-win-x64.zip'
    $release.url = (Join-Path $out2 'missing-package.zip')
    $release.mirrors = @($realZip)
    $release | ConvertTo-Json -Depth 32 | Set-Content -LiteralPath $releasePath -Encoding utf8
    $updateRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'update-local.ps1') @('-ManifestPath', $releasePath, '-InstallRoot', $installRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-RetryCount', '1', '-Quiet')
    $updateResult = Get-ReleaseScriptResult $updateRun
    $updatedState = Get-InstallState $installRoot
    $newVersionDir = Join-Path $installRoot 'app/0.2.0'
    Add-TestResult 'update falls back to the mirror, verifies and keeps the previous version' (($updateRun.ExitCode -eq 0) -and ($updatedState.current -eq '0.2.0') -and ($updatedState.previous -eq '0.1.0') -and (Test-Path -LiteralPath $newVersionDir -PathType Container) -and (Test-Path -LiteralPath (Join-Path $installRoot 'app/0.1.0') -PathType Container) -and (Test-JunctionPointsTo (Join-Path $installRoot 'app/current') $newVersionDir)) ('exit=' + $updateRun.ExitCode + ' status=' + $(if ($updateResult) { [string]$updateResult.status } else { 'no-result' }) + ' current=' + $updatedState.current + ' previous=' + $updatedState.previous)

    Write-TestHeading '7. Roll back to 0.1.0'
    $rollbackRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'update-local.ps1') @('-Rollback', '-InstallRoot', $installRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-Quiet')
    $rollbackResult = Get-ReleaseScriptResult $rollbackRun
    $rollbackState = Get-InstallState $installRoot
    Add-TestResult 'rollback switches back and records the newer version as previous' (($rollbackRun.ExitCode -eq 0) -and ($rollbackState.current -eq '0.1.0') -and ($rollbackState.previous -eq '0.2.0') -and (Test-JunctionPointsTo (Join-Path $installRoot 'app/current') (Join-Path $installRoot 'app/0.1.0'))) ('exit=' + $rollbackRun.ExitCode + ' status=' + $(if ($rollbackResult) { [string]$rollbackResult.status } else { 'no-result' }) + ' current=' + $rollbackState.current)

    Write-TestHeading '7b. Offline update uses -OfflineBundle and ignores dead download URLs'
    $offlineRelease = Get-Content -LiteralPath $releasePath -Raw | ConvertFrom-Json
    $offlineRelease.url = (Join-Path $out2 'missing-offline.zip')
    $offlineRelease.mirrors = @((Join-Path $out2 'missing-mirror.zip'))
    $offlineRelease | ConvertTo-Json -Depth 32 | Set-Content -LiteralPath $releasePath -Encoding utf8
    $offlineRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'update-local.ps1') @('-ManifestPath', $releasePath, '-OfflineBundle', $realZip, '-InstallRoot', $installRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-Quiet')
    $offlineResult = Get-ReleaseScriptResult $offlineRun
    $offlineState = Get-InstallState $installRoot
    Add-TestResult 'offline update from a local zip succeeds with unreachable url and mirrors' (($offlineRun.ExitCode -eq 0) -and ($offlineState.current -eq '0.2.0') -and ($offlineState.previous -eq '0.1.0')) ('exit=' + $offlineRun.ExitCode + ' status=' + $(if ($offlineResult) { [string]$offlineResult.status } else { 'no-result' }) + ' current=' + $offlineState.current)

    Write-TestHeading '7c. Launcher auto-rolls back when the updated version fails to start'
    $failedStack = @'
param([string]$DataRoot)
Write-Error 'synthetic startup failure'
exit 2
'@
    $successStack = @'
param([string]$DataRoot)
New-Item -ItemType Directory -Force -Path $DataRoot | Out-Null
$run = [ordered]@{ status = 'running'; webUrl = 'http://127.0.0.1:1'; startedAt = (Get-Date).ToString('o') }
$run | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $DataRoot 'local-run.json') -Encoding utf8
exit 0
'@
    $failedStartScript = Join-Path $installRoot 'app/0.2.0/scripts/local/start-local.ps1'
    $successStartScript = Join-Path $installRoot 'app/0.1.0/scripts/local/start-local.ps1'
    [System.IO.File]::WriteAllText($failedStartScript, $failedStack)
    [System.IO.File]::WriteAllText($successStartScript, $successStack)
    $autoRun = Invoke-ReleaseScript (Join-Path $installRoot 'bin/launcher.ps1') @('-InstallRoot', $installRoot)
    $autoResult = Get-ReleaseScriptResult $autoRun
    $autoState = Get-InstallState $installRoot
    $autoOk = ($autoRun.ExitCode -eq 0) -and ($autoResult -and [string]$autoResult.status -eq 'rolled-back') -and ([string]$autoResult.version -eq '0.1.0') -and ([string]$autoResult.rolledBackFrom -eq '0.2.0') -and ($autoState.current -eq '0.1.0') -and ($autoState.previous -eq '0.2.0') -and (Test-JunctionPointsTo (Join-Path $installRoot 'app/current') (Join-Path $installRoot 'app/0.1.0'))
    Add-TestResult 'launcher auto-rolls back to the previous version when the updated start fails' $autoOk ('exit=' + $autoRun.ExitCode + ' status=' + $(if ($autoResult) { [string]$autoResult.status } else { 'no-result' }) + ' current=' + $autoState.current + ' previous=' + $autoState.previous)

    Write-TestHeading '8. Uninstall keeps data and runtime by default'
    $dataMarker = Join-Path $installRoot 'local/data/keep.txt'
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dataMarker) | Out-Null
    [System.IO.File]::WriteAllText($dataMarker, 'keep me')
    $runtimeMarker = Join-Path $installRoot 'runtime/runtime-marker.txt'
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $runtimeMarker) | Out-Null
    [System.IO.File]::WriteAllText($runtimeMarker, 'runtime')
    $uninstallRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'uninstall-local.ps1') @('-InstallRoot', $installRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-Quiet')
    $uninstallResult = Get-ReleaseScriptResult $uninstallRun
    $keptData = (Test-Path -LiteralPath $dataMarker) -and (Test-Path -LiteralPath $runtimeMarker)
    $appGone = !(Test-Path -LiteralPath (Join-Path $installRoot 'app')) -and !(Test-Path -LiteralPath (Join-Path $installRoot 'bin'))
    $shortcutGone = !(Test-Path -LiteralPath $shortcutPath)
    $registryGone = !(Test-Path -LiteralPath $registryKey)
    Add-TestResult 'uninstall removes app/bin/shortcut/HKCU entry and keeps data plus runtime' (($uninstallRun.ExitCode -eq 0) -and $keptData -and $appGone -and $shortcutGone -and $registryGone -and ($uninstallResult -and [string]$uninstallResult.status -eq 'uninstalled')) ('exit=' + $uninstallRun.ExitCode + ' dataKept=' + $keptData + ' appGone=' + $appGone + ' shortcutGone=' + $shortcutGone + ' registryGone=' + $registryGone)

    Write-TestHeading '9. Second uninstall removes kept data and runtime with -RemoveData -RemoveRuntime'
    $cleanupRun = Invoke-ReleaseScript (Join-Path $releaseRoot 'uninstall-local.ps1') @('-InstallRoot', $installRoot, '-StartMenuRoot', $menuRoot, '-UninstallRegistryRoot', $registryRoot, '-RemoveData', '-RemoveRuntime', '-Force', '-Quiet')
    Add-TestResult 'explicit cleanup removes kept data and runtime' (($cleanupRun.ExitCode -eq 0) -and !(Test-Path -LiteralPath $dataMarker) -and !(Test-Path -LiteralPath $runtimeMarker)) ('exit=' + $cleanupRun.ExitCode)
}
catch {
    Add-TestResult 'harness aborted' $false $_.Exception.Message
    Write-Host $_.ScriptStackTrace -ForegroundColor DarkGray
}
finally {
    if (Test-Path -LiteralPath $registryRoot) {
        try { Remove-Item -LiteralPath $registryRoot -Recurse -Force } catch { }
    }
    $failed = @($script:results | Where-Object { !$_.Ok })
    Write-Host ''
    Write-Host ('===== ' + ($script:results.Count - $failed.Count) + '/' + $script:results.Count + ' checks passed in ' + [int]((Get-Date) - $startTime).TotalSeconds + 's =====') -ForegroundColor $(if ($failed.Count -eq 0) { 'Green' } else { 'Red' })
    if ($created -and !$KeepTemp -and (Test-Path -LiteralPath $workRoot)) {
        Remove-Item -LiteralPath $workRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
    elseif ($KeepTemp) {
        Write-Host ('Temp work root kept: ' + $workRoot) -ForegroundColor Yellow
    }
    if ($failed.Count -gt 0) {
        $failed | ForEach-Object { Write-Host ('FAILED: ' + $_.Name + ' :: ' + $_.Detail) -ForegroundColor Red }
        exit 1
    }
    exit 0
}
