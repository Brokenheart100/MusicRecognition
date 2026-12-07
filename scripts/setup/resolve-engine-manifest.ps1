#requires -Version 7.0
<#
.SYNOPSIS
  Resolve a pinned Audiveris engine manifest from a local file or HTTPS URL.
.DESCRIPTION
  Remote manifests are accepted only over HTTPS and only when their SHA256
  matches an expected digest supplied by the caller. The resolved manifest is
  cached by digest and returned as JSON for scripts that need its path.
#>
[CmdletBinding()]
param(
    [string]$ManifestPath = (Join-Path $PSScriptRoot 'audiveris-engine.json'),
    [string]$ManifestUrl = '',
    [string]$ManifestSha256 = '',
    [string]$CacheDirectory = '',
    [string]$ExpectedVersion = '',
    [switch]$Quiet
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function New-ManifestException([string]$Code, [string]$Message) {
    $exception = [System.InvalidOperationException]::new($Message)
    $exception.Data['Code'] = $Code
    return $exception
}

function Write-ManifestStep([string]$Message) {
    if (!$Quiet) { Write-Host "[engine-manifest] $Message" }
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-ManifestShape($Manifest, [string]$Source) {
    if ($null -eq $Manifest) {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' "Manifest is empty: $Source")
    }
    if ([int]$Manifest.schemaVersion -ne 1) {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Unsupported manifest schemaVersion.')
    }
    if ([string]$Manifest.engine -ne 'audiveris') {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest engine must be audiveris.')
    }
    if ([string]$Manifest.platform -ne 'windows-x64') {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest platform must be windows-x64.')
    }
    if ([string]::IsNullOrWhiteSpace([string]$Manifest.version)) {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest version is required.')
    }
    if ([string]$Manifest.source.type -ne 'msi') {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest source.type must be msi.')
    }
    if ([string]$Manifest.source.url -notmatch '^https://') {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest source.url must use HTTPS.')
    }
    if ([string]$Manifest.source.sha256 -notmatch '^[0-9a-fA-F]{64}$') {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest source.sha256 must be 64 hex characters.')
    }
    if ([int64]$Manifest.source.sizeBytes -le 0) {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest source.sizeBytes must be positive.')
    }
    if ($null -ne $Manifest.source.PSObject.Properties['mirrors']) {
        foreach ($mirror in @($Manifest.source.mirrors)) {
            if ([string]$mirror -notmatch '^https://') {
                throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' 'Manifest source.mirrors entries must use HTTPS.')
            }
        }
    }
}

function Read-Manifest([string]$Path) {
    $full = [System.IO.Path]::GetFullPath($Path)
    if (!(Test-Path -LiteralPath $full -PathType Leaf)) {
        throw (New-ManifestException 'ENGINE_MANIFEST_MISSING' "Manifest not found: $full")
    }
    try {
        $value = Get-Content -LiteralPath $full -Raw | ConvertFrom-Json -Depth 20
    }
    catch {
        throw (New-ManifestException 'ENGINE_MANIFEST_INVALID' "Manifest is not valid JSON: $full")
    }
    Assert-ManifestShape $value $full
    return $value
}

function Resolve-RemoteManifest([string]$Url, [string]$PinnedSha256, [string]$CacheRoot) {
    if ($PinnedSha256 -notmatch '^[0-9a-fA-F]{64}$') {
        throw (New-ManifestException 'ENGINE_MANIFEST_HASH_REQUIRED' 'A remote manifest requires a 64-character expected SHA256.')
    }
    if ($Url -notmatch '^https://') {
        throw (New-ManifestException 'ENGINE_MANIFEST_URL_INVALID' 'Remote manifests must use HTTPS.')
    }
    $uri = $null
    if (![System.Uri]::TryCreate($Url, [System.UriKind]::Absolute, [ref]$uri) -or $uri.Scheme -ne 'https') {
        throw (New-ManifestException 'ENGINE_MANIFEST_URL_INVALID' 'Remote manifest URL is invalid.')
    }
    if ($Url.Length -gt 2000) {
        throw (New-ManifestException 'ENGINE_MANIFEST_URL_INVALID' 'Remote manifest URL is too long.')
    }
    $expected = $PinnedSha256.ToLowerInvariant()
    $cache = if ($CacheRoot) { [System.IO.Path]::GetFullPath($CacheRoot) } else {
        Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'MusicRecognition/cache/engine-manifests'
    }
    New-Item -ItemType Directory -Force -Path $cache | Out-Null
    $destination = Join-Path $cache ('engine-' + $expected + '.json')
    $partial = $destination + '.partial'
    if (Test-Path -LiteralPath $destination -PathType Leaf) {
        if ((Get-Sha256 $destination) -eq $expected) {
            Write-ManifestStep "Using cached pinned manifest: $destination"
            $manifest = Read-Manifest $destination
            return [pscustomobject]@{ Path = $destination; Value = $manifest; Sha256 = $expected; Source = 'cache' }
        }
        Write-ManifestStep 'Cached manifest does not match the pinned digest; removing it.'
        Remove-Item -LiteralPath $destination -Force
    }
    if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Force }
    $lastError = $null
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            Write-ManifestStep "Downloading manifest (attempt $attempt/3)"
            Invoke-WebRequest -Uri $Url -OutFile $partial -TimeoutSec 60 -MaximumRedirection 5 -Headers @{ 'Cache-Control' = 'no-cache' } -UserAgent 'MusicRecognition-engine-manifest/1.0'
            $item = Get-Item -LiteralPath $partial
            if ($item.Length -le 0 -or $item.Length -gt 1MB) {
                throw (New-ManifestException 'ENGINE_MANIFEST_SIZE' "Remote manifest size is invalid: $($item.Length) bytes.")
            }
            $actual = Get-Sha256 $partial
            if ($actual -ne $expected) {
                throw (New-ManifestException 'ENGINE_MANIFEST_HASH_MISMATCH' 'Remote manifest SHA256 does not match the pinned digest.')
            }
            $manifest = Read-Manifest $partial
            Move-Item -LiteralPath $partial -Destination $destination -Force
            return [pscustomobject]@{ Path = $destination; Value = $manifest; Sha256 = $actual; Source = 'remote' }
        }
        catch {
            $lastError = $_.Exception.Message
            $failureCode = ''
            if ($null -ne $_.Exception.Data -and $_.Exception.Data.Contains('Code')) { $failureCode = [string]$_.Exception.Data['Code'] }
            if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue }
            # 摘要、大小或结构不符时重试不会改变结果，直接保留具体错误码。
            if ($failureCode -in @('ENGINE_MANIFEST_HASH_MISMATCH', 'ENGINE_MANIFEST_SIZE', 'ENGINE_MANIFEST_INVALID')) { throw }
            if ($attempt -lt 3) { Start-Sleep -Seconds (2 * $attempt) }
        }
    }
    throw (New-ManifestException 'ENGINE_MANIFEST_DOWNLOAD_FAILED' "Could not download and verify the engine manifest: $lastError")
}

try {
    if ($ManifestUrl) {
        $resolved = Resolve-RemoteManifest -Url $ManifestUrl -PinnedSha256 $ManifestSha256 -CacheRoot $CacheDirectory
    }
    else {
        $full = [System.IO.Path]::GetFullPath($ManifestPath)
        $manifest = Read-Manifest $full
        $actual = Get-Sha256 $full
        if ($ManifestSha256) {
            if ($ManifestSha256 -notmatch '^[0-9a-fA-F]{64}$' -or $actual -ne $ManifestSha256.ToLowerInvariant()) {
                throw (New-ManifestException 'ENGINE_MANIFEST_HASH_MISMATCH' 'Local manifest SHA256 does not match the pinned digest.')
            }
        }
        $resolved = [pscustomobject]@{ Path = $full; Value = $manifest; Sha256 = $actual; Source = 'local' }
    }
    $version = [string]$resolved.Value.version
    if ($ExpectedVersion -and $version -ne $ExpectedVersion) {
        throw (New-ManifestException 'ENGINE_MANIFEST_VERSION_MISMATCH' "Expected engine $ExpectedVersion, manifest declares $version.")
    }
    $result = [ordered]@{
        status = 'resolved'
        manifestPath = $resolved.Path
        sha256 = $resolved.Sha256
        version = $version
        source = $resolved.Source
    }
    Write-ManifestStep "Resolved Audiveris $version from $($resolved.Source)"
    Write-Output ($result | ConvertTo-Json -Depth 6 -Compress)
    exit 0
}
catch {
    $code = 'ENGINE_MANIFEST_FAILED'
    if ($null -ne $_.Exception.Data -and $_.Exception.Data.Contains('Code')) {
        $code = [string]$_.Exception.Data['Code']
    }
    $failure = [ordered]@{
        status = 'failed'
        code = $code
        message = $_.Exception.Message
    }
    Write-Output ($failure | ConvertTo-Json -Depth 6 -Compress)
    exit 1
}
