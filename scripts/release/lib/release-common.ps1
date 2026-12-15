#requires -Version 7.0
<#
.SYNOPSIS
  Shared helpers for the MusicRecognition per-user local distribution tooling.
.DESCRIPTION
  Dot-source this file from scripts under scripts/release. It centralizes path
  containment checks, SHA256 and bundle-manifest validation, install state,
  shortcut and uninstall-registration handling, and download helpers.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$script:ReleaseProduct = 'MusicRecognition'
$script:ReleasePlatform = 'windows-x64'
$script:ReleaseSchemaVersion = 1
$script:ReleaseVersionPattern = '^\d+\.\d+\.\d+$'
$script:ReleaseSha256Pattern = '^[0-9a-f]{64}$'
$script:ReleaseManifestName = 'bundle-manifest.json'
$script:ReleaseStateRelative = 'app/state.json'
$script:ReleaseRegistryKeyName = 'MusicRecognition'

# Resolve the shared layout library in both the repository
# (scripts/lib/layout.ps1) and the installed launcher copy (bin/lib/layout.ps1).
$layoutCandidates = @(
    (Join-Path $PSScriptRoot 'layout.ps1'),
    (Join-Path $PSScriptRoot '../../lib/layout.ps1')
)
foreach ($layoutCandidate in $layoutCandidates) {
    if (Test-Path -LiteralPath $layoutCandidate -PathType Leaf) {
        . $layoutCandidate
        break
    }
}

function New-ReleaseException {
    param(
        [Parameter(Mandatory = $true)][string]$Code,
        [Parameter(Mandatory = $true)][string]$Message
    )
    $exception = [System.InvalidOperationException]::new($Message)
    $exception.Data['Code'] = $Code
    return $exception
}

function Get-ReleaseErrorCode {
    param([Parameter(Mandatory = $true)]$ErrorRecord)
    if ($ErrorRecord.Exception -and $ErrorRecord.Exception.Data -and $ErrorRecord.Exception.Data.Contains('Code')) {
        return [string]$ErrorRecord.Exception.Data['Code']
    }
    return 'UNEXPECTED_ERROR'
}

function Write-ReleaseStep {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-ReleaseOk {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host "    $Message" -ForegroundColor Green
}

function Write-ReleaseWarn {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host "WARN: $Message" -ForegroundColor Yellow
}

function Write-ReleaseError {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host "ERROR: $Message" -ForegroundColor Red
}

function Write-ReleaseResult {
    param([Parameter(Mandatory = $true)]$Value)
    $json = $Value | ConvertTo-Json -Depth 20 -Compress
    Write-Output ('MUSICRECOGNITION_RESULT ' + $json)
}

function Assert-ReleaseWindows {
    if (!$IsWindows) {
        throw (New-ReleaseException 'UNSUPPORTED_PLATFORM' 'The local distribution scripts currently support Windows only.')
    }
}

function Assert-ReleaseVersion {
    param([Parameter(Mandatory = $true)][string]$Version, [string]$Label = 'version')
    if ($Version -notmatch $script:ReleaseVersionPattern) {
        throw (New-ReleaseException 'VERSION_INVALID' "Invalid $Label '$Version'. Expected three numeric components such as 0.1.0.")
    }
}

function Compare-ReleaseVersion {
    param([Parameter(Mandatory = $true)][string]$Left, [Parameter(Mandatory = $true)][string]$Right)
    $leftParts = $Left.Split('.')
    $rightParts = $Right.Split('.')
    for ($index = 0; $index -lt 3; $index++) {
        $leftValue = [int]$leftParts[$index]
        $rightValue = [int]$rightParts[$index]
        if ($leftValue -lt $rightValue) { return -1 }
        if ($leftValue -gt $rightValue) { return 1 }
    }
    return 0
}

function Assert-ReleaseSha256 {
    param([Parameter(Mandatory = $true)][string]$Sha256)
    $normalized = $Sha256.Trim().ToLowerInvariant()
    if ($normalized -notmatch $script:ReleaseSha256Pattern) {
        throw (New-ReleaseException 'SHA256_INVALID' "Invalid SHA256 value '$Sha256'.")
    }
    return $normalized
}

function Get-ReleaseJsonProperty {
    param($Object, [Parameter(Mandatory = $true)][string]$Name, $Default = $null)
    if ($null -eq $Object) { return $Default }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return $Default }
    if ($null -eq $property.Value) { return $Default }
    return $property.Value
}

function Resolve-ReleaseFullPath {
    param([Parameter(Mandatory = $true)][string]$Path, [string]$BaseDirectory = '')
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw (New-ReleaseException 'PATH_EMPTY' 'A required path is empty.')
    }
    if ([string]::IsNullOrWhiteSpace($BaseDirectory)) { $BaseDirectory = (Get-Location).ProviderPath }
    $expanded = [Environment]::ExpandEnvironmentVariables($Path.Trim())
    if (![System.IO.Path]::IsPathRooted($expanded)) {
        $expanded = Join-Path $BaseDirectory $expanded
    }
    return [System.IO.Path]::GetFullPath($expanded)
}

function Get-ReleaseNormalizedPath {
    param([Parameter(Mandatory = $true)][string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path).Replace('/', '\')
    while ($full.Length -gt 1 -and $full.EndsWith('\')) {
        $full = $full.Substring(0, $full.Length - 1)
    }
    return $full
}

function Test-ReleasePathWithin {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$Root)
    $fullPath = Get-ReleaseNormalizedPath $Path
    $fullRoot = Get-ReleaseNormalizedPath $Root
    if ($fullPath.Equals($fullRoot, [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
    $prefix = $fullRoot
    if (!$prefix.EndsWith('\')) { $prefix = $prefix + '\' }
    return $fullPath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
}

function Assert-ReleasePathWithin {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Root,
        [string]$Code = 'PATH_OUTSIDE_ROOT'
    )
    if (!(Test-ReleasePathWithin -Path $Path -Root $Root)) {
        throw (New-ReleaseException $Code "Refusing to operate on '$Path' because it is outside '$Root'.")
    }
}

function Assert-ReleaseInstallRoot {
    param([Parameter(Mandatory = $true)][string]$InstallRoot)
    $resolved = Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $InstallRoot)
    if ($resolved -match '^[A-Za-z]:$' -or $resolved -eq '\') {
        throw (New-ReleaseException 'INSTALL_ROOT_INVALID' "Refusing to use filesystem root as install root: $resolved")
    }
    return $resolved
}

function Get-ReleaseDefaultInstallRoot {
    if (Get-Command Get-LayoutDefaultInstallRoot -ErrorAction SilentlyContinue) {
        return Get-LayoutDefaultInstallRoot
    }
    $localAppData = [Environment]::GetFolderPath('LocalApplicationData')
    if ([string]::IsNullOrWhiteSpace($localAppData)) {
        throw (New-ReleaseException 'INSTALL_ROOT_UNKNOWN' 'Could not resolve the per-user LOCALAPPDATA directory. Pass -InstallRoot explicitly.')
    }
    return (Get-ReleaseNormalizedPath (Join-Path $localAppData 'MusicRecognition'))
}

function Read-ReleaseInstallRoot {
    param(
        [Parameter(Mandatory = $true)][string]$DefaultRoot,
        [switch]$Browse
    )

    if ($Browse) {
        try {
            Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
            $dialog = [System.Windows.Forms.FolderBrowserDialog]::new()
            try {
                $dialog.Description = 'Select the MusicRecognition install folder'
                $dialog.UseDescriptionForTitle = $true
                $dialog.SelectedPath = $DefaultRoot
                $dialog.ShowNewFolderButton = $true
                if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
                    return $dialog.SelectedPath
                }
                return $DefaultRoot
            }
            finally {
                $dialog.Dispose()
            }
        }
        catch {
            Write-Warning "Folder picker is unavailable: $($_.Exception.Message). Falling back to the console prompt."
        }
    }

    Write-Host ''
    Write-Host 'MusicRecognition install location' -ForegroundColor Cyan
    Write-Host "  Default: $DefaultRoot"
    $answer = Read-Host 'Press Enter to use the default, or enter another folder'
    if ([string]::IsNullOrWhiteSpace($answer)) { return $DefaultRoot }
    return $answer.Trim()
}

function Get-ReleaseSha256 {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw (New-ReleaseException 'HASH_SOURCE_MISSING' "Cannot hash missing file: $Path")
    }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Read-ReleaseJson {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw (New-ReleaseException 'JSON_FILE_NOT_FOUND' "JSON file not found: $Path")
    }
    $raw = Get-Content -LiteralPath $Path -Raw
    try {
        return ($raw | ConvertFrom-Json -Depth 32)
    }
    catch {
        throw (New-ReleaseException 'JSON_PARSE_FAILED' "Cannot parse JSON file '$Path': $($_.Exception.Message)")
    }
}

function Write-ReleaseJsonAtomic {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)]$Value,
        [int]$Depth = 32
    )
    $directory = Split-Path -Parent $Path
    if (!$directory) { $directory = (Get-Location).ProviderPath }
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
    $temp = Join-Path $directory ('.' + [System.IO.Path]::GetFileName($Path) + '.' + [Guid]::NewGuid().ToString('N') + '.tmp')
    $json = $Value | ConvertTo-Json -Depth $Depth
    [System.IO.File]::WriteAllText($temp, $json, [System.Text.UTF8Encoding]::new($false))
    try {
        [System.IO.File]::Move($temp, $Path, $true)
    }
    finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }
    }
}

function Write-ReleaseTextAtomic {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Text)
    $directory = Split-Path -Parent $Path
    if (!$directory) { $directory = (Get-Location).ProviderPath }
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
    $temp = Join-Path $directory ('.' + [System.IO.Path]::GetFileName($Path) + '.' + [Guid]::NewGuid().ToString('N') + '.tmp')
    [System.IO.File]::WriteAllText($temp, $Text, [System.Text.UTF8Encoding]::new($false))
    try {
        [System.IO.File]::Move($temp, $Path, $true)
    }
    finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }
    }
}

function Assert-ReleaseCommand {
    param([Parameter(Mandatory = $true)][string]$Name, [string]$Hint = '')
    if (!(Get-Command $Name -ErrorAction SilentlyContinue)) {
        $message = "Required command '$Name' was not found."
        if ($Hint) { $message = $message + ' ' + $Hint }
        throw (New-ReleaseException 'PREREQUISITE_MISSING' $message)
    }
}

function Resolve-ReleaseSource {
    param([Parameter(Mandatory = $true)][string]$Source, [string]$BaseDirectory = '')
    if ([string]::IsNullOrWhiteSpace($Source)) {
        throw (New-ReleaseException 'SOURCE_EMPTY' 'The package source is empty.')
    }
    $trimmed = $Source.Trim()
    if ($trimmed -match '^[A-Za-z]:[\\/]' -or $trimmed.StartsWith('\\')) {
        return [pscustomobject]@{ Kind = 'local'; Path = Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $trimmed $BaseDirectory); Uri = $null }
    }
    $uri = $null
    if ([Uri]::TryCreate($trimmed, [UriKind]::Absolute, [ref]$uri) -and $uri.IsAbsoluteUri) {
        if ($uri.Scheme -eq 'file') {
            return [pscustomobject]@{ Kind = 'local'; Path = Get-ReleaseNormalizedPath $uri.LocalPath; Uri = $uri }
        }
        if ($uri.Scheme -eq 'https') {
            return [pscustomobject]@{ Kind = 'https'; Path = $null; Uri = $uri }
        }
        if ($uri.Scheme -eq 'http') {
            throw (New-ReleaseException 'INSECURE_SOURCE' "Refusing plain HTTP source '$Source'. Use HTTPS or a local path.")
        }
        throw (New-ReleaseException 'SOURCE_SCHEME_UNSUPPORTED' "Unsupported package source scheme '$($uri.Scheme)': $Source")
    }
    return [pscustomobject]@{ Kind = 'local'; Path = Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $trimmed $BaseDirectory); Uri = $null }
}

function Copy-ReleaseFromSource {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [Parameter(Mandatory = $true)][long]$ExpectedSize,
        [int]$RetryCount = 3,
        [string]$Proxy = '',
        [int]$TimeoutSec = 300
    )
    $resolved = Resolve-ReleaseSource $Source
    $destinationDirectory = Split-Path -Parent $Destination
    if ($destinationDirectory) { New-Item -ItemType Directory -Force -Path $destinationDirectory | Out-Null }
    if ($resolved.Kind -eq 'local') {
        if (!(Test-Path -LiteralPath $resolved.Path -PathType Leaf)) {
            throw (New-ReleaseException 'PACKAGE_NOT_FOUND' "Package source not found: $($resolved.Path)")
        }
        Copy-Item -LiteralPath $resolved.Path -Destination $Destination -Force
    }
    else {
        $attempts = [Math]::Max(1, $RetryCount)
        $lastError = ''
        for ($attempt = 1; $attempt -le $attempts; $attempt++) {
            try {
                $request = @{ Uri = $resolved.Uri.AbsoluteUri; OutFile = $Destination; TimeoutSec = $TimeoutSec; ErrorAction = 'Stop' }
                if ($Proxy) { $request['Proxy'] = $Proxy }
                Invoke-WebRequest @request
                $lastError = ''
            }
            catch {
                $lastError = $_.Exception.Message
                if (Test-Path -LiteralPath $Destination) { Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue }
                if ($attempt -lt $attempts) { Start-Sleep -Seconds ([Math]::Min(10, $attempt * 2)) }
            }
            if (!$lastError -and (Test-Path -LiteralPath $Destination -PathType Leaf)) { break }
        }
        if (!(Test-Path -LiteralPath $Destination -PathType Leaf)) {
            throw (New-ReleaseException 'DOWNLOAD_FAILED' "Could not download '$($resolved.Uri.AbsoluteUri)' after $attempts attempt(s): $lastError")
        }
    }
    $actualSize = (Get-Item -LiteralPath $Destination).Length
    if ($actualSize -ne $ExpectedSize) {
        Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
        throw (New-ReleaseException 'SIZE_MISMATCH' "Package size mismatch for '$Source': expected $ExpectedSize bytes, got $actualSize.")
    }
    $actualSha256 = Get-ReleaseSha256 $Destination
    if ($actualSha256 -ne $ExpectedSha256) {
        Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
        throw (New-ReleaseException 'HASH_MISMATCH' "Package SHA256 mismatch for '$Source': expected $ExpectedSha256, got $actualSha256.")
    }
    return [pscustomobject]@{ Path = $Destination; Size = $actualSize; Sha256 = $actualSha256 }
}

function Get-ReleaseBundleFiles {
    param([Parameter(Mandatory = $true)][string]$BundleRoot, [string[]]$ExcludeRelative = @($script:ReleaseManifestName))
    $root = Get-ReleaseNormalizedPath $BundleRoot
    if (!(Test-Path -LiteralPath $root -PathType Container)) {
        throw (New-ReleaseException 'BUNDLE_NOT_FOUND' "Bundle directory not found: $root")
    }
    foreach ($directory in [System.IO.Directory]::EnumerateDirectories($root, '*', [System.IO.SearchOption]::AllDirectories)) {
        $attributes = [System.IO.FileInfo]::new($directory).Attributes
        if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw (New-ReleaseException 'BUNDLE_REPARSE_POINT' "Bundle contains a reparse point, which is not allowed: $directory")
        }
    }
    $entries = [System.Collections.Generic.List[object]]::new()
    foreach ($file in [System.IO.Directory]::EnumerateFiles($root, '*', [System.IO.SearchOption]::AllDirectories)) {
        $info = [System.IO.FileInfo]::new($file)
        if (($info.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw (New-ReleaseException 'BUNDLE_REPARSE_POINT' "Bundle contains a reparse point, which is not allowed: $file")
        }
        $relative = [System.IO.Path]::GetRelativePath($root, $file).Replace('\', '/')
        if ($ExcludeRelative -contains $relative) { continue }
        $entries.Add([pscustomobject]@{ RelativePath = $relative; FullPath = $file; Size = [long]$info.Length; Sha256 = $null })
    }
    return @($entries | Sort-Object -Property RelativePath)
}

function Find-ReleaseBundleRoot {
    param([Parameter(Mandatory = $true)][string]$Path)
    $root = Get-ReleaseNormalizedPath $Path
    if (!(Test-Path -LiteralPath $root -PathType Container)) {
        throw (New-ReleaseException 'BUNDLE_NOT_FOUND' "Bundle path not found: $root")
    }
    if (Test-Path -LiteralPath (Join-Path $root $script:ReleaseManifestName) -PathType Leaf) { return $root }
    $directories = @(Get-ChildItem -LiteralPath $root -Directory -Force)
    if ($directories.Count -eq 1 -and (Test-Path -LiteralPath (Join-Path $directories[0].FullName $script:ReleaseManifestName) -PathType Leaf)) {
        return $directories[0].FullName
    }
    throw (New-ReleaseException 'BUNDLE_MANIFEST_MISSING' "No $($script:ReleaseManifestName) found in bundle root '$root'.")
}

function Assert-ReleaseZipSafe {
    param([Parameter(Mandatory = $true)][string]$ZipPath)
    if (!(Test-Path -LiteralPath $ZipPath -PathType Leaf)) {
        throw (New-ReleaseException 'PACKAGE_NOT_FOUND' "Bundle archive not found: $ZipPath")
    }
    $archive = $null
    try {
        $archive = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
        foreach ($entry in $archive.Entries) {
            $name = $entry.FullName.Replace('\', '/')
            if ($name.StartsWith('/') -or $name -match '^[A-Za-z]:') {
                throw (New-ReleaseException 'ARCHIVE_ENTRY_INVALID' "Archive entry has an absolute path: $($entry.FullName)")
            }
            $segments = $name.Split('/')
            if ($segments -contains '..') {
                throw (New-ReleaseException 'ARCHIVE_ENTRY_INVALID' "Archive entry escapes the target directory: $($entry.FullName)")
            }
        }
    }
    finally {
        if ($archive) { $archive.Dispose() }
    }
}

function Resolve-ReleaseBundleInput {
    param([Parameter(Mandatory = $true)][string]$BundlePath, [Parameter(Mandatory = $true)][string]$WorkRoot)
    $resolved = Resolve-ReleaseFullPath $BundlePath
    if (!(Test-Path -LiteralPath $resolved)) {
        throw (New-ReleaseException 'BUNDLE_NOT_FOUND' "Bundle path not found: $resolved")
    }
    if (Test-Path -LiteralPath $resolved -PathType Leaf) {
        if ([System.IO.Path]::GetExtension($resolved) -ne '.zip') {
            throw (New-ReleaseException 'BUNDLE_TYPE_UNSUPPORTED' "Bundle file must be a .zip archive: $resolved")
        }
        $extractRoot = Join-Path $WorkRoot ('extract-' + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force -Path $extractRoot | Out-Null
        Assert-ReleaseZipSafe $resolved
        Expand-Archive -LiteralPath $resolved -DestinationPath $extractRoot -Force
        return [pscustomobject]@{ Root = (Find-ReleaseBundleRoot $extractRoot); SourcePath = $resolved; SourceKind = 'zip'; ExtractRoot = $extractRoot }
    }
    return [pscustomobject]@{ Root = (Find-ReleaseBundleRoot $resolved); SourcePath = $resolved; SourceKind = 'directory'; ExtractRoot = $null }
}

function Copy-ReleaseDirectoryTree {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination,
        [string[]]$ExcludeNames = @()
    )
    $sourceRoot = Get-ReleaseNormalizedPath $Source
    if (!(Test-Path -LiteralPath $sourceRoot -PathType Container)) {
        throw (New-ReleaseException 'SOURCE_DIRECTORY_MISSING' "Source directory not found: $sourceRoot")
    }
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    $copied = 0
    foreach ($file in [System.IO.Directory]::EnumerateFiles($sourceRoot, '*', [System.IO.SearchOption]::AllDirectories)) {
        $relative = [System.IO.Path]::GetRelativePath($sourceRoot, $file)
        $segments = $relative.Split([System.IO.Path]::DirectorySeparatorChar)
        $excluded = $false
        foreach ($segment in $segments) {
            if ($ExcludeNames -contains $segment) { $excluded = $true; break }
        }
        if ($excluded) { continue }
        $target = Join-Path $Destination $relative
        $targetDirectory = Split-Path -Parent $target
        if ($targetDirectory) { New-Item -ItemType Directory -Force -Path $targetDirectory | Out-Null }
        Copy-Item -LiteralPath $file -Destination $target -Force
        $copied++
    }
    return $copied
}

function Copy-ReleaseBundleTree {
    param([Parameter(Mandatory = $true)][string]$SourceRoot, [Parameter(Mandatory = $true)][string]$DestinationRoot)
    $files = Get-ReleaseBundleFiles -BundleRoot $SourceRoot -ExcludeRelative @()
    New-Item -ItemType Directory -Force -Path $DestinationRoot | Out-Null
    foreach ($file in $files) {
        $target = Join-Path $DestinationRoot ($file.RelativePath.Replace('/', '\'))
        $targetDirectory = Split-Path -Parent $target
        if ($targetDirectory) { New-Item -ItemType Directory -Force -Path $targetDirectory | Out-Null }
        Copy-Item -LiteralPath $file.FullPath -Destination $target -Force
    }
    return $files.Count
}

function Remove-ReleaseTree {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Root,
        [string]$Code = 'DELETE_REFUSED'
    )
    $fullPath = Get-ReleaseNormalizedPath $Path
    $fullRoot = Get-ReleaseNormalizedPath $Root
    if ($fullPath.Equals($fullRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw (New-ReleaseException $Code "Refusing to delete the root directory '$fullRoot'.")
    }
    Assert-ReleasePathWithin -Path $fullPath -Root $fullRoot -Code $Code
    if (!(Test-Path -LiteralPath $fullPath)) { return $false }
    $item = Get-Item -LiteralPath $fullPath -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        if ($item.PSIsContainer) { [System.IO.Directory]::Delete($fullPath) } else { [System.IO.File]::Delete($fullPath) }
        return $true
    }
    Remove-Item -LiteralPath $fullPath -Recurse -Force
    return $true
}

function Read-ReleaseState {
    param([Parameter(Mandatory = $true)][string]$InstallRoot, [switch]$AllowMissing)
    $path = Join-Path (Get-ReleaseNormalizedPath $InstallRoot) $script:ReleaseStateRelative
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
        if ($AllowMissing) { return $null }
        throw (New-ReleaseException 'STATE_NOT_FOUND' "Install state not found: $path")
    }
    return Read-ReleaseJson $path
}

function Write-ReleaseState {
    param([Parameter(Mandatory = $true)][string]$InstallRoot, [Parameter(Mandatory = $true)]$State)
    $path = Join-Path (Get-ReleaseNormalizedPath $InstallRoot) $script:ReleaseStateRelative
    Write-ReleaseJsonAtomic -Path $path -Value $State
    return $path
}

function Get-ReleaseDataRoot {
    param([Parameter(Mandatory = $true)][string]$InstallRoot)
    return (Join-Path (Get-ReleaseNormalizedPath $InstallRoot) 'local')
}

function Set-ReleaseCurrentPointer {
    param([Parameter(Mandatory = $true)][string]$InstallRoot, [Parameter(Mandatory = $true)][string]$Version, [switch]$Quiet)
    $appRoot = Join-Path (Get-ReleaseNormalizedPath $InstallRoot) 'app'
    $target = Join-Path $appRoot $Version
    if (!(Test-Path -LiteralPath $target -PathType Container)) {
        throw (New-ReleaseException 'VERSION_DIRECTORY_MISSING' "Installed version directory not found: $target")
    }
    $pointer = Join-Path $appRoot 'current'
    try {
        if (Test-Path -LiteralPath $pointer) {
            $item = Get-Item -LiteralPath $pointer -Force
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) {
                throw (New-ReleaseException 'CURRENT_POINTER_INVALID' "Existing current pointer is not a junction: $pointer")
            }
            [System.IO.Directory]::Delete($pointer)
        }
        New-Item -ItemType Junction -Path $pointer -Target $target | Out-Null
        return $pointer
    }
    catch {
        if (!$Quiet) { Write-ReleaseWarn "Could not create the current junction at '$pointer': $($_.Exception.Message)" }
        return $null
    }
}

function Remove-ReleaseCurrentPointer {
    param([Parameter(Mandatory = $true)][string]$InstallRoot)
    $pointer = Join-Path (Get-ReleaseNormalizedPath $InstallRoot) 'app/current'
    if (!(Test-Path -LiteralPath $pointer)) { return $false }
    $item = Get-Item -LiteralPath $pointer -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        [System.IO.Directory]::Delete($pointer)
        return $true
    }
    Remove-Item -LiteralPath $pointer -Recurse -Force
    return $true
}

function Get-ReleasePwshPath {
    if ($PSVersionTable.PSEdition -eq 'Core' -and $PSHOME) {
        $candidate = Join-Path $PSHOME 'pwsh.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    $command = Get-Command pwsh.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    throw (New-ReleaseException 'PWSH_MISSING' 'Could not locate pwsh.exe.')
}

function Get-ReleaseStartMenuPaths {
    param([string]$StartMenuRoot = '')
    $root = if ($StartMenuRoot) { Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $StartMenuRoot) } else { [Environment]::GetFolderPath('StartMenu') }
    $programs = Join-Path $root 'Programs'
    return [pscustomobject]@{ Root = $root; Programs = $programs; Shortcut = (Join-Path $programs 'MusicRecognition.lnk') }
}

function Get-ReleaseUninstallRegistryRoot {
    param([string]$UninstallRegistryRoot = '')
    $root = if ($UninstallRegistryRoot) { $UninstallRegistryRoot.TrimEnd('\') } else { 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall' }
    if ($root -notmatch '^(?i)HKCU:\\Software\\' -and $root -notmatch '^(?i)HKEY_CURRENT_USER\\Software\\') {
        throw (New-ReleaseException 'REGISTRY_ROOT_INVALID' "Uninstall registry root must live under HKCU\Software: $root")
    }
    return $root
}

function Get-ReleaseUninstallRegistryKey {
    param([string]$UninstallRegistryRoot = '')
    return (Join-Path (Get-ReleaseUninstallRegistryRoot $UninstallRegistryRoot) $script:ReleaseRegistryKeyName)
}

function Set-ReleaseShortcut {
    param([Parameter(Mandatory = $true)][string]$InstallRoot, [string]$StartMenuRoot = '')
    $paths = Get-ReleaseStartMenuPaths $StartMenuRoot
    New-Item -ItemType Directory -Force -Path $paths.Programs | Out-Null
    $launcher = Join-Path (Get-ReleaseNormalizedPath $InstallRoot) 'bin/launcher.ps1'
    if (!(Test-Path -LiteralPath $launcher -PathType Leaf)) {
        throw (New-ReleaseException 'LAUNCHER_MISSING' "Launcher not found: $launcher")
    }
    $pwsh = Get-ReleasePwshPath
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($paths.Shortcut)
    $shortcut.TargetPath = $pwsh
    $shortcut.Arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $launcher + '"'
    $shortcut.WorkingDirectory = Get-ReleaseNormalizedPath $InstallRoot
    $shortcut.IconLocation = $pwsh + ',0'
    $shortcut.Description = 'MusicRecognition local workspace'
    $shortcut.Save()
    return $paths.Shortcut
}

function Remove-ReleaseShortcut {
    param([string]$StartMenuRoot = '')
    $paths = Get-ReleaseStartMenuPaths $StartMenuRoot
    if (!(Test-Path -LiteralPath $paths.Shortcut -PathType Leaf)) { return $false }
    if ([System.IO.Path]::GetFileName($paths.Shortcut) -ne 'MusicRecognition.lnk') {
        throw (New-ReleaseException 'SHORTCUT_PATH_INVALID' "Refusing to remove unexpected shortcut path: $($paths.Shortcut)")
    }
    Remove-Item -LiteralPath $paths.Shortcut -Force
    return $true
}

function Set-ReleaseUninstallEntry {
    param(
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [Parameter(Mandatory = $true)][string]$Version,
        [long]$EstimatedSizeBytes = 0,
        [string]$StartMenuRoot = '',
        [string]$UninstallRegistryRoot = '',
        [string]$DisplayIcon = ''
    )
    $root = Get-ReleaseUninstallRegistryRoot $UninstallRegistryRoot
    $key = Get-ReleaseUninstallRegistryKey $UninstallRegistryRoot
    $installRootPath = Get-ReleaseNormalizedPath $InstallRoot
    $uninstallScript = Join-Path $installRootPath 'bin/uninstall-local.ps1'
    if (!(Test-Path -LiteralPath $uninstallScript -PathType Leaf)) {
        throw (New-ReleaseException 'UNINSTALL_SCRIPT_MISSING' "Uninstall script not found: $uninstallScript")
    }
    $pwsh = Get-ReleasePwshPath
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $uninstallScript + '"'), '-InstallRoot', ('"' + $installRootPath + '"'))
    if ($UninstallRegistryRoot) {
        $arguments += '-UninstallRegistryRoot'
        $arguments += ('"' + (Get-ReleaseUninstallRegistryRoot $UninstallRegistryRoot) + '"')
    }
    if ($StartMenuRoot) {
        $arguments += '-StartMenuRoot'
        $arguments += ('"' + (Get-ReleaseStartMenuPaths $StartMenuRoot).Root + '"')
    }
    $uninstallString = '"' + $pwsh + '" ' + ($arguments -join ' ')
    $quietString = $uninstallString + ' -Quiet'
    New-Item -Path $root -Force | Out-Null
    New-Item -Path $key -Force | Out-Null
    Set-ItemProperty -Path $key -Name 'DisplayName' -Value 'MusicRecognition'
    Set-ItemProperty -Path $key -Name 'DisplayVersion' -Value $Version
    Set-ItemProperty -Path $key -Name 'Publisher' -Value 'MusicRecognition local distribution'
    Set-ItemProperty -Path $key -Name 'InstallLocation' -Value $installRootPath
    $iconValue = if ($DisplayIcon) { $DisplayIcon } else { $pwsh + ',0' }
    Set-ItemProperty -Path $key -Name 'DisplayIcon' -Value $iconValue
    Set-ItemProperty -Path $key -Name 'UninstallString' -Value $uninstallString
    Set-ItemProperty -Path $key -Name 'QuietUninstallString' -Value $quietString
    Set-ItemProperty -Path $key -Name 'NoModify' -Value 1 -Type DWord
    Set-ItemProperty -Path $key -Name 'NoRepair' -Value 1 -Type DWord
    if ($EstimatedSizeBytes -gt 0) {
        $sizeKb = [int][Math]::Min([int]::MaxValue, [Math]::Ceiling($EstimatedSizeBytes / 1KB))
        Set-ItemProperty -Path $key -Name 'EstimatedSize' -Value $sizeKb -Type DWord
    }
    return $key
}

function Remove-ReleaseUninstallEntry {
    param([string]$UninstallRegistryRoot = '')
    $key = Get-ReleaseUninstallRegistryKey $UninstallRegistryRoot
    if (!(Test-Path -Path $key)) { return $false }
    $displayName = (Get-ItemProperty -Path $key -Name 'DisplayName' -ErrorAction SilentlyContinue).DisplayName
    if ($displayName -and $displayName -ne $script:ReleaseProduct) {
        throw (New-ReleaseException 'UNINSTALL_KEY_INVALID' "Refusing to remove registry key '$key' with unexpected DisplayName '$displayName'.")
    }
    Remove-Item -Path $key -Recurse -Force
    return $true
}

function Set-ReleaseRegistration {
    param(
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [Parameter(Mandatory = $true)][string]$Version,
        [long]$EstimatedSizeBytes = 0,
        [string]$StartMenuRoot = '',
        [string]$UninstallRegistryRoot = '',
        [string]$DisplayIcon = '',
        [switch]$NoShortcut,
        [switch]$NoUninstallEntry
    )
    $result = [ordered]@{ shortcut = $null; uninstallKey = $null }
    if (!$NoShortcut) {
        $result['shortcut'] = Set-ReleaseShortcut -InstallRoot $InstallRoot -StartMenuRoot $StartMenuRoot
    }
    if (!$NoUninstallEntry) {
        $result['uninstallKey'] = Set-ReleaseUninstallEntry -InstallRoot $InstallRoot -Version $Version -EstimatedSizeBytes $EstimatedSizeBytes -StartMenuRoot $StartMenuRoot -UninstallRegistryRoot $UninstallRegistryRoot -DisplayIcon $DisplayIcon
    }
    return [pscustomobject]$result
}

function Get-ReleaseAuthenticodeStatus {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return 'Missing' }
    try {
        return [string](Get-AuthenticodeSignature -LiteralPath $Path).Status
    }
    catch {
        return 'Unknown'
    }
}

function Assert-ReleaseSignature {
    param([Parameter(Mandatory = $true)]$Manifest, [Parameter(Mandatory = $true)][string]$BundleRoot)
    $signing = Get-ReleaseJsonProperty -Object $Manifest -Name 'signing'
    $status = [string](Get-ReleaseJsonProperty -Object $signing -Name 'status' -Default '')
    if ($status -ne 'signed') {
        throw (New-ReleaseException 'SIGNATURE_REQUIRED' "This bundle is unsigned (signing.status='$status'); refusing install because -RequireSignature was requested.")
    }
    $signedFiles = @(Get-ReleaseJsonProperty -Object $signing -Name 'files' -Default @())
    if ($signedFiles.Count -eq 0) {
        throw (New-ReleaseException 'SIGNATURE_REQUIRED' 'The bundle manifest lists no signed files.')
    }
    foreach ($entry in $signedFiles) {
        $relative = [string](Get-ReleaseJsonProperty -Object $entry -Name 'path' -Default '')
        if (!$relative) { continue }
        $file = Join-Path $BundleRoot ($relative.Replace('/', '\'))
        $authenticode = Get-ReleaseAuthenticodeStatus $file
        if ($authenticode -ne 'Valid') {
            throw (New-ReleaseException 'SIGNATURE_INVALID' "Authenticode status for '$relative' is '$authenticode', expected 'Valid'.")
        }
    }
}

function Read-ReleaseManifest {
    param([Parameter(Mandatory = $true)][string]$Path)
    $manifest = Read-ReleaseJson $Path
    if ([int](Get-ReleaseJsonProperty -Object $manifest -Name 'schemaVersion' -Default 0) -ne $script:ReleaseSchemaVersion) {
        throw (New-ReleaseException 'RELEASE_MANIFEST_INVALID' "Unsupported release manifest schemaVersion in '$Path'.")
    }
    if ([string](Get-ReleaseJsonProperty -Object $manifest -Name 'product' -Default '') -ne $script:ReleaseProduct) {
        throw (New-ReleaseException 'RELEASE_MANIFEST_INVALID' "Release manifest '$Path' is not a $($script:ReleaseProduct) manifest.")
    }
    if ([string](Get-ReleaseJsonProperty -Object $manifest -Name 'platform' -Default '') -ne $script:ReleasePlatform) {
        throw (New-ReleaseException 'RELEASE_MANIFEST_INVALID' "Release manifest '$Path' is not for $($script:ReleasePlatform).")
    }
    $version = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'version' -Default '')
    Assert-ReleaseVersion $version 'release manifest version'
    $minVersion = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'minVersion' -Default '0.0.0')
    Assert-ReleaseVersion $minVersion 'release manifest minVersion'
    $sha256 = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'sha256' -Default '')
    $size = [long](Get-ReleaseJsonProperty -Object $manifest -Name 'size' -Default 0)
    if ($sha256) { $sha256 = Assert-ReleaseSha256 $sha256 }
    if ($size -lt 1) {
        throw (New-ReleaseException 'RELEASE_MANIFEST_INVALID' "Release manifest '$Path' must include a positive package size.")
    }
    if (!$sha256) {
        throw (New-ReleaseException 'RELEASE_MANIFEST_INVALID' "Release manifest '$Path' must include the package sha256.")
    }
    $url = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'url' -Default '')
    $mirrors = @()
    foreach ($mirror in @(Get-ReleaseJsonProperty -Object $manifest -Name 'mirrors' -Default @())) {
        if ($null -ne $mirror -and ![string]::IsNullOrWhiteSpace([string]$mirror)) { $mirrors += [string]$mirror }
    }
    $fileName = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'fileName' -Default '')
    if (!$fileName) { $fileName = "MusicRecognition-$version-win-x64.zip" }
    $notes = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'notes' -Default '')
    $engine = Get-ReleaseJsonProperty -Object $manifest -Name 'engine'
    $signing = Get-ReleaseJsonProperty -Object $manifest -Name 'signing'
    return [pscustomobject]@{
        Raw = $manifest
        Path = (Resolve-ReleaseFullPath $Path)
        Version = $version
        MinVersion = $minVersion
        Url = $url
        Mirrors = $mirrors
        Sha256 = $sha256
        Size = $size
        FileName = $fileName
        Notes = $notes
        Engine = $engine
        Signing = $signing
    }
}

function Invoke-ReleaseHealthCheck {
    param(
        [Parameter(Mandatory = $true)][string]$BundleRoot,
        [string]$HealthCheckCommand = '',
        [switch]$SkipHealthCheck
    )
    if ($SkipHealthCheck) {
        return [pscustomobject]@{ Ok = $true; Mode = 'skipped'; ExitCode = 0; Command = ''; Output = '' }
    }
    $pwsh = Get-ReleasePwshPath
    $bundleRootPath = Get-ReleaseNormalizedPath $BundleRoot
    if ($HealthCheckCommand) {
        $expanded = $HealthCheckCommand.Replace('%BUNDLE_ROOT%', $bundleRootPath)
        $output = & $pwsh -NoProfile -NonInteractive -Command $expanded 2>&1 | Out-String
        $code = $LASTEXITCODE
        return [pscustomobject]@{ Ok = ($code -eq 0); Mode = 'command'; ExitCode = $code; Command = $expanded; Output = $output.Trim() }
    }
    $startScript = Join-Path $bundleRootPath 'scripts/local/start-local.ps1'
    if (Test-Path -LiteralPath $startScript -PathType Leaf) {
        $output = & $pwsh -NoProfile -NonInteractive -File $startScript -ValidateOnly -SkipRuntimeCheck -SkipCommandCheck 2>&1 | Out-String
        $code = $LASTEXITCODE
        return [pscustomobject]@{ Ok = ($code -eq 0); Mode = 'validate-only'; ExitCode = $code; Command = $startScript; Output = $output.Trim() }
    }
    $required = @(
        'app/api/MusicRecognition.Api.dll',
        'app/worker/MusicRecognition.Worker.dll',
        'app/agent/MusicRecognition.Agent.dll',
        'app/web/server/index.mjs'
    )
    $missing = @()
    foreach ($relative in $required) {
        if (!(Test-Path -LiteralPath (Join-Path $bundleRootPath $relative) -PathType Leaf)) { $missing += $relative }
    }
    return [pscustomobject]@{ Ok = ($missing.Count -eq 0); Mode = 'entrypoints'; ExitCode = if ($missing.Count -eq 0) { 0 } else { 1 }; Command = ''; Output = if ($missing.Count -eq 0) { '' } else { 'Missing entrypoints: ' + ($missing -join ', ') } }
}

function Assert-ReleaseBundleManifest {
    param(
        [Parameter(Mandatory = $true)][string]$BundleRoot,
        [string]$ManifestName = $script:ReleaseManifestName
    )
    $root = Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $BundleRoot)
    $manifestPath = Join-Path $root $ManifestName
    if (!(Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_MISSING' "Bundle manifest not found: $manifestPath")
    }
    $manifest = Read-ReleaseJson $manifestPath
    $schemaVersion = [int](Get-ReleaseJsonProperty -Object $manifest -Name 'schemaVersion' -Default 0)
    if ($schemaVersion -ne $script:ReleaseSchemaVersion) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Unsupported bundle manifest schemaVersion $schemaVersion in '$manifestPath'.")
    }
    if ([string](Get-ReleaseJsonProperty -Object $manifest -Name 'product' -Default '') -ne $script:ReleaseProduct) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest '$manifestPath' is not a $($script:ReleaseProduct) manifest.")
    }
    if ([string](Get-ReleaseJsonProperty -Object $manifest -Name 'platform' -Default '') -ne $script:ReleasePlatform) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest '$manifestPath' is not for $($script:ReleasePlatform).")
    }
    $version = [string](Get-ReleaseJsonProperty -Object $manifest -Name 'version' -Default '')
    Assert-ReleaseVersion $version 'bundle manifest version'
    $declaredFiles = @(Get-ReleaseJsonProperty -Object $manifest -Name 'files' -Default @())
    if ($declaredFiles.Count -eq 0) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest lists no files: $manifestPath")
    }
    $diskFiles = @(Get-ReleaseBundleFiles -BundleRoot $root -ExcludeRelative @($ManifestName))
    $diskMap = @{}
    foreach ($diskFile in $diskFiles) { $diskMap[$diskFile.RelativePath] = $diskFile }
    $seen = @{}
    $verified = [System.Collections.Generic.List[object]]::new()
    $totalBytes = 0L
    foreach ($entry in $declaredFiles) {
        $relative = [string](Get-ReleaseJsonProperty -Object $entry -Name 'path' -Default '')
        if (!$relative) {
            throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest contains an empty file path: $manifestPath")
        }
        $normalized = $relative.Replace('\', '/')
        $segments = $normalized.Split('/')
        if ($normalized.StartsWith('/') -or $normalized -match '^[A-Za-z]:' -or ($segments -contains '..') -or ($segments -contains '.')) {
            throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest contains an unsafe file path '$relative'.")
        }
        if ($seen.ContainsKey($normalized)) {
            throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest lists the same file more than once: $normalized")
        }
        $seen[$normalized] = $true
        if (!$diskMap.ContainsKey($normalized)) {
            throw (New-ReleaseException 'BUNDLE_FILE_MISSING' "File listed in the bundle manifest is missing: $normalized")
        }
        $diskFile = $diskMap[$normalized]
        $declaredSize = [long](Get-ReleaseJsonProperty -Object $entry -Name 'size' -Default -1)
        if ($declaredSize -ne $diskFile.Size) {
            throw (New-ReleaseException 'BUNDLE_FILE_SIZE_MISMATCH' "Size mismatch for '$normalized': manifest $declaredSize, actual $($diskFile.Size).")
        }
        $declaredSha = Assert-ReleaseSha256 ([string](Get-ReleaseJsonProperty -Object $entry -Name 'sha256' -Default ''))
        $actualSha = Get-ReleaseSha256 $diskFile.FullPath
        if ($actualSha -ne $declaredSha) {
            throw (New-ReleaseException 'BUNDLE_FILE_HASH_MISMATCH' "SHA256 mismatch for '$normalized': manifest $declaredSha, actual $actualSha. The bundle is corrupt or tampered with.")
        }
        $totalBytes += $diskFile.Size
        $verified.Add([pscustomobject]@{ RelativePath = $normalized; Size = $diskFile.Size; Sha256 = $actualSha })
    }
    $extras = [System.Collections.Generic.List[string]]::new()
    foreach ($key in $diskMap.Keys) {
        if (!$seen.ContainsKey($key)) { $extras.Add([string]$key) }
    }
    if ($extras.Count -gt 0) {
        $sample = (($extras | Sort-Object | Select-Object -First 5) -join ', ')
        throw (New-ReleaseException 'BUNDLE_EXTRA_FILE' "Bundle contains files that the manifest does not list: $sample")
    }
    $declaredFileCount = [int](Get-ReleaseJsonProperty -Object $manifest -Name 'fileCount' -Default 0)
    if ($declaredFileCount -gt 0 -and $declaredFileCount -ne $verified.Count) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest fileCount $declaredFileCount does not match the $($verified.Count) verified files.")
    }
    $declaredTotalBytes = [long](Get-ReleaseJsonProperty -Object $manifest -Name 'totalBytes' -Default 0)
    if ($declaredTotalBytes -gt 0 -and $declaredTotalBytes -ne $totalBytes) {
        throw (New-ReleaseException 'BUNDLE_MANIFEST_INVALID' "Bundle manifest totalBytes $declaredTotalBytes does not match the $totalBytes verified bytes.")
    }
    $signing = Get-ReleaseJsonProperty -Object $manifest -Name 'signing'
    $runtime = Get-ReleaseJsonProperty -Object $manifest -Name 'runtime'
    return [pscustomobject]@{
        Root = $root
        Path = $manifestPath
        Version = $version
        FileCount = $verified.Count
        TotalBytes = $totalBytes
        Files = @($verified)
        Signing = $signing
        Runtime = $runtime
        Raw = $manifest
    }
}

function Get-ReleaseDirectoryStats {
    param([Parameter(Mandatory = $true)][string]$Path)
    $root = Get-ReleaseNormalizedPath $Path
    $count = 0
    $bytes = 0L
    if (!(Test-Path -LiteralPath $root -PathType Container)) {
        return [pscustomobject]@{ FileCount = 0; TotalBytes = 0 }
    }
    foreach ($file in [System.IO.Directory]::EnumerateFiles($root, '*', [System.IO.SearchOption]::AllDirectories)) {
        $count++
        $bytes += ([System.IO.FileInfo]::new($file)).Length
    }
    return [pscustomobject]@{ FileCount = $count; TotalBytes = $bytes }
}

function Get-ReleaseGitInfo {
    param([Parameter(Mandatory = $true)][string]$RepositoryRoot)
    $info = [ordered]@{ commit = $null; branch = $null; dirty = $null }
    if (!(Get-Command git -ErrorAction SilentlyContinue)) { return [pscustomobject]$info }
    try {
        $commit = (& git -C $RepositoryRoot rev-parse HEAD 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $commit) { $info['commit'] = $commit }
        $branch = (& git -C $RepositoryRoot rev-parse --abbrev-ref HEAD 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $branch) { $info['branch'] = $branch }
        $status = (& git -C $RepositoryRoot status --porcelain 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0) { $info['dirty'] = ($status.Length -gt 0) }
    }
    catch { }
    return [pscustomobject]$info
}
