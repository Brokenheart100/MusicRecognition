#requires -Version 7.0
<#
.SYNOPSIS
  Shared path layout for the MusicRecognition development, bundle and installed entry points.
.DESCRIPTION
  Pure resolution helpers: expand and normalize paths, compose the installation,
  repository and runtime layouts, and validate an installed version. Functions do
  not create directories and do not guess whether a checkout or an installation
  is in use; each entry point decides its own root.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function New-LayoutException {
    param(
        [Parameter(Mandatory = $true)][string]$Code,
        [Parameter(Mandatory = $true)][string]$Message
    )
    $exception = [System.InvalidOperationException]::new($Message)
    $exception.Data['Code'] = $Code
    return $exception
}

function Get-LayoutErrorCode {
    param([Parameter(Mandatory = $true)]$ErrorRecord)
    if ($ErrorRecord.Exception -and $ErrorRecord.Exception.Data -and $ErrorRecord.Exception.Data.Contains('Code')) {
        return [string]$ErrorRecord.Exception.Data['Code']
    }
    return 'LAYOUT_UNEXPECTED_ERROR'
}

function Get-LayoutPathComparison {
    if ($IsWindows) { return [System.StringComparison]::OrdinalIgnoreCase }
    return [System.StringComparison]::Ordinal
}

function Get-LayoutDefaultInstallRoot {
    $localAppData = [Environment]::GetFolderPath('LocalApplicationData')
    if ([string]::IsNullOrWhiteSpace($localAppData)) {
        throw (New-LayoutException 'LAYOUT_INSTALL_ROOT_UNKNOWN' 'Could not resolve the per-user LOCALAPPDATA directory. Pass an explicit install root.')
    }
    return (Get-LayoutNormalizedPath (Join-Path $localAppData 'MusicRecognition'))
}

function Get-LayoutDefaultRuntimeRoot {
    return (Join-Path (Get-LayoutDefaultInstallRoot) 'runtime')
}

function Get-LayoutDefaultDataRoot {
    return (Join-Path (Get-LayoutDefaultInstallRoot) 'local')
}

function Resolve-LayoutPath {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [string]$BaseDirectory = ''
    )
    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw (New-LayoutException 'LAYOUT_PATH_EMPTY' 'A required path is empty.')
    }
    $expanded = [Environment]::ExpandEnvironmentVariables($Path.Trim())
    if (![System.IO.Path]::IsPathRooted($expanded)) {
        if ([string]::IsNullOrWhiteSpace($BaseDirectory)) {
            throw (New-LayoutException 'LAYOUT_PATH_RELATIVE' "Relative path '$Path' requires an absolute base directory.")
        }
        $expanded = Join-Path $BaseDirectory $expanded
    }
    return [System.IO.Path]::GetFullPath($expanded)
}

function Get-LayoutNormalizedPath {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [string]$BaseDirectory = ''
    )
    $full = (Resolve-LayoutPath -Path $Path -BaseDirectory $BaseDirectory).Replace('/', '\')
    if ($full.Length -gt 1 -and $full.EndsWith('\')) {
        $root = [System.IO.Path]::GetPathRoot($full)
        if (!$root -or $full.Length -gt $root.Length) {
            while ($full.Length -gt 1 -and $full.EndsWith('\')) {
                $full = $full.Substring(0, $full.Length - 1)
            }
        }
    }
    return $full
}

function Get-LayoutAbsolutePath {
    param([Parameter(Mandatory = $true)][string]$Path)
    $expanded = [Environment]::ExpandEnvironmentVariables($Path.Trim())
    if (![System.IO.Path]::IsPathRooted($expanded)) {
        throw (New-LayoutException 'LAYOUT_PATH_NOT_ABSOLUTE' "Expected an absolute path, received '$Path'.")
    }
    return (Get-LayoutNormalizedPath $expanded)
}

function Test-LayoutFileSystemRoot {
    param([Parameter(Mandatory = $true)][string]$Path)
    $full = Get-LayoutNormalizedPath $Path
    $root = [System.IO.Path]::GetPathRoot($full)
    if (!$root) { return $false }
    return $full.Equals($root, (Get-LayoutPathComparison))
}

function Test-LayoutPathWithin {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Root
    )
    $fullPath = Get-LayoutNormalizedPath $Path
    $fullRoot = Get-LayoutNormalizedPath $Root
    $comparison = Get-LayoutPathComparison
    if ($fullPath.Equals($fullRoot, $comparison)) { return $true }
    $prefix = $fullRoot
    if (!$prefix.EndsWith('\')) { $prefix = $prefix + '\' }
    return $fullPath.StartsWith($prefix, $comparison)
}

function Assert-LayoutPathWithin {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Root,
        [string]$Code = 'LAYOUT_PATH_OUTSIDE_ROOT'
    )
    if (!(Test-LayoutPathWithin -Path $Path -Root $Root)) {
        throw (New-LayoutException $Code "Refusing to operate on '$Path' because it is outside '$Root'.")
    }
}

function Assert-LayoutVersion {
    param([Parameter(Mandatory = $true)][string]$Version, [string]$Label = 'version')
    if ($Version -notmatch '^\d+\.\d+\.\d+$') {
        throw (New-LayoutException 'LAYOUT_VERSION_INVALID' "Invalid $Label '$Version'. Expected three numeric components such as 0.1.0.")
    }
    return $Version
}

function Get-LayoutInstallation {
    param(
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [string]$Version = ''
    )
    $root = Get-LayoutAbsolutePath $InstallRoot
    if (Test-LayoutFileSystemRoot $root) {
        throw (New-LayoutException 'LAYOUT_INSTALL_ROOT_INVALID' "Refusing to use the filesystem root as an install root: $root")
    }
    $appRoot = Join-Path $root 'app'
    $versionRoot = ''
    if ($Version) {
        $null = Assert-LayoutVersion -Version $Version -Label 'installed version'
        $versionRoot = Join-Path $appRoot $Version
    }
    return [pscustomobject]@{
        InstallRoot = $root
        AppRoot = $appRoot
        Version = $Version
        VersionRoot = $versionRoot
        CurrentPointer = Join-Path $appRoot 'current'
        StatePath = Join-Path $appRoot 'state.json'
        DataRoot = Join-Path $root 'local'
        BinRoot = Join-Path $root 'bin'
        LauncherPath = Join-Path (Join-Path $root 'bin') 'launcher.ps1'
    }
}

function Get-LayoutRepository {
    param([Parameter(Mandatory = $true)][string]$RepositoryRoot)
    $root = Get-LayoutAbsolutePath $RepositoryRoot
    $scriptsRoot = Join-Path $root 'scripts'
    return [pscustomobject]@{
        Root = $root
        ScriptsRoot = $scriptsRoot
        RuntimeScriptsRoot = Join-Path $scriptsRoot 'runtime'
        ToolsRoot = Join-Path $root '.tools'
        SetupScriptPath = Join-Path (Join-Path $scriptsRoot 'setup') 'bootstrap-local-runtime.ps1'
        LayoutLibraryPath = Join-Path (Join-Path $scriptsRoot 'lib') 'layout.ps1'
    }
}

function Get-LayoutRuntime {
    param([string]$RuntimeRoot = '')
    if ([string]::IsNullOrWhiteSpace($RuntimeRoot)) {
        $RuntimeRoot = Get-LayoutDefaultRuntimeRoot
    }
    $root = Get-LayoutAbsolutePath $RuntimeRoot
    $executableSuffix = if ($IsWindows) { '.exe' } else { '' }
    return [pscustomobject]@{
        RuntimeRoot = $root
        ManifestPath = Join-Path $root 'runtime.json'
        EngineRoot = Join-Path (Join-Path $root 'engines') 'audiveris'
        AdapterClasses = Join-Path (Join-Path $root 'adapter') 'classes'
        Python = Join-Path (Join-Path (Join-Path $root 'python') $(if ($IsWindows) { 'Scripts' } else { 'bin' })) ('python' + $executableSuffix)
        Pdftoppm = Join-Path (Join-Path (Join-Path $root 'poppler') 'bin') ('pdftoppm' + $executableSuffix)
        Font = Join-Path (Join-Path $root 'fonts') 'seguisym.ttf'
    }
}

function Get-LayoutJsonProperty {
    param($Object, [Parameter(Mandatory = $true)][string]$Name, $Default = $null)
    if ($null -eq $Object) { return $Default }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return $Default }
    if ($null -eq $property.Value) { return $Default }
    return $property.Value
}

function Test-LayoutDataRootWritable {
    param([Parameter(Mandatory = $true)][string]$DataRoot)
    $probe = $null
    try {
        New-Item -ItemType Directory -Force -Path $DataRoot -ErrorAction Stop | Out-Null
        $probe = Join-Path $DataRoot ('.layout-write-test-' + [Guid]::NewGuid().ToString('N'))
        [System.IO.File]::WriteAllText($probe, '')
        return $true
    }
    catch {
        return $false
    }
    finally {
        if ($probe -and (Test-Path -LiteralPath $probe)) {
            Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
        }
    }
}

function Assert-LayoutRuntimeManifest {
    param([Parameter(Mandatory = $true)][string]$RuntimeRoot)
    $layout = Get-LayoutRuntime -RuntimeRoot $RuntimeRoot
    if (!(Test-Path -LiteralPath $layout.ManifestPath -PathType Leaf)) {
        throw (New-LayoutException 'LAYOUT_RUNTIME_MISSING' "Runtime manifest not found: $($layout.ManifestPath)")
    }
    try {
        $runtime = Get-Content -LiteralPath $layout.ManifestPath -Raw | ConvertFrom-Json -Depth 32
    }
    catch {
        throw (New-LayoutException 'LAYOUT_RUNTIME_INVALID' "Cannot parse runtime manifest '$($layout.ManifestPath)': $($_.Exception.Message)")
    }
    if ([string](Get-LayoutJsonProperty -Object $runtime -Name 'status' -Default '') -ne 'ready') {
        throw (New-LayoutException 'LAYOUT_RUNTIME_INVALID' "Runtime manifest status is not ready: $($layout.ManifestPath)")
    }
    $engine = Get-LayoutJsonProperty -Object $runtime -Name 'engine'
    $adapter = Get-LayoutJsonProperty -Object $runtime -Name 'adapter'
    $python = Get-LayoutJsonProperty -Object $runtime -Name 'python'
    $poppler = Get-LayoutJsonProperty -Object $runtime -Name 'poppler'
    $font = Get-LayoutJsonProperty -Object $runtime -Name 'font'
    $required = [ordered]@{
        'engine.root' = Get-LayoutJsonProperty -Object $engine -Name 'root' -Default ''
        'engine.java' = Get-LayoutJsonProperty -Object $engine -Name 'java' -Default ''
        'adapter.classes' = Get-LayoutJsonProperty -Object $adapter -Name 'classes' -Default ''
        'python.executable' = Get-LayoutJsonProperty -Object $python -Name 'executable' -Default ''
        'poppler.executable' = Get-LayoutJsonProperty -Object $poppler -Name 'executable' -Default ''
        'font.path' = Get-LayoutJsonProperty -Object $font -Name 'path' -Default ''
    }
    foreach ($entry in $required.GetEnumerator()) {
        if ([string]::IsNullOrWhiteSpace([string]$entry.Value)) {
            throw (New-LayoutException 'LAYOUT_RUNTIME_INVALID' "Runtime manifest is missing '$($entry.Key)': $($layout.ManifestPath)")
        }
    }
    return $runtime
}

function Assert-LayoutInstallation {
    param(
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [string]$ExpectedVersion = '',
        [string]$RuntimeRoot = '',
        [switch]$CheckRuntime,
        [switch]$CheckDataRoot
    )
    $layout = Get-LayoutInstallation -InstallRoot $InstallRoot
    if (!(Test-Path -LiteralPath $layout.StatePath -PathType Leaf)) {
        throw (New-LayoutException 'LAYOUT_STATE_MISSING' "Install state not found: $($layout.StatePath). Run scripts/release/install-local.ps1 first.")
    }
    try {
        $state = Get-Content -LiteralPath $layout.StatePath -Raw | ConvertFrom-Json -Depth 32
    }
    catch {
        throw (New-LayoutException 'LAYOUT_STATE_INVALID' "Cannot parse install state '$($layout.StatePath)': $($_.Exception.Message)")
    }
    $schemaVersion = Get-LayoutJsonProperty -Object $state -Name 'schemaVersion' -Default 0
    if ([int]$schemaVersion -ne 1) {
        throw (New-LayoutException 'LAYOUT_STATE_SCHEMA_UNSUPPORTED' "Install state '$($layout.StatePath)' uses unsupported schemaVersion '$schemaVersion'; expected 1.")
    }
    $current = [string](Get-LayoutJsonProperty -Object $state -Name 'current' -Default '')
    if ([string]::IsNullOrWhiteSpace($current)) {
        throw (New-LayoutException 'LAYOUT_VERSION_INVALID' "Install state '$($layout.StatePath)' has no current version.")
    }
    $null = Assert-LayoutVersion -Version $current -Label 'current version'
    if ($ExpectedVersion -and $current -ne $ExpectedVersion) {
        throw (New-LayoutException 'LAYOUT_VERSION_MISMATCH' "Install state current version '$current' does not match requested version '$ExpectedVersion'.")
    }
    $versionLayout = Get-LayoutInstallation -InstallRoot $layout.InstallRoot -Version $current
    if (!(Test-Path -LiteralPath $versionLayout.VersionRoot -PathType Container)) {
        throw (New-LayoutException 'LAYOUT_VERSION_MISSING' "Installed version '$current' is missing: $($versionLayout.VersionRoot)")
    }
    if ($CheckDataRoot -and !(Test-LayoutDataRootWritable $layout.DataRoot)) {
        throw (New-LayoutException 'LAYOUT_DATA_NOT_WRITABLE' "The data directory is not writable: $($layout.DataRoot)")
    }
    $runtime = $null
    if ($CheckRuntime) {
        if ([string]::IsNullOrWhiteSpace($RuntimeRoot)) { $RuntimeRoot = Join-Path $layout.InstallRoot 'runtime' }
        $runtime = Assert-LayoutRuntimeManifest -RuntimeRoot $RuntimeRoot
    }
    return [pscustomobject]@{
        InstallRoot = $layout.InstallRoot
        Version = $current
        State = $state
        Layout = $versionLayout
        Runtime = $runtime
    }
}
