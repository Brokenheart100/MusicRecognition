#requires -Version 7.0
<#
.SYNOPSIS
  Start or inspect the per-user MusicRecognition installation.
.DESCRIPTION
  Resolves the installed version from app/state.json, repairs the app/current
  junction, then delegates to the bundle start script. Status mode only reads
  local files and never starts services.
#>
[CmdletBinding()]
param(
    [string]$InstallRoot = '',
    [string]$Version = '',
    [switch]$Status,
    [switch]$Open,
    [switch]$NoStart,
    [switch]$Quiet,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$StartArguments = @()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$layoutCandidates = @(
    (Join-Path $PSScriptRoot 'lib/layout.ps1'),
    (Join-Path $PSScriptRoot '../lib/layout.ps1'),
    (Join-Path $PSScriptRoot '../../scripts/lib/layout.ps1')
)
$layoutPath = $null
foreach ($candidate in $layoutCandidates) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $layoutPath = $candidate; break }
}
if (!$layoutPath) {
    Write-Host 'ERROR [LAYOUT_LIBRARY_MISSING]: scripts/lib/layout.ps1 was not found next to the launcher.' -ForegroundColor Red
    exit 1
}
. $layoutPath

function Resolve-LauncherRoot([string]$Candidate) {
    $root = if ($Candidate) { $Candidate } else { Split-Path -Parent $PSScriptRoot }
    return (Get-LayoutInstallation -InstallRoot $root).InstallRoot
}

function Get-LauncherPwsh {
    if ($PSVersionTable.PSEdition -eq 'Core' -and $PSHOME) {
        $candidate = Join-Path $PSHOME 'pwsh.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    $command = Get-Command pwsh.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    throw 'pwsh.exe was not found.'
}

function Read-LauncherJson([string]$Path) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    return (Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json)
}

function Write-LauncherState([string]$Path, $State) {
    $temp = $Path + '.tmp-' + [Guid]::NewGuid().ToString('N')
    $State | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $temp -Encoding utf8
    Move-Item -LiteralPath $temp -Destination $Path -Force
}

function Set-LauncherPointer([string]$Root, [string]$TargetRoot) {
    $pointer = Join-Path $Root 'app/current'
    if (Test-Path -LiteralPath $pointer) {
        $item = Get-Item -LiteralPath $pointer -Force
        if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) {
            throw "Existing current pointer is a real directory, not a junction: $pointer"
        }
        [System.IO.Directory]::Delete($pointer)
    }
    New-Item -ItemType Junction -Path $pointer -Target $TargetRoot | Out-Null
}

function Invoke-LauncherStart([string]$PowerShell, [string]$StartScript, [string]$InstallRoot, [string]$DataRoot, [string[]]$ExtraArguments) {
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $StartScript)
    if (!($ExtraArguments -contains '-DataRoot')) {
        $arguments += @('-DataRoot', $DataRoot)
    }
    $runtimeRoot = Join-Path $InstallRoot 'runtime'
    if ((Test-Path -LiteralPath (Join-Path $runtimeRoot 'runtime.json') -PathType Leaf) -and !($ExtraArguments -contains '-RuntimeRoot')) {
        $arguments += @('-RuntimeRoot', $runtimeRoot)
    }
    if ($ExtraArguments.Count -gt 0) { $arguments += $ExtraArguments }
    & $PowerShell @arguments
    $script:launcherExitCode = $LASTEXITCODE
}

try {
    $root = Resolve-LauncherRoot $InstallRoot
    $validated = Assert-LayoutInstallation -InstallRoot $root
    $state = $validated.State
    $statePath = $validated.Layout.StatePath
    $current = [string]$state.current
    if ($Version) { $current = $Version }
    $versionLayout = Get-LayoutInstallation -InstallRoot $root -Version $current
    $appRoot = $versionLayout.VersionRoot
    $manifestPath = Join-Path $appRoot 'bundle-manifest.json'
    if (!(Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        throw "The installed version '$current' is incomplete: missing $manifestPath."
    }
    $manifest = Read-LauncherJson $manifestPath
    $manifestVersion = [string](Get-LayoutJsonProperty -Object $manifest -Name 'version' -Default '')
    if ([string]::IsNullOrWhiteSpace($manifestVersion)) {
        throw (New-LayoutException 'LAYOUT_VERSION_INVALID' "The installed version '$current' has no version in $manifestPath.")
    }
    if (![string]::Equals($manifestVersion, $current, (Get-LayoutPathComparison))) {
        throw (New-LayoutException 'LAYOUT_VERSION_MISMATCH' "Install state current version '$current' does not match bundle manifest version '$manifestVersion' at $manifestPath.")
    }
    $startScript = Join-Path $appRoot 'scripts/local/start-local.ps1'
    if (!(Test-Path -LiteralPath $startScript -PathType Leaf)) {
        throw "The installed version '$current' is incomplete: missing $startScript."
    }
    $pointer = $versionLayout.CurrentPointer
    try {
        $pointerOk = $false
        if (Test-Path -LiteralPath $pointer) {
            $item = Get-Item -LiteralPath $pointer -Force
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                $target = [string]$item.Target
                if ($target -and ([System.IO.Path]::GetFullPath($target) -ieq [System.IO.Path]::GetFullPath($appRoot))) { $pointerOk = $true }
                if (!$pointerOk) { [System.IO.Directory]::Delete($pointer) }
            }
            else {
                throw "Existing current pointer is a real directory, not a junction: $pointer"
            }
        }
        if (!$pointerOk) {
            New-Item -ItemType Junction -Path $pointer -Target $appRoot | Out-Null
        }
    }
    catch {
        Write-Warning "Could not repair the current pointer '$pointer': $($_.Exception.Message)"
    }

    $dataRoot = $versionLayout.DataRoot
    $runState = Read-LauncherJson (Join-Path $dataRoot 'local-run.json')
    $signing = $manifest.signing
    $signingStatus = if ($null -ne $signing -and $signing.PSObject.Properties['status']) { [string]$signing.status } else { 'unknown' }
    $runtime = $manifest.runtime
    $runtimeIncluded = if ($null -ne $runtime -and $runtime.PSObject.Properties['included']) { [bool]$runtime.included } else { $false }

    if ($Status -or $NoStart) {
        $runStatus = 'ready'
        $webUrl = $null
        if ($null -ne $runState) {
            $runStatus = [string]$runState.status
            if ($runState.PSObject.Properties['webUrl']) { $webUrl = [string]$runState.webUrl }
        }
        if (!$Quiet) {
            Write-Host 'MusicRecognition local installation'
            Write-Host "  Install root: $root"
            Write-Host "  Current:      $current"
            $previousText = if ($state.PSObject.Properties['previous'] -and $state.previous) { [string]$state.previous } else { '(none)' }
            Write-Host "  Previous:     $previousText"
            Write-Host "  Run status:   $runStatus"
            if ($webUrl) { Write-Host "  Web:          $webUrl" }
            Write-Host "  Signing:      $signingStatus"
            Write-Host "  Runtime:      $(if ($runtimeIncluded) { 'bundled' } else { 'per-user staged runtime' })"
        }
        $result = [ordered]@{ status = 'ready'; version = $current; installRoot = $root; runStatus = $runStatus; webUrl = $webUrl; signingStatus = $signingStatus }
        Write-Output ('MUSICRECOGNITION_RESULT ' + ($result | ConvertTo-Json -Depth 6 -Compress))
        exit 0
    }

    $runtimeManifestPath = Join-Path (Join-Path $root 'runtime') 'runtime.json'
    $validationArguments = @{ InstallRoot = $root; CheckDataRoot = $true }
    if (Test-Path -LiteralPath $runtimeManifestPath -PathType Leaf) {
        $validationArguments.CheckRuntime = $true
        $validationArguments.RuntimeRoot = (Join-Path $root 'runtime')
    }
    $null = Assert-LayoutInstallation @validationArguments
    $pwsh = Get-LauncherPwsh
    Invoke-LauncherStart -PowerShell $pwsh -StartScript $startScript -InstallRoot $root -DataRoot $dataRoot -ExtraArguments $StartArguments
    $exitCode = $script:launcherExitCode
    $rolledBackFrom = $null
    if ($exitCode) {
        $failedVersion = $current
        $rollbackTo = ''
        if (!$Version -and $state.PSObject.Properties['previous'] -and $state.previous) {
            $rollbackTo = [string]$state.previous
        }
        if (!$rollbackTo -or $rollbackTo -eq $current) {
            throw "The local stack failed to start (exit code $exitCode) and no previous version is available. See logs under '$dataRoot/logs'."
        }
        $rollbackLayout = Get-LayoutInstallation -InstallRoot $root -Version $rollbackTo
        $rollbackRoot = $rollbackLayout.VersionRoot
        $rollbackManifestPath = Join-Path $rollbackRoot 'bundle-manifest.json'
        $rollbackStartScript = Join-Path $rollbackRoot 'scripts/local/start-local.ps1'
        if (!(Test-Path -LiteralPath $rollbackManifestPath -PathType Leaf) -or !(Test-Path -LiteralPath $rollbackStartScript -PathType Leaf)) {
            throw "Version $current failed to start (exit code $exitCode), and rollback target $rollbackTo is incomplete. See logs under '$dataRoot/logs'."
        }

        Write-Warning "Version $current failed to start; rolling back to $rollbackTo."
        $state.current = $rollbackTo
        $state.previous = $failedVersion
        Write-LauncherState $statePath $state
        try {
            Set-LauncherPointer $root $rollbackRoot
        }
        catch {
            $state.current = $failedVersion
            $state.previous = $rollbackTo
            Write-LauncherState $statePath $state
            throw
        }

        $current = $rollbackTo
        $appRoot = $rollbackRoot
        $manifest = Read-LauncherJson $rollbackManifestPath
        $startScript = $rollbackStartScript
        $signing = $manifest.signing
        $signingStatus = if ($null -ne $signing -and $signing.PSObject.Properties['status']) { [string]$signing.status } else { 'unknown' }
        Invoke-LauncherStart -PowerShell $pwsh -StartScript $startScript -InstallRoot $root -DataRoot $dataRoot -ExtraArguments $StartArguments
        if ($script:launcherExitCode) {
            throw "Version $failedVersion failed to start, and the rollback to $rollbackTo also failed (exit code $($script:launcherExitCode)). See logs under '$dataRoot/logs'."
        }
        $rolledBackFrom = $failedVersion
    }
    $runState = Read-LauncherJson (Join-Path $dataRoot 'local-run.json')
    $webUrl = $null
    if ($null -ne $runState -and $runState.PSObject.Properties['webUrl']) { $webUrl = [string]$runState.webUrl }
    if ($Open -and $webUrl) {
        Start-Process -FilePath $webUrl | Out-Null
    }
    $result = [ordered]@{ status = $(if ($rolledBackFrom) { 'rolled-back' } else { 'started' }); version = $current; installRoot = $root; webUrl = $webUrl; signingStatus = $signingStatus }
    if ($rolledBackFrom) { $result.rolledBackFrom = $rolledBackFrom }
    Write-Output ('MUSICRECOGNITION_RESULT ' + ($result | ConvertTo-Json -Depth 6 -Compress))
    exit 0
}
catch {
    $code = 'LAUNCHER_ERROR'
    if ($_.Exception -and $_.Exception.Data -and $_.Exception.Data.Contains('Code')) {
        $code = [string]$_.Exception.Data['Code']
    }
    Write-Host ("ERROR [$code]: " + $_.Exception.Message) -ForegroundColor Red
    $result = [ordered]@{ status = 'failed'; code = $code; message = $_.Exception.Message }
    Write-Output ('MUSICRECOGNITION_RESULT ' + ($result | ConvertTo-Json -Depth 6 -Compress))
    exit 1
}
