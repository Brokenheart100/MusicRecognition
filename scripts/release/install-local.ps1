#requires -Version 7.0
<#
.SYNOPSIS
  Install a MusicRecognition bundle for the current user without administrator rights.
.DESCRIPTION
  Validates the bundle manifest and every file SHA256 before copying anything.
  The install root defaults to %LOCALAPPDATA%\MusicRecognition. In an interactive
  terminal the script asks once; -Browse opens a folder picker, and -InstallRoot
  skips the prompt. It installs to <InstallRoot>/app/<version>, maintains
  app/state.json and the app/current junction, copies the launcher and uninstall
  script to bin/, adds a Start Menu shortcut and an HKCU uninstall entry. Services
  are only started when -Start is passed.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$BundlePath,
    [string]$InstallRoot = '',
    [switch]$Browse,
    [string]$StartMenuRoot = '',
    [string]$UninstallRegistryRoot = '',
    [switch]$NoShortcut,
    [switch]$NoUninstallEntry,
    [switch]$RequireSignature,
    [switch]$Start,
    [switch]$Force,
    [switch]$SkipHealthCheck,
    [string]$HealthCheckCommand = '',
    [switch]$Quiet
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$workRoot = $null
$result = [ordered]@{ status = 'failed' }
try {
    $libCandidates = @(
        (Join-Path $PSScriptRoot 'lib/release-common.ps1'),
        (Join-Path $PSScriptRoot '../lib/release-common.ps1'),
        (Join-Path $PSScriptRoot '../../scripts/release/lib/release-common.ps1'),
        (Join-Path $PSScriptRoot '../../../scripts/release/lib/release-common.ps1')
    )
    $libPath = $null
    foreach ($candidate in $libCandidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $libPath = $candidate; break }
    }
    if (!$libPath) {
        throw "The release helper library lib/release-common.ps1 was not found next to the installer. Re-extract the bundle."
    }
    . $libPath
    Assert-ReleaseWindows

    if (!$InstallRoot) {
        $defaultInstallRoot = Get-LayoutDefaultInstallRoot
        $canPrompt = -not $Quiet -and [Environment]::UserInteractive
        if ($canPrompt) {
            try { $canPrompt = -not [Console]::IsInputRedirected } catch { $canPrompt = $false }
        }
        if ($canPrompt) {
            $InstallRoot = Read-ReleaseInstallRoot -DefaultRoot $defaultInstallRoot -Browse:$Browse
        }
        elseif ($Browse) {
            throw (New-ReleaseException 'INVALID_ARGUMENT' '-Browse requires an interactive terminal. Omit -Browse to use the default install root.')
        }
        if (!$InstallRoot) { $InstallRoot = $defaultInstallRoot }
    }
    $installRoot = Assert-ReleaseInstallRoot $InstallRoot
    $installLayout = Get-LayoutInstallation -InstallRoot $installRoot
    $appRoot = $installLayout.AppRoot
    $binRoot = $installLayout.BinRoot
    New-Item -ItemType Directory -Force -Path $appRoot, $binRoot | Out-Null

    $tempRoot = [System.IO.Path]::GetTempPath()
    if (!(Test-Path -LiteralPath $tempRoot -PathType Container)) {
        throw (New-ReleaseException 'TEMP_MISSING' "Temporary directory is not available: $tempRoot")
    }
    $workRoot = Join-Path $tempRoot ('MusicRecognition-install-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $workRoot | Out-Null

    Write-ReleaseStep "Inspecting bundle '$BundlePath'"
    $bundleInput = Resolve-ReleaseBundleInput -BundlePath $BundlePath -WorkRoot $workRoot
    $sourceBundle = $bundleInput.Root
    $sourceManifestPath = Join-Path $sourceBundle 'bundle-manifest.json'

    Write-ReleaseStep 'Validating bundle manifest and file SHA256 values'
    $source = Assert-ReleaseBundleManifest -BundleRoot $sourceBundle
    if ($RequireSignature) {
        Assert-ReleaseSignature -Manifest $source.Raw -BundleRoot $sourceBundle
    }
    $version = $source.Version
    $versionLayout = Get-LayoutInstallation -InstallRoot $installRoot -Version $version
    $signingStatus = [string](Get-ReleaseJsonProperty -Object $source.Signing -Name 'status' -Default 'unsigned')
    Write-ReleaseOk "Bundle $version verified: $($source.FileCount) files, $($source.TotalBytes) bytes, signing $signingStatus"

    $targetRoot = $versionLayout.VersionRoot
    $alreadyInstalled = $false
    if (Test-Path -LiteralPath $targetRoot -PathType Container) {
        Write-ReleaseStep "Version $version already exists under $targetRoot"
        $existingManifestHash = Get-ReleaseSha256 (Join-Path $targetRoot 'bundle-manifest.json')
        $sourceManifestHash = Get-ReleaseSha256 $sourceManifestPath
        if ($existingManifestHash -eq $sourceManifestHash) {
            $null = Assert-ReleaseBundleManifest -BundleRoot $targetRoot
            $alreadyInstalled = $true
            Write-ReleaseOk 'Existing files match the bundle; skipping the copy.'
        }
        elseif ($Force) {
            Remove-ReleaseTree -Path $targetRoot -Root $appRoot -Code 'VERSION_DELETE_REFUSED' | Out-Null
        }
        else {
            throw (New-ReleaseException 'VERSION_ALREADY_INSTALLED' "Version $version is already installed at $targetRoot with different content. Pass -Force to replace it.")
        }
    }

    if (!$alreadyInstalled) {
        $stageRoot = Join-Path $appRoot ('.install-' + [Guid]::NewGuid().ToString('N'))
        Write-ReleaseStep "Copying version $version to $targetRoot"
        try {
            $null = Copy-ReleaseBundleTree -SourceRoot $sourceBundle -DestinationRoot $stageRoot
            $null = Assert-ReleaseBundleManifest -BundleRoot $stageRoot
            if (Test-Path -LiteralPath $targetRoot) {
                Remove-ReleaseTree -Path $targetRoot -Root $appRoot -Code 'VERSION_DELETE_REFUSED' | Out-Null
            }
            [System.IO.Directory]::Move($stageRoot, $targetRoot)
        }
        finally {
            if (Test-Path -LiteralPath $stageRoot) {
                Remove-ReleaseTree -Path $stageRoot -Root $appRoot -Code 'STAGING_DELETE_REFUSED' | Out-Null
            }
        }
        $installed = Assert-ReleaseBundleManifest -BundleRoot $targetRoot
        Write-ReleaseOk "Installed $($installed.FileCount) files ($($installed.TotalBytes) bytes)"
    }

    Write-ReleaseStep 'Running bundle health check before switching to the new version'
    $health = Invoke-ReleaseHealthCheck -BundleRoot $targetRoot -HealthCheckCommand $HealthCheckCommand -SkipHealthCheck:$SkipHealthCheck
    if (!$health.Ok) {
        throw (New-ReleaseException 'HEALTH_CHECK_FAILED' "Bundle health check failed (mode $($health.Mode), exit $($health.ExitCode)): $($health.Output)")
    }
    Write-ReleaseOk "Health check passed (mode $($health.Mode))"

    Write-ReleaseStep 'Installing launcher and uninstall script'
    New-Item -ItemType Directory -Force -Path (Join-Path $binRoot 'lib') | Out-Null
    foreach ($name in @('launcher.ps1', 'uninstall-local.ps1')) {
        $sourceFile = Join-Path $targetRoot ('scripts/release/' + $name)
        if (!(Test-Path -LiteralPath $sourceFile -PathType Leaf)) {
            throw (New-ReleaseException 'PREREQUISITE_MISSING' "Installed version is missing '$name' at $sourceFile")
        }
        Copy-Item -LiteralPath $sourceFile -Destination (Join-Path $binRoot $name) -Force
    }
    $commonSource = Join-Path $targetRoot 'scripts/release/lib/release-common.ps1'
    if (!(Test-Path -LiteralPath $commonSource -PathType Leaf)) {
        throw (New-ReleaseException 'PREREQUISITE_MISSING' "Installed version is missing lib/release-common.ps1: $commonSource")
    }
    Copy-Item -LiteralPath $commonSource -Destination (Join-Path $binRoot 'lib/release-common.ps1') -Force
    $layoutSource = Join-Path $targetRoot 'scripts/lib/layout.ps1'
    if (!(Test-Path -LiteralPath $layoutSource -PathType Leaf)) {
        throw (New-ReleaseException 'PREREQUISITE_MISSING' "Installed version is missing scripts/lib/layout.ps1: $layoutSource")
    }
    Copy-Item -LiteralPath $layoutSource -Destination (Join-Path $binRoot 'lib/layout.ps1') -Force

    $state = Read-ReleaseState -InstallRoot $installRoot -AllowMissing
    $currentBefore = ''
    $previousBefore = ''
    if ($null -ne $state) {
        $currentBefore = [string](Get-ReleaseJsonProperty -Object $state -Name 'current' -Default '')
        $previousBefore = [string](Get-ReleaseJsonProperty -Object $state -Name 'previous' -Default '')
    }
    $newPrevious = $previousBefore
    if ($currentBefore -and $currentBefore -ne $version) {
        $newPrevious = $currentBefore
    }
    elseif ($previousBefore -eq $version) {
        $newPrevious = ''
    }
    if (!$newPrevious) { $newPrevious = $null }
    $stateValue = [ordered]@{
        schemaVersion = 1
        product = 'MusicRecognition'
        current = $version
        previous = $newPrevious
        installedAt = [DateTime]::UtcNow.ToString('o')
        installRoot = $installRoot
        signingStatus = $signingStatus
    }
    $statePath = Write-ReleaseState -InstallRoot $installRoot -State $stateValue
    $pointer = Set-ReleaseCurrentPointer -InstallRoot $installRoot -Version $version
    if ($pointer) { Write-ReleaseOk "Current pointer: $pointer" }
    else { Write-ReleaseWarn "The current junction could not be created; the launcher will repair it on first run." }

    Write-ReleaseStep 'Registering Start Menu shortcut and HKCU uninstall entry'
    $registration = Set-ReleaseRegistration -InstallRoot $installRoot -Version $version -EstimatedSizeBytes ([long]$source.TotalBytes) -StartMenuRoot $StartMenuRoot -UninstallRegistryRoot $UninstallRegistryRoot -NoShortcut:$NoShortcut -NoUninstallEntry:$NoUninstallEntry
    if ($registration.shortcut) { Write-ReleaseOk "Shortcut: $($registration.shortcut)" }
    if ($registration.uninstallKey) { Write-ReleaseOk "Uninstall entry: $($registration.uninstallKey)" }

    $started = $false
    if ($Start) {
        Write-ReleaseStep 'Starting the local stack because -Start was passed'
        $launcherPath = $versionLayout.LauncherPath
        $pwsh = Get-ReleasePwshPath
        & $pwsh -NoProfile -ExecutionPolicy Bypass -File $launcherPath -InstallRoot $installRoot -Quiet
        if ($LASTEXITCODE) {
            throw (New-ReleaseException 'START_FAILED' "Installation succeeded, but the local stack failed to start (exit code $LASTEXITCODE). Inspect logs under $(Join-Path $installRoot 'local/logs').")
        }
        $started = $true
        Write-ReleaseOk 'Local stack started.'
    }

    $result = [ordered]@{
        status = 'installed'
        version = $version
        installRoot = $installRoot
        appPath = $targetRoot
        statePath = $statePath
        alreadyInstalled = $alreadyInstalled
        shortcut = $registration.shortcut
        uninstallKey = $registration.uninstallKey
        signingStatus = $signingStatus
        healthCheckMode = $health.Mode
        started = $started
    }
    if (!$Quiet) {
        Write-Host ''
        Write-Host "MusicRecognition $version installed to $installRoot" -ForegroundColor Green
        Write-Host "  Launcher:  $(Join-Path $binRoot 'launcher.ps1')"
        Write-Host "  Signing:   $signingStatus (unsigned builds are incomplete for distribution)"
    }
    Write-ReleaseResult $result
    exit 0
}
catch {
    $code = 'UNEXPECTED_ERROR'
    if (Get-Command Get-ReleaseErrorCode -ErrorAction SilentlyContinue) {
        $code = Get-ReleaseErrorCode $_
        Write-ReleaseError $_.Exception.Message
    }
    else {
        Write-Host ('ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    }
    $result = [ordered]@{ status = 'failed'; code = $code; message = $_.Exception.Message }
    if (Get-Command Write-ReleaseResult -ErrorAction SilentlyContinue) {
        Write-ReleaseResult $result
    }
    else {
        Write-Output ('MUSICRECOGNITION_RESULT ' + ($result | ConvertTo-Json -Depth 6 -Compress))
    }
    exit 1
}
finally {
    if ($workRoot -and (Test-Path -LiteralPath $workRoot)) {
        if (Get-Command Remove-ReleaseTree -ErrorAction SilentlyContinue) {
            try { Remove-ReleaseTree -Path $workRoot -Root ([System.IO.Path]::GetTempPath()) -Code 'WORKROOT_DELETE_REFUSED' | Out-Null }
            catch { }
        }
    }
}
