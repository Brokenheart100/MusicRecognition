#requires -Version 7.0
<#
.SYNOPSIS
  Update or roll back a per-user MusicRecognition installation.
.DESCRIPTION
  Reads a release manifest (version, url, mirrors, sha256, size, minVersion,
  notes), downloads the package with retries and mirror fallback, verifies size
  and SHA256, stages and validates the new version, runs a health check, then
  switches app/state.json and the app/current junction atomically. The previous
  version directory is kept for -Rollback.
#>
[CmdletBinding()]
param(
    [string]$ManifestPath = '',
    [string]$InstallRoot = '',
    [string]$StartMenuRoot = '',
    [string]$UninstallRegistryRoot = '',
    [switch]$Rollback,
    [string]$OfflineBundle = '',
    [switch]$RequireSignature,
    [switch]$SkipHealthCheck,
    [string]$HealthCheckCommand = '',
    [int]$RetryCount = 3,
    [string]$Proxy = '',
    [switch]$Force,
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
    if (!$libPath) { throw 'The release helper library lib/release-common.ps1 was not found next to the updater. Re-extract the bundle.' }
    . $libPath
    Assert-ReleaseWindows

    if (!$InstallRoot) {
        $localAppData = [Environment]::GetFolderPath('LocalApplicationData')
        if (!$localAppData) { throw (New-ReleaseException 'INSTALL_ROOT_UNKNOWN' 'Could not resolve LOCALAPPDATA. Pass -InstallRoot explicitly.') }
        $InstallRoot = Join-Path $localAppData 'MusicRecognition'
    }
    $installRoot = Assert-ReleaseInstallRoot $InstallRoot
    $stateFile = Join-Path $installRoot 'app/state.json'
    if (!(Test-Path -LiteralPath $stateFile -PathType Leaf)) {
        throw (New-ReleaseException 'NOT_INSTALLED' "MusicRecognition is not installed under '$installRoot'. Run scripts/release/install-local.ps1 first.")
    }
    $state = Read-ReleaseState -InstallRoot $installRoot
    $current = [string](Get-ReleaseJsonProperty -Object $state -Name 'current' -Default '')
    $previous = [string](Get-ReleaseJsonProperty -Object $state -Name 'previous' -Default '')
    if (!$current) { throw (New-ReleaseException 'STATE_INVALID' "Install state '$stateFile' has no current version.") }
    Assert-ReleaseVersion $current 'installed version'
    $appRoot = Join-Path $installRoot 'app'
    $binRoot = Join-Path $installRoot 'bin'
    if (!(Test-Path -LiteralPath (Join-Path $binRoot 'launcher.ps1') -PathType Leaf)) {
        throw (New-ReleaseException 'INSTALL_INCOMPLETE' "The launcher is missing from '$binRoot'. Reinstall with install-local.ps1.")
    }

    if ($Rollback) {
        if (!$previous) { throw (New-ReleaseException 'NO_ROLLBACK_TARGET' 'No previous version is recorded, so there is nothing to roll back to.') }
        Assert-ReleaseVersion $previous 'previous version'
        $rollbackRoot = Join-Path $appRoot $previous
        if (!(Test-Path -LiteralPath $rollbackRoot -PathType Container)) {
            throw (New-ReleaseException 'ROLLBACK_TARGET_MISSING' "The previous version directory is missing: $rollbackRoot")
        }
        Write-ReleaseStep "Validating rollback target $previous"
        $rolled = Assert-ReleaseBundleManifest -BundleRoot $rollbackRoot
        $health = Invoke-ReleaseHealthCheck -BundleRoot $rollbackRoot -HealthCheckCommand $HealthCheckCommand -SkipHealthCheck:$SkipHealthCheck
        if (!$health.Ok) {
            throw (New-ReleaseException 'HEALTH_CHECK_FAILED' "Rollback target $previous failed its health check (mode $($health.Mode)): $($health.Output)")
        }
        $rolledSigning = [string](Get-ReleaseJsonProperty -Object $rolled.Signing -Name 'status' -Default 'unsigned')
        $newState = [ordered]@{
            schemaVersion = 1
            product = 'MusicRecognition'
            current = $previous
            previous = $current
            installedAt = [DateTime]::UtcNow.ToString('o')
            installRoot = $installRoot
            signingStatus = $rolledSigning
            rolledBackFrom = $current
        }
        $null = Write-ReleaseState -InstallRoot $installRoot -State $newState
        $pointer = Set-ReleaseCurrentPointer -InstallRoot $installRoot -Version $previous
        $registration = Set-ReleaseRegistration -InstallRoot $installRoot -Version $previous -EstimatedSizeBytes ([long]$rolled.TotalBytes) -StartMenuRoot $StartMenuRoot -UninstallRegistryRoot $UninstallRegistryRoot
        $result = [ordered]@{
            status = 'rolledBack'
            version = $previous
            previous = $current
            installRoot = $installRoot
            pointer = $pointer
            shortcut = $registration.shortcut
            uninstallKey = $registration.uninstallKey
            signingStatus = $rolledSigning
            healthCheckMode = $health.Mode
        }
        if (!$Quiet) {
            Write-Host ''
            Write-Host "Rolled back to $previous (previous was $current)" -ForegroundColor Green
        }
        Write-ReleaseResult $result
        exit 0
    }

    if (!$ManifestPath) {
        throw (New-ReleaseException 'MANIFEST_REQUIRED' 'Pass -ManifestPath <release.json> for an update, or -Rollback to return to the previous version.')
    }
    $manifestFile = Resolve-ReleaseFullPath $ManifestPath
    Write-ReleaseStep "Reading release manifest '$manifestFile'"
    $release = Read-ReleaseManifest $manifestFile
    $version = $release.Version
    Write-ReleaseOk "Release $version (minVersion $($release.MinVersion), $($release.Size) bytes, sha256 $($release.Sha256))"

    if ($current -eq $version -and !$Force) {
        $result = [ordered]@{ status = 'upToDate'; version = $version; installRoot = $installRoot; previous = $previous }
        if (!$Quiet) { Write-Host "Version $version is already installed." -ForegroundColor Green }
        Write-ReleaseResult $result
        exit 0
    }
    if ((Compare-ReleaseVersion $version $current) -lt 0) {
        if (!$Force) {
            throw (New-ReleaseException 'DOWNGRADE_REFUSED' "Refusing to downgrade from $current to $version without -Force. Use -Rollback to return to the recorded previous version.")
        }
        Write-ReleaseWarn "Forcing a downgrade from $current to $version"
    }
    if ((Compare-ReleaseVersion $current $release.MinVersion) -lt 0) {
        throw (New-ReleaseException 'MIN_VERSION_NOT_MET' "Installed version $current is older than the release minVersion $($release.MinVersion). A full reinstall is required.")
    }
    if ($RequireSignature) {
        $declaredSigning = [string](Get-ReleaseJsonProperty -Object $release.Signing -Name 'status' -Default 'unsigned')
        if ($declaredSigning -ne 'signed') {
            throw (New-ReleaseException 'SIGNATURE_REQUIRED' "Release manifest reports signing status '$declaredSigning'; refusing the update because -RequireSignature was passed.")
        }
    }

    $tempRoot = [System.IO.Path]::GetTempPath()
    if (!(Test-Path -LiteralPath $tempRoot -PathType Container)) { throw (New-ReleaseException 'TEMP_MISSING' "Temporary directory is not available: $tempRoot") }
    $workRoot = Join-Path $tempRoot ('MusicRecognition-update-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $workRoot | Out-Null

    $safeFileName = [System.IO.Path]::GetFileName($release.FileName)
    if (!$safeFileName -or $safeFileName -ne $release.FileName) {
        throw (New-ReleaseException 'RELEASE_MANIFEST_INVALID' "Release manifest fileName is not a plain file name: $($release.FileName)")
    }
    $packagePath = Join-Path $workRoot $safeFileName
    $usedSource = ''
    if ($OfflineBundle) {
        $offlinePath = Resolve-ReleaseFullPath $OfflineBundle
        Write-ReleaseStep "Verifying offline bundle '$offlinePath'"
        $copied = Copy-ReleaseFromSource -Source $offlinePath -Destination $packagePath -ExpectedSha256 $release.Sha256 -ExpectedSize $release.Size
        $usedSource = 'offline:' + $offlinePath
    }
    else {
        $sources = @()
        if ($release.Url) { $sources += $release.Url }
        foreach ($mirror in $release.Mirrors) { $sources += [string]$mirror }
        if ($sources.Count -eq 0) {
            throw (New-ReleaseException 'RELEASE_SOURCE_MISSING' 'The release manifest has no url or mirrors. Pass -OfflineBundle <zip> to update offline.')
        }
        $copied = $null
        $sourceErrors = @()
        foreach ($candidate in $sources) {
            try {
                Write-ReleaseStep "Fetching package from $candidate"
                $copied = Copy-ReleaseFromSource -Source $candidate -Destination $packagePath -ExpectedSha256 $release.Sha256 -ExpectedSize $release.Size -RetryCount $RetryCount -Proxy $Proxy
                $usedSource = $candidate
                break
            }
            catch {
                $sourceErrors += ([string]$candidate + ' -> ' + $_.Exception.Message)
                Write-ReleaseWarn "Package source failed: $candidate"
            }
        }
        if (!$copied) {
            throw (New-ReleaseException 'DOWNLOAD_FAILED' ('All package sources failed: ' + ($sourceErrors -join ' | ')))
        }
    }
    Write-ReleaseOk "Package verified: $($copied.Size) bytes, sha256 $($copied.Sha256)"

    Write-ReleaseStep 'Extracting and validating the staged bundle'
    $bundleInput = Resolve-ReleaseBundleInput -BundlePath $packagePath -WorkRoot $workRoot
    $bundleRoot = $bundleInput.Root
    $sourceManifest = Assert-ReleaseBundleManifest -BundleRoot $bundleRoot
    if ($sourceManifest.Version -ne $version) {
        throw (New-ReleaseException 'VERSION_MISMATCH' "Release manifest says $version but the package manifest says $($sourceManifest.Version).")
    }
    if ($RequireSignature) { Assert-ReleaseSignature -Manifest $sourceManifest.Raw -BundleRoot $bundleRoot }
    $signingStatus = [string](Get-ReleaseJsonProperty -Object $sourceManifest.Signing -Name 'status' -Default 'unsigned')
    Write-ReleaseOk "Bundle $version verified: $($sourceManifest.FileCount) files, signing $signingStatus"

    $targetRoot = Join-Path $appRoot $version
    $alreadyInstalled = $false
    if (Test-Path -LiteralPath $targetRoot -PathType Container) {
        $existingHash = Get-ReleaseSha256 (Join-Path $targetRoot 'bundle-manifest.json')
        $sourceHash = Get-ReleaseSha256 (Join-Path $bundleRoot 'bundle-manifest.json')
        if ($existingHash -eq $sourceHash) {
            $null = Assert-ReleaseBundleManifest -BundleRoot $targetRoot
            $alreadyInstalled = $true
            Write-ReleaseOk "Version $version is already present on disk; only the switch remains."
        }
        elseif ($Force) {
            Remove-ReleaseTree -Path $targetRoot -Root $appRoot -Code 'VERSION_DELETE_REFUSED' | Out-Null
        }
        else {
            throw (New-ReleaseException 'VERSION_ALREADY_INSTALLED' "Version $version already exists at $targetRoot with different content. Pass -Force to replace it.")
        }
    }
    if (!$alreadyInstalled) {
        $stageRoot = Join-Path $appRoot ('.update-' + [Guid]::NewGuid().ToString('N'))
        Write-ReleaseStep "Staging version $version under $appRoot"
        try {
            $null = Copy-ReleaseBundleTree -SourceRoot $bundleRoot -DestinationRoot $stageRoot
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
        Write-ReleaseOk "Staged $($installed.FileCount) files ($($installed.TotalBytes) bytes)"
    }

    Write-ReleaseStep 'Running health check on the new version before switching'
    $health = Invoke-ReleaseHealthCheck -BundleRoot $targetRoot -HealthCheckCommand $HealthCheckCommand -SkipHealthCheck:$SkipHealthCheck
    if (!$health.Ok) {
        throw (New-ReleaseException 'HEALTH_CHECK_FAILED' "The new version failed its health check (mode $($health.Mode)): $($health.Output). The current version remains active.")
    }

    $newPrevious = $current
    if ($current -eq $version) { $newPrevious = $previous }
    if (!$newPrevious) { $newPrevious = $null }
    $newState = [ordered]@{
        schemaVersion = 1
        product = 'MusicRecognition'
        current = $version
        previous = $newPrevious
        installedAt = [DateTime]::UtcNow.ToString('o')
        installRoot = $installRoot
        signingStatus = $signingStatus
        source = $usedSource
    }
    $statePath = Write-ReleaseState -InstallRoot $installRoot -State $newState
    $pointer = Set-ReleaseCurrentPointer -InstallRoot $installRoot -Version $version
    $registration = Set-ReleaseRegistration -InstallRoot $installRoot -Version $version -EstimatedSizeBytes ([long]$sourceManifest.TotalBytes) -StartMenuRoot $StartMenuRoot -UninstallRegistryRoot $UninstallRegistryRoot

    $result = [ordered]@{
        status = 'updated'
        version = $version
        previous = $newPrevious
        installRoot = $installRoot
        appPath = $targetRoot
        statePath = $statePath
        source = $usedSource
        signingStatus = $signingStatus
        healthCheckMode = $health.Mode
        shortcut = $registration.shortcut
        uninstallKey = $registration.uninstallKey
    }
    if (!$Quiet) {
        Write-Host ''
        Write-Host "Updated to $version (previous $newPrevious kept for -Rollback)" -ForegroundColor Green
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
