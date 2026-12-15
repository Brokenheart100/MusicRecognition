#requires -Version 7.0
<#
.SYNOPSIS
  Verifies installed-layout startup failures and their error codes.
.DESCRIPTION
  Builds disposable installation shapes under output/validation and checks the
  shared Assert-LayoutInstallation rules plus the installed launcher. The
  launcher tests exercise the real entry point, not a copy of its logic.
#>
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
. (Join-Path $repositoryRoot 'scripts/lib/layout.ps1')
$launcher = Join-Path $repositoryRoot 'scripts/release/launcher.ps1'
$pwsh = Join-Path $PSHOME $(if ($IsWindows) { 'pwsh.exe' } else { 'pwsh' })
$fixtureRoot = Join-Path $repositoryRoot 'output/validation/layout-p5-errors'
if (Test-Path -LiteralPath $fixtureRoot) { Remove-Item -LiteralPath $fixtureRoot -Recurse -Force }
New-Item -ItemType Directory -Path $fixtureRoot -Force | Out-Null

$failures = [System.Collections.Generic.List[string]]::new()
$checks = 0

function New-InstallCase([string]$Name) {
    $dir = Join-Path $fixtureRoot $Name
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    return $dir
}

function New-State {
    param(
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [string]$Current = '1.0.0',
        [int]$SchemaVersion = 1,
        [string]$StateInstallRoot = ''
    )
    $appRoot = Join-Path $InstallRoot 'app'
    New-Item -ItemType Directory -Path $appRoot -Force | Out-Null
    $state = [ordered]@{
        schemaVersion = $SchemaVersion
        product = 'MusicRecognition'
        current = $Current
        previous = $null
        installedAt = '2026-01-01T00:00:00Z'
        installRoot = $(if ($StateInstallRoot) { $StateInstallRoot } else { $InstallRoot })
        signingStatus = 'unsigned'
    }
    $state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $appRoot 'state.json') -Encoding utf8
}

function New-Version {
    param(
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [string]$Version = '1.0.0',
        [string]$ManifestVersion = ''
    )
    if (!$ManifestVersion) { $ManifestVersion = $Version }
    $versionRoot = Join-Path (Join-Path $InstallRoot 'app') $Version
    New-Item -ItemType Directory -Path $versionRoot -Force | Out-Null
    $manifest = [ordered]@{
        schemaVersion = 1
        version = $ManifestVersion
        files = @()
        signing = @{ status = 'unsigned' }
        runtime = @{ included = $false }
    }
    $manifest | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $versionRoot 'bundle-manifest.json') -Encoding utf8
    $startScript = Join-Path $versionRoot 'scripts/local/start-local.ps1'
    New-Item -ItemType Directory -Path (Split-Path -Parent $startScript) -Force | Out-Null
    Set-Content -LiteralPath $startScript -Value 'exit 0' -Encoding utf8
}

function Assert-LayoutCode {
    param([string]$Name, [scriptblock]$Action, [string]$Expected)
    $script:checks++
    try {
        & $Action | Out-Null
        $script:failures.Add("$Name was accepted but should fail with $Expected")
    }
    catch {
        $actual = Get-LayoutErrorCode $_
        if ($actual -ne $Expected) {
            $script:failures.Add("$Name expected $Expected but got $($actual): $($_.Exception.Message)")
        }
    }
}

function Invoke-Launcher([string]$InstallRoot, [switch]$Status) {
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $launcher, '-InstallRoot', $InstallRoot, '-Quiet')
    if ($Status) { $arguments += '-Status' }
    $output = (& $pwsh @arguments 2>&1 | Out-String)
    return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = $output }
}

function Assert-LauncherCode {
    param([string]$Name, [string]$InstallRoot, [string]$Expected, [switch]$Status)
    $script:checks++
    $result = Invoke-Launcher -InstallRoot $InstallRoot -Status:$Status
    if ($result.ExitCode -ne 1 -or $result.Output -notmatch [regex]::Escape($Expected)) {
        $script:failures.Add("$Name expected exit 1 and $Expected; got exit $($result.ExitCode): $($result.Output.Trim())")
    }
}

function Assert-LauncherSuccess {
    param([string]$Name, [string]$InstallRoot)
    $script:checks++
    $result = Invoke-Launcher -InstallRoot $InstallRoot -Status
    if ($result.ExitCode -ne 0 -or $result.Output -notmatch '\"status\":\"ready\"') {
        $script:failures.Add("$Name expected exit 0 and ready; got exit $($result.ExitCode): $($result.Output.Trim())")
    }
}

try {
    $missingState = New-InstallCase 'missing-state'
    Assert-LayoutCode -Name 'missing state (library)' -Action { Assert-LayoutInstallation -InstallRoot $missingState } -Expected 'LAYOUT_STATE_MISSING'
    Assert-LauncherCode -Name 'missing state (launcher)' -InstallRoot $missingState -Expected 'LAYOUT_STATE_MISSING' -Status

    $schema = New-InstallCase 'schema-unsupported'
    New-State -InstallRoot $schema -Current '1.0.0' -SchemaVersion 2
    Assert-LayoutCode -Name 'unsupported schema' -Action { Assert-LayoutInstallation -InstallRoot $schema } -Expected 'LAYOUT_STATE_SCHEMA_UNSUPPORTED'

    $invalidVersion = New-InstallCase 'invalid-version'
    New-State -InstallRoot $invalidVersion -Current '1.0'
    Assert-LayoutCode -Name 'invalid current version' -Action { Assert-LayoutInstallation -InstallRoot $invalidVersion } -Expected 'LAYOUT_VERSION_INVALID'

    $missingVersion = New-InstallCase 'missing-version-directory'
    New-State -InstallRoot $missingVersion -Current '1.0.0'
    Assert-LayoutCode -Name 'missing version directory' -Action { Assert-LayoutInstallation -InstallRoot $missingVersion } -Expected 'LAYOUT_VERSION_MISSING'

    $expectedMismatch = New-InstallCase 'expected-version-mismatch'
    New-State -InstallRoot $expectedMismatch -Current '1.0.0'
    New-Version -InstallRoot $expectedMismatch -Version '1.0.0'
    Assert-LayoutCode -Name 'expected version mismatch' -Action { Assert-LayoutInstallation -InstallRoot $expectedMismatch -ExpectedVersion '2.0.0' } -Expected 'LAYOUT_VERSION_MISMATCH'

    $dataBlocked = New-InstallCase 'data-not-writable'
    New-State -InstallRoot $dataBlocked -Current '1.0.0'
    New-Version -InstallRoot $dataBlocked -Version '1.0.0'
    New-Item -ItemType File -Path (Join-Path $dataBlocked 'local') -Force | Out-Null
    Assert-LayoutCode -Name 'data not writable (library)' -Action { Assert-LayoutInstallation -InstallRoot $dataBlocked -CheckDataRoot } -Expected 'LAYOUT_DATA_NOT_WRITABLE'
    Assert-LauncherCode -Name 'data not writable (launcher)' -InstallRoot $dataBlocked -Expected 'LAYOUT_DATA_NOT_WRITABLE'

    $runtimeMissing = New-InstallCase 'runtime-missing'
    New-State -InstallRoot $runtimeMissing -Current '1.0.0'
    New-Version -InstallRoot $runtimeMissing -Version '1.0.0'
    Assert-LayoutCode -Name 'runtime manifest missing' -Action { Assert-LayoutInstallation -InstallRoot $runtimeMissing -CheckRuntime -RuntimeRoot (Join-Path $runtimeMissing 'runtime') } -Expected 'LAYOUT_RUNTIME_MISSING'

    $runtimeInvalid = New-InstallCase 'runtime-invalid'
    New-State -InstallRoot $runtimeInvalid -Current '1.0.0'
    New-Version -InstallRoot $runtimeInvalid -Version '1.0.0'
    $runtimeDir = Join-Path $runtimeInvalid 'runtime'
    New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $runtimeDir 'runtime.json') -Value '{not-json' -Encoding utf8
    Assert-LayoutCode -Name 'runtime manifest invalid' -Action { Assert-LayoutInstallation -InstallRoot $runtimeInvalid -CheckRuntime -RuntimeRoot $runtimeDir } -Expected 'LAYOUT_RUNTIME_INVALID'

    $manifestMismatch = New-InstallCase 'manifest-version-mismatch'
    New-State -InstallRoot $manifestMismatch -Current '1.0.0'
    New-Version -InstallRoot $manifestMismatch -Version '1.0.0' -ManifestVersion '2.0.0'
    Assert-LauncherCode -Name 'manifest version mismatch' -InstallRoot $manifestMismatch -Expected 'LAYOUT_VERSION_MISMATCH' -Status

    $staleStateRoot = New-InstallCase 'stale-state-install-root'
    New-State -InstallRoot $staleStateRoot -Current '1.0.0' -StateInstallRoot 'C:\stale\MusicRecognition'
    New-Version -InstallRoot $staleStateRoot -Version '1.0.0'
    Assert-LauncherSuccess -Name 'state.installRoot stays diagnostic' -InstallRoot $staleStateRoot
}
catch {
    $failures.Add("Unexpected error: $($_.Exception.Message)")
}

if ($failures.Count -gt 0) {
    foreach ($failure in $failures) { Write-Host "FAIL $failure" -ForegroundColor Red }
    Write-Host "$($failures.Count) failure(s) in $checks checks" -ForegroundColor Red
    exit 1
}

Remove-Item -LiteralPath $fixtureRoot -Recurse -Force
Write-Host "Launcher layout checks passed: $checks checks" -ForegroundColor Green
exit 0
