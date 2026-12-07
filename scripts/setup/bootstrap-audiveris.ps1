#requires -Version 7.0
<#
.SYNOPSIS
  P0 local Audiveris engine bootstrap.
.DESCRIPTION
  Downloads, verifies, extracts and validates the pinned Audiveris engine into
  the current user's LocalAppData folder. It never installs Audiveris globally
  and never requires administrator rights.
#>
[CmdletBinding()]
param(
    [string]$ManifestPath = (Join-Path $PSScriptRoot 'audiveris-engine.json'),
    [string]$ManifestUrl = '',
    [string]$ManifestSha256 = '',
    [string]$ExpectedVersion = '',
    [string]$InstallRoot = '',
    [string]$CacheDirectory = '',
    [string]$ExistingEngineRoot = '',
    [string]$OfflineMsi = '',
    [switch]$Force,
    [switch]$ValidateOnly,
    [int]$TimeoutSec = 900
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Write-Step([string]$Message) {
    Write-Host "[audiveris-bootstrap] $Message"
}

function New-BootstrapException([string]$Code, [string]$Message) {
    $exception = [System.InvalidOperationException]::new($Message)
    $exception.Data['Code'] = $Code
    return $exception
}

function Resolve-AbsolutePath([string]$Path, [string]$BaseDirectory = (Get-Location).Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw (New-BootstrapException 'AUDIVERIS_PATH_EMPTY' 'A required path is empty.')
    }
    $expanded = [Environment]::ExpandEnvironmentVariables($Path)
    if (-not [System.IO.Path]::IsPathRooted($expanded)) {
        $expanded = Join-Path $BaseDirectory $expanded
    }
    return [System.IO.Path]::GetFullPath($expanded)
}

function Get-EngineManifest([string]$Path) {
    $resolved = Resolve-AbsolutePath $Path
    if (-not (Test-Path -LiteralPath $resolved -PathType Leaf)) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_MISSING' "Manifest not found: $resolved")
    }
    $raw = Get-Content -LiteralPath $resolved -Raw
    try {
        $manifest = $raw | ConvertFrom-Json -Depth 20
    }
    catch {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' "Manifest is not valid JSON: $resolved")
    }
    return [pscustomobject]@{ Path = $resolved; Value = $manifest }
}

function Resolve-RemoteManifestPath([string]$Url, [string]$Sha256, [string]$CacheDirectory) {
    $arguments = @{
        ManifestUrl = $Url
        ManifestSha256 = $Sha256
        Quiet = $true
    }
    if ($CacheDirectory) { $arguments.CacheDirectory = Join-Path $CacheDirectory 'manifests' }
    $output = @(& (Join-Path $PSScriptRoot 'resolve-engine-manifest.ps1') @arguments)
    $text = ($output -join [Environment]::NewLine).Trim()
    if ($LASTEXITCODE) {
        $failure = $null
        try { $failure = $text | ConvertFrom-Json } catch { }
        if ($null -ne $failure -and $failure.PSObject.Properties['code']) {
            throw (New-BootstrapException ([string]$failure.code) ([string]$failure.message))
        }
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_DOWNLOAD_FAILED' 'Could not resolve the remote engine manifest.')
    }
    try {
        $resolved = $text | ConvertFrom-Json
    }
    catch {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'The manifest resolver returned invalid JSON.')
    }
    if ([string]::IsNullOrWhiteSpace([string]$resolved.manifestPath)) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'The manifest resolver did not return a manifest path.')
    }
    return [pscustomobject]@{
        Path = [string]$resolved.manifestPath
        Sha256 = [string]$resolved.sha256
        Version = [string]$resolved.version
        Source = [string]$resolved.source
    }
}

function Assert-EngineManifest($Manifest) {
    if ($null -eq $Manifest) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest is empty.')
    }
    if ([int]$Manifest.schemaVersion -ne 1) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Unsupported manifest schemaVersion.')
    }
    if ([string]$Manifest.engine -ne 'audiveris') {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest engine must be audiveris.')
    }
    if ([string]$Manifest.platform -ne 'windows-x64') {
        throw (New-BootstrapException 'AUDIVERIS_PLATFORM_UNSUPPORTED' 'This bootstrap supports windows-x64 only.')
    }
    if ([string]::IsNullOrWhiteSpace([string]$Manifest.version)) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest version is required.')
    }
    if ([string]$Manifest.source.type -ne 'msi') {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest source.type must be msi.')
    }
    if ([string]$Manifest.source.url -notmatch '^https://') {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest source.url must use HTTPS.')
    }
    if ([string]$Manifest.source.sha256 -notmatch '^[0-9a-fA-F]{64}$') {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest source.sha256 must be 64 hex characters.')
    }
    if ([int64]$Manifest.source.sizeBytes -le 0) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest source.sizeBytes must be positive.')
    }
    if ($null -ne $Manifest.source.PSObject.Properties['mirrors']) {
        foreach ($mirror in @($Manifest.source.mirrors)) {
            if ([string]$mirror -notmatch '^https://') {
                throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest source.mirrors entries must use HTTPS.')
            }
        }
    }
    if ([string]$Manifest.install.mode -ne 'administrative-msi') {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest install.mode must be administrative-msi.')
    }
    if ([string]::IsNullOrWhiteSpace([string]$Manifest.install.engineDirectory)) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest install.engineDirectory is required.')
    }
    if ([string]::IsNullOrWhiteSpace([string]$Manifest.install.target)) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest install.target is required.')
    }
    if ($null -eq $Manifest.requiredFiles -or @($Manifest.requiredFiles).Count -eq 0) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest requiredFiles must not be empty.')
    }
    foreach ($file in @($Manifest.requiredFiles)) {
        $relative = [string]$file
        if ([System.IO.Path]::IsPathRooted($relative) -or $relative -match '(^|[\\/])\.\.([\\/]|$)') {
            throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' "requiredFiles entry must stay inside the engine root: $relative")
        }
    }
    if ($null -eq $Manifest.adapter -or [string]::IsNullOrWhiteSpace([string]$Manifest.adapter.version)) {
        throw (New-BootstrapException 'AUDIVERIS_MANIFEST_INVALID' 'Manifest adapter.version is required.')
    }
}

function Get-MissingFiles([string]$Root, $RequiredFiles) {
    $missing = [System.Collections.Generic.List[string]]::new()
    foreach ($file in @($RequiredFiles)) {
        $relative = ([string]$file).Replace('/', [System.IO.Path]::DirectorySeparatorChar).Replace('\', [System.IO.Path]::DirectorySeparatorChar)
        $full = Join-Path $Root $relative
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
            $missing.Add([string]$file)
        }
    }
    return $missing.ToArray()
}

function Get-EngineVersion([string]$EngineRoot) {
    $jar = Join-Path $EngineRoot 'app/audiveris.jar'
    if (Test-Path -LiteralPath $jar -PathType Leaf) {
        try {
            Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction SilentlyContinue
            $archive = [System.IO.Compression.ZipFile]::OpenRead($jar)
            try {
                $entry = $archive.GetEntry('META-INF/MANIFEST.MF')
                if ($null -ne $entry) {
                    $reader = [System.IO.StreamReader]::new($entry.Open())
                    try {
                        $text = $reader.ReadToEnd()
                    }
                    finally {
                        $reader.Dispose()
                    }
                    $match = [regex]::Match($text, '(?im)^Implementation-Version:\s*(\S+)\s*$')
                    if (-not $match.Success) {
                        $match = [regex]::Match($text, '(?im)^Bundle-Version:\s*(\S+)\s*$')
                    }
                    if ($match.Success) {
                        return [pscustomobject]@{ Version = $match.Groups[1].Value.Trim(); Source = 'jar-manifest' }
                    }
                }
            }
            finally {
                $archive.Dispose()
            }
        }
        catch {
            Write-Step "Could not read jar version: $($_.Exception.Message)"
        }
    }

    $exe = Join-Path $EngineRoot 'Audiveris.exe'
    if (Test-Path -LiteralPath $exe -PathType Leaf) {
        $info = (Get-Item -LiteralPath $exe).VersionInfo
        foreach ($candidate in @($info.ProductVersion, $info.FileVersion)) {
            if (-not [string]::IsNullOrWhiteSpace([string]$candidate)) {
                return [pscustomobject]@{ Version = ([string]$candidate).Trim(); Source = 'exe-version-info' }
            }
        }
    }
    return $null
}

function Test-VersionMatch([string]$Actual, [string]$Expected) {
    $match = [regex]::Match($Actual, '\d+(?:\.\d+){1,3}')
    if (-not $match.Success) {
        return $false
    }
    $normalized = $match.Value
    return ($normalized -eq $Expected) -or $normalized.StartsWith($Expected + '.')
}

function Test-EngineRoot([string]$Root, $Manifest) {
    $resolved = Resolve-AbsolutePath $Root
    if (-not (Test-Path -LiteralPath $resolved -PathType Container)) {
        throw (New-BootstrapException 'AUDIVERIS_ENGINE_MISSING' "Engine directory not found: $resolved")
    }
    $missing = @(Get-MissingFiles -Root $resolved -RequiredFiles $Manifest.requiredFiles)
    if ($missing.Count -gt 0) {
        throw (New-BootstrapException 'AUDIVERIS_FILES_MISSING' "Engine is incomplete; missing: $($missing -join ', ')")
    }
    $version = Get-EngineVersion $resolved
    if ($null -eq $version) {
        throw (New-BootstrapException 'AUDIVERIS_VERSION_UNKNOWN' 'Could not determine the installed Audiveris version.')
    }
    if (-not (Test-VersionMatch -Actual $version.Version -Expected ([string]$Manifest.version))) {
        throw (New-BootstrapException 'AUDIVERIS_VERSION_MISMATCH' "Expected Audiveris $($Manifest.version), found $($version.Version).")
    }
    return [pscustomobject]@{ Root = $resolved; Version = $version.Version; VersionSource = $version.Source; RequiredFiles = @($Manifest.requiredFiles) }
}

function Get-FreeSpaceBytes([string]$Path) {
    try {
        $root = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($Path))
        $driveName = $root.TrimEnd('\').TrimEnd(':')
        $drive = Get-PSDrive -Name $driveName -ErrorAction Stop
        if ($null -ne $drive.Free) {
            return [int64]$drive.Free
        }
    }
    catch {
        return $null
    }
    return $null
}

function Assert-DiskSpace([string]$Path, [int64]$RequiredBytes) {
    $free = Get-FreeSpaceBytes $Path
    if ($null -eq $free) {
        return
    }
    $reserve = [int64](64MB)
    if ($free -lt (($RequiredBytes * 2) + $reserve)) {
        throw (New-BootstrapException 'AUDIVERIS_DISK_SPACE' "Not enough free space at $($Path). Required at least $((($RequiredBytes * 2) + $reserve)) bytes, found $free.")
    }
}

function Get-InstallRoot($Manifest) {
    if (-not [string]::IsNullOrWhiteSpace($InstallRoot)) {
        return Resolve-AbsolutePath $InstallRoot
    }
    $expanded = [Environment]::ExpandEnvironmentVariables([string]$Manifest.install.target)
    return [System.IO.Path]::GetFullPath($expanded)
}

function Get-CacheRoot($Manifest) {
    if (-not [string]::IsNullOrWhiteSpace($CacheDirectory)) {
        return Resolve-AbsolutePath $CacheDirectory
    }
    $local = [Environment]::GetFolderPath('LocalApplicationData')
    if ([string]::IsNullOrWhiteSpace($local)) {
        $local = $env:TEMP
    }
    return [System.IO.Path]::GetFullPath((Join-Path $local ('MusicRecognition/cache/audiveris/' + [string]$Manifest.version)))
}

function Get-OfflineMsi([string]$Path, $Manifest) {
    $resolved = Resolve-AbsolutePath $Path
    if (-not (Test-Path -LiteralPath $resolved -PathType Leaf)) {
        throw (New-BootstrapException 'AUDIVERIS_MSI_MISSING' "Offline MSI not found: $resolved")
    }
    $item = Get-Item -LiteralPath $resolved
    if ($item.Length -ne [int64]$Manifest.source.sizeBytes) {
        throw (New-BootstrapException 'AUDIVERIS_SIZE_MISMATCH' "MSI size mismatch: expected $($Manifest.source.sizeBytes), found $($item.Length).")
    }
    $hash = (Get-FileHash -LiteralPath $resolved -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne ([string]$Manifest.source.sha256).ToLowerInvariant()) {
        throw (New-BootstrapException 'AUDIVERIS_HASH_MISMATCH' 'MSI SHA256 mismatch.')
    }
    return [pscustomobject]@{ Path = $resolved; Bytes = $item.Length; Cached = $true; ElapsedMs = 0; Sha256 = $hash }
}

function Get-VerifiedMsi($Manifest, [string]$CacheRoot) {
    New-Item -ItemType Directory -Force -Path $CacheRoot | Out-Null
    $fileName = [System.IO.Path]::GetFileName(([uri]$Manifest.source.url).AbsolutePath)
    $destination = Join-Path $CacheRoot $fileName
    $expectedHash = ([string]$Manifest.source.sha256).ToLowerInvariant()
    $expectedSize = [int64]$Manifest.source.sizeBytes

    if (Test-Path -LiteralPath $destination -PathType Leaf) {
        $item = Get-Item -LiteralPath $destination
        $actualHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($item.Length -eq $expectedSize -and $actualHash -eq $expectedHash) {
            Write-Step "Using verified cached MSI: $destination"
            return [pscustomobject]@{ Path = $destination; Bytes = $item.Length; Cached = $true; ElapsedMs = 0; Sha256 = $actualHash }
        }
        Write-Step 'Cached MSI is invalid; removing it.'
        Remove-Item -LiteralPath $destination -Force
    }

    $urls = [System.Collections.Generic.List[string]]::new()
    $urls.Add([string]$Manifest.source.url)
    if ($null -ne $Manifest.source.PSObject.Properties['mirrors']) {
        foreach ($mirror in @($Manifest.source.mirrors)) {
            if (-not [string]::IsNullOrWhiteSpace([string]$mirror)) {
                $urls.Add([string]$mirror)
            }
        }
    }

    $partial = $destination + '.partial'
    $lastError = $null
    $sourceIndex = 0
    foreach ($url in $urls) {
        $sourceIndex++
        for ($attempt = 1; $attempt -le 2; $attempt++) {
            $watch = [System.Diagnostics.Stopwatch]::StartNew()
            try {
                if (Test-Path -LiteralPath $partial) {
                    Remove-Item -LiteralPath $partial -Force
                }
                $sourceLabel = if ($sourceIndex -eq 1) { 'primary' } else { "mirror $($sourceIndex - 1)" }
                Write-Step "Downloading Audiveris $($Manifest.version) from $sourceLabel (attempt $attempt/2)"
                Invoke-WebRequest -Uri $url -OutFile $partial -TimeoutSec $TimeoutSec
                $watch.Stop()
                $item = Get-Item -LiteralPath $partial
                if ($item.Length -ne $expectedSize) {
                    throw (New-BootstrapException 'AUDIVERIS_SIZE_MISMATCH' "MSI size mismatch: expected $expectedSize, found $($item.Length).")
                }
                $actualHash = (Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash.ToLowerInvariant()
                if ($actualHash -ne $expectedHash) {
                    throw (New-BootstrapException 'AUDIVERIS_HASH_MISMATCH' 'MSI SHA256 mismatch.')
                }
                Move-Item -LiteralPath $partial -Destination $destination -Force
                return [pscustomobject]@{ Path = $destination; Bytes = $item.Length; Cached = $false; ElapsedMs = $watch.ElapsedMilliseconds; Sha256 = $actualHash; SourceIndex = $sourceIndex }
            }
            catch {
                $watch.Stop()
                $lastError = $_.Exception.Message
                if (Test-Path -LiteralPath $partial) {
                    Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
                }
                if ($attempt -lt 2) {
                    Start-Sleep -Seconds (2 * $attempt)
                }
            }
        }
    }
    throw (New-BootstrapException 'AUDIVERIS_DOWNLOAD_FAILED' "Could not download and verify the MSI: $lastError")
}

function Expand-AdministrativeMsi([string]$MsiPath, [string]$Destination, [string]$CacheRoot) {
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    New-Item -ItemType Directory -Force -Path $CacheRoot | Out-Null
    $log = Join-Path $CacheRoot ('extract-' + [DateTime]::UtcNow.ToString('yyyyMMddHHmmssfff') + '.log')
    $arguments = @('/a', ('"' + $MsiPath + '"'), '/qn', ('TARGETDIR="' + $Destination + '"'), '/l*v', ('"' + $log + '"'))
    $msiexec = Join-Path $env:SystemRoot 'System32\msiexec.exe'
    $process = Start-Process -FilePath $msiexec -ArgumentList $arguments -Wait -PassThru -WindowStyle Hidden
    if ($process.ExitCode -ne 0) {
        throw (New-BootstrapException 'AUDIVERIS_MSI_EXIT' "MSI administrative extraction failed with exit code $($process.ExitCode). Log: $log")
    }
}

function Find-EngineDirectory([string]$Staging, $Manifest) {
    $candidates = [System.Collections.Generic.List[string]]::new()
    $engineDirectory = [string]$Manifest.install.engineDirectory
    if (-not [string]::IsNullOrWhiteSpace($engineDirectory)) {
        $candidates.Add((Join-Path $Staging $engineDirectory))
    }
    $candidates.Add($Staging)

    foreach ($candidate in $candidates) {
        if ((Test-Path -LiteralPath $candidate -PathType Container) -and (-not (Get-MissingFiles -Root $candidate -RequiredFiles $Manifest.requiredFiles))) {
            return Resolve-AbsolutePath $candidate
        }
    }

    $found = Get-ChildItem -LiteralPath $Staging -Directory -Recurse -Depth 2 -ErrorAction SilentlyContinue | Where-Object {
        -not (Get-MissingFiles -Root $_.FullName -RequiredFiles $Manifest.requiredFiles)
    } | Select-Object -First 1
    if ($null -eq $found) {
        throw (New-BootstrapException 'AUDIVERIS_LAYOUT_MISMATCH' 'Could not locate the extracted Audiveris engine directory.')
    }
    return $found.FullName
}

function Install-EngineDirectory([string]$EngineSource, [string]$TargetRoot, $Manifest) {
    $parent = Split-Path -Path $TargetRoot -Parent
    if (-not (Test-Path -LiteralPath $parent -PathType Container)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }

    $backup = $null
    if (Test-Path -LiteralPath $TargetRoot) {
        $backup = $TargetRoot + '.backup-' + [DateTime]::UtcNow.ToString('yyyyMMddHHmmssfff') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
        Move-Item -LiteralPath $TargetRoot -Destination $backup
    }

    try {
        Move-Item -LiteralPath $EngineSource -Destination $TargetRoot
        $verified = Test-EngineRoot -Root $TargetRoot -Manifest $Manifest
        if ($null -ne $backup) {
            Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue
        }
        return $verified
    }
    catch {
        if (Test-Path -LiteralPath $TargetRoot) {
            Remove-Item -LiteralPath $TargetRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
        if ($null -ne $backup -and (Test-Path -LiteralPath $backup)) {
            Move-Item -LiteralPath $backup -Destination $TargetRoot
        }
        throw
    }
}

try {
    if (-not $IsWindows) {
        throw (New-BootstrapException 'AUDIVERIS_PLATFORM_UNSUPPORTED' 'This bootstrap supports Windows only.')
    }

    if (-not [string]::IsNullOrWhiteSpace($ManifestUrl)) {
        $remoteManifest = Resolve-RemoteManifestPath -Url $ManifestUrl -Sha256 $ManifestSha256 -CacheDirectory $CacheDirectory
        $ManifestPath = $remoteManifest.Path
        Write-Step "Remote manifest verified: $($remoteManifest.Sha256)"
    }

    $manifestInfo = Get-EngineManifest $ManifestPath
    $manifest = $manifestInfo.Value
    Assert-EngineManifest $manifest
    if (-not [string]::IsNullOrWhiteSpace($ExpectedVersion) -and [string]$manifest.version -ne $ExpectedVersion) {
        throw (New-BootstrapException 'AUDIVERIS_VERSION_MISMATCH' "Expected Audiveris $ExpectedVersion, manifest declares $($manifest.version).")
    }
    $installRoot = Get-InstallRoot $manifest
    $cacheRoot = Get-CacheRoot $manifest

    Write-Step "Manifest: $($manifestInfo.Path)"
    Write-Step "Audiveris $($manifest.version); target: $installRoot"

    if (-not [string]::IsNullOrWhiteSpace($ExistingEngineRoot)) {
        $existing = Test-EngineRoot -Root $ExistingEngineRoot -Manifest $manifest
        $result = [ordered]@{
            status = 'existing'
            engine = [string]$manifest.engine
            version = $existing.Version
            versionSource = $existing.VersionSource
            engineRoot = $existing.Root
            manifest = $manifestInfo.Path
            requiredFiles = @($manifest.requiredFiles)
            adapterVersion = [string]$manifest.adapter.version
        }
        Write-Output ($result | ConvertTo-Json -Depth 8)
        exit 0
    }

    if ($ValidateOnly) {
        $free = Get-FreeSpaceBytes $installRoot
        $result = [ordered]@{
            status = 'validated'
            engine = [string]$manifest.engine
            version = [string]$manifest.version
            platform = [string]$manifest.platform
            license = [string]$manifest.license
            manifest = $manifestInfo.Path
            installRoot = $installRoot
            cacheRoot = $cacheRoot
            requiredFiles = @($manifest.requiredFiles)
            adapterVersion = [string]$manifest.adapter.version
            source = [ordered]@{
                url = [string]$manifest.source.url
                sha256 = [string]$manifest.source.sha256
                sizeBytes = [int64]$manifest.source.sizeBytes
            }
            freeSpaceBytes = $free
        }
        Write-Output ($result | ConvertTo-Json -Depth 8)
        exit 0
    }

    if (Test-Path -LiteralPath $installRoot -PathType Container) {
        try {
            $verified = Test-EngineRoot -Root $installRoot -Manifest $manifest
            if (-not $Force) {
                $result = [ordered]@{
                    status = 'already-installed'
                    engine = [string]$manifest.engine
                    version = $verified.Version
                    versionSource = $verified.VersionSource
                    engineRoot = $verified.Root
                    manifest = $manifestInfo.Path
                    adapterVersion = [string]$manifest.adapter.version
                }
                Write-Output ($result | ConvertTo-Json -Depth 8)
                exit 0
            }
        }
        catch {
            Write-Step "Existing target is not healthy and will be replaced: $($_.Exception.Message)"
        }
    }

    Assert-DiskSpace -Path $installRoot -RequiredBytes ([int64]$manifest.source.sizeBytes)

    $source = $null
    if (-not [string]::IsNullOrWhiteSpace($OfflineMsi)) {
        $source = Get-OfflineMsi -Path $OfflineMsi -Manifest $manifest
        Write-Step "Using offline MSI: $($source.Path)"
    }
    else {
        $source = Get-VerifiedMsi -Manifest $manifest -CacheRoot $cacheRoot
    }

    $parent = Split-Path -Path $installRoot -Parent
    $staging = Join-Path $parent ('.staging-' + [guid]::NewGuid().ToString('N'))
    $extractWatch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        Write-Step "Extracting MSI to staging directory: $staging"
        Expand-AdministrativeMsi -MsiPath $source.Path -Destination $staging -CacheRoot $cacheRoot
        $extractWatch.Stop()
        $engineSource = Find-EngineDirectory -Staging $staging -Manifest $manifest
        $installWatch = [System.Diagnostics.Stopwatch]::StartNew()
        $verified = Install-EngineDirectory -EngineSource $engineSource -TargetRoot $installRoot -Manifest $manifest
        $installWatch.Stop()

        $result = [ordered]@{
            status = 'installed'
            engine = [string]$manifest.engine
            version = $verified.Version
            versionSource = $verified.VersionSource
            engineRoot = $verified.Root
            manifest = $manifestInfo.Path
            source = [ordered]@{
                path = $source.Path
                cached = $source.Cached
                bytes = $source.Bytes
                sha256 = $source.Sha256
            }
            downloadMs = $source.ElapsedMs
            extractMs = $extractWatch.ElapsedMilliseconds
            installMs = $installWatch.ElapsedMilliseconds
            requiredFiles = @($manifest.requiredFiles)
            adapterVersion = [string]$manifest.adapter.version
        }
        Write-Output ($result | ConvertTo-Json -Depth 8)
        exit 0
    }
    finally {
        if (Test-Path -LiteralPath $staging) {
            Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
catch {
    $code = 'AUDIVERIS_BOOTSTRAP_FAILED'
    if ($null -ne $_.Exception.Data -and $_.Exception.Data.Contains('Code')) {
        $code = [string]$_.Exception.Data['Code']
    }
    $failure = [ordered]@{
        status = 'failed'
        code = $code
        message = $_.Exception.Message
        manifest = $ManifestPath
        timestamp = [DateTime]::UtcNow.ToString('o')
    }
    Write-Output ($failure | ConvertTo-Json -Depth 6)
    exit 1
}
