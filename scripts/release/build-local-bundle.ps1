#requires -Version 7.0
<#
.SYNOPSIS
  Build a versioned, portable MusicRecognition bundle with a verified file manifest.
.DESCRIPTION
  Publishes the .NET API, Worker and Agent, builds or reuses the Nuxt production
  output, copies the local start/stop and setup scripts, licenses and notices, and
  optionally stages the recognition runtime. Every file is hashed into
  bundle-manifest.json. Nothing is downloaded from the network.
.PARAMETER Version
  Bundle version in MAJOR.MINOR.PATCH form, for example 0.1.0.
.PARAMETER IncludeRuntime
  Copy the already staged runtime from RuntimeRoot. The build never downloads or
  provisions a runtime.
.PARAMETER SkipBuild
  Package existing staged outputs under StagingRoot/app instead of publishing.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$OutputRoot = '',
    [string]$StagingRoot = '',
    [string]$RuntimeRoot = '',
    [switch]$IncludeRuntime,
    [switch]$SkipBuild,
    [switch]$SelfContained,
    [switch]$RestoreNpm,
    [switch]$Zip,
    [switch]$Force,
    [switch]$Sign,
    [string]$SignCertificate = '',
    [string]$SignPassword = '',
    [string]$TimestampServer = 'http://timestamp.digicert.com',
    [string]$AgplSourceArchive = '',
    [string]$ReleaseUrl = '',
    [string[]]$ReleaseMirrors = @(),
    [string]$MinVersion = '0.0.0',
    [string]$Notes = '',
    [switch]$Quiet
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$common = Join-Path $PSScriptRoot 'lib/release-common.ps1'
if (!(Test-Path -LiteralPath $common -PathType Leaf)) {
    Write-Host "ERROR [RELEASE_LIBRARY_MISSING]: shared library not found at $common" -ForegroundColor Red
    exit 1
}
. $common

function Copy-RequiredFile([string]$Source, [string]$Destination) {
    if (!(Test-Path -LiteralPath $Source -PathType Leaf)) {
        throw (New-ReleaseException 'PREREQUISITE_MISSING' "Required build input is missing: $Source")
    }
    $directory = Split-Path -Parent $Destination
    if ($directory) { New-Item -ItemType Directory -Force -Path $directory | Out-Null }
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
}

function Invoke-DotnetPublish([string]$Project, [string]$Destination) {
    if (!(Test-Path -LiteralPath $Project -PathType Leaf)) {
        throw (New-ReleaseException 'PREREQUISITE_MISSING' "Project file is missing: $Project")
    }
    $arguments = @('publish', $Project, '--configuration', 'Release', '--nologo', '-v:minimal', '-o', $Destination)
    if ($SelfContained) {
        $arguments += @('--runtime', 'win-x64', '--self-contained', 'true')
    }
    & dotnet @arguments
    if ($LASTEXITCODE) {
        throw (New-ReleaseException 'DOTNET_PUBLISH_FAILED' "dotnet publish failed for '$Project' with exit code $LASTEXITCODE.")
    }
}

function Get-StagingOutputs([string]$StagingApp) {
    $api = Join-Path $StagingApp 'api/MusicRecognition.Api.dll'
    $worker = Join-Path $StagingApp 'worker/MusicRecognition.Worker.dll'
    $agent = Join-Path $StagingApp 'agent/MusicRecognition.Agent.dll'
    $web = Join-Path $StagingApp 'web/server/index.mjs'
    foreach ($item in @(
        @{ Path = $api; Name = 'API' },
        @{ Path = $worker; Name = 'Worker' },
        @{ Path = $agent; Name = 'Agent' },
        @{ Path = $web; Name = 'Nuxt server' })) {
        if (!(Test-Path -LiteralPath $item.Path -PathType Leaf)) {
            throw (New-ReleaseException 'STAGING_OUTPUT_MISSING' "Staged $($item.Name) output is missing: $($item.Path). Run without -SkipBuild or prepare StagingRoot/app first.")
        }
    }
    return [pscustomobject]@{ Api = $api; Worker = $worker; Agent = $agent; Web = $web }
}

function Find-SignTool {
    $command = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $candidates = @()
    $roots = @()
    foreach ($name in @('ProgramFiles(x86)', 'ProgramFiles')) {
        $value = [Environment]::GetEnvironmentVariable($name)
        if ($value) { $roots += $value }
    }
    foreach ($root in $roots) {
        $kitsRoot = Join-Path $root 'Windows Kits/10/bin'
        if (!(Test-Path -LiteralPath $kitsRoot -PathType Container)) { continue }
        foreach ($directory in @(Get-ChildItem -LiteralPath $kitsRoot -Directory -Force)) {
            $candidate = Join-Path $directory.FullName 'x64/signtool.exe'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidates += $candidate }
        }
    }
    $sorted = @($candidates | Sort-Object -Descending)
    if ($sorted.Count -gt 0) { return $sorted[0] }
    throw (New-ReleaseException 'SIGNING_TOOL_MISSING' 'signtool.exe was not found on PATH or under Windows Kits. Install the Windows SDK signing tools or omit -Sign. Unsigned builds are incomplete but allowed for local testing.')
}

function Invoke-SignTool([string]$SignTool, [string]$File, [string]$Certificate, [string]$Password) {
    $arguments = @('sign', '/fd', 'sha256', '/f', $Certificate)
    if ($Password) { $arguments += @('/p', $Password) }
    if ($TimestampServer) { $arguments += @('/tr', $TimestampServer, '/td', 'sha256') }
    $arguments += $File
    & $SignTool @arguments 2>&1 | ForEach-Object { Write-Verbose ([string]$_) }
    if ($LASTEXITCODE) {
        throw (New-ReleaseException 'SIGNING_FAILED' "signtool failed for '$File' with exit code $LASTEXITCODE. Run with -Verbose to see signtool output.")
    }
}

function Assert-RequiredInputs([string]$RepositoryRoot) {
    $requiredFiles = @(
        'MusicRecognition.Api/MusicRecognition.Api.csproj',
        'MusicRecognition.Worker/MusicRecognition.Worker.csproj',
        'MusicRecognition.Agent/MusicRecognition.Agent.csproj',
        'MusicRecognition.Web/nuxt.config.ts',
        'scripts/local/stop-local.ps1',
        'scripts/release/start-local.bundle.ps1',
        'scripts/release/lib/release-common.ps1',
        'scripts/release/install-local.ps1',
        'scripts/release/launcher.ps1',
        'scripts/release/update-local.ps1',
        'scripts/release/uninstall-local.ps1',
        'scripts/release/local-release.example.json',
        'docs/local/local-distribution.md',
        'docs/operations/privacy.md',
        'docs/operations/release-signing.md',
        'THIRD-PARTY-NOTICES.md'
    )
    foreach ($relative in $requiredFiles) {
        if (!(Test-Path -LiteralPath (Join-Path $RepositoryRoot $relative) -PathType Leaf)) {
            throw (New-ReleaseException 'PREREQUISITE_MISSING' "Required build input is missing: $relative")
        }
    }
    foreach ($relative in @('scripts/setup', 'scripts/runtime', 'LICENSES')) {
        if (!(Test-Path -LiteralPath (Join-Path $RepositoryRoot $relative) -PathType Container)) {
            throw (New-ReleaseException 'PREREQUISITE_MISSING' "Required build input directory is missing: $relative")
        }
    }
}

function Read-EngineInfo([string]$RepositoryRoot) {
    $manifest = Join-Path $RepositoryRoot 'scripts/setup/audiveris-engine.json'
    if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { return $null }
    $engine = Read-ReleaseJson $manifest
    $source = Get-ReleaseJsonProperty -Object $engine -Name 'source'
    return [ordered]@{
        name = [string](Get-ReleaseJsonProperty -Object $engine -Name 'engine' -Default 'audiveris')
        version = [string](Get-ReleaseJsonProperty -Object $engine -Name 'version' -Default '')
        platform = [string](Get-ReleaseJsonProperty -Object $engine -Name 'platform' -Default $script:ReleasePlatform)
        license = [string](Get-ReleaseJsonProperty -Object $engine -Name 'license' -Default 'AGPL-3.0-only')
        sourceUrl = [string](Get-ReleaseJsonProperty -Object $source -Name 'url' -Default '')
        sourceSha256 = [string](Get-ReleaseJsonProperty -Object $source -Name 'sha256' -Default '')
        sourceSizeBytes = [long](Get-ReleaseJsonProperty -Object $source -Name 'sizeBytes' -Default 0)
        manifestSha256 = Get-ReleaseSha256 $manifest
        bundlePath = 'runtime'
    }
}

try {
    Assert-ReleaseWindows
    Assert-ReleaseVersion $Version 'version'
    Assert-ReleaseVersion $MinVersion 'minVersion'
    if ($Sign -and !$SignCertificate) {
        throw (New-ReleaseException 'SIGNING_CERTIFICATE_MISSING' 'Pass -SignCertificate <path-to-pfx> together with -Sign. No signing certificate was found; never present an unsigned build as signed.')
    }
    if (!$Sign -and $SignCertificate) {
        throw (New-ReleaseException 'SIGNING_ARGUMENTS_INVALID' 'Pass -Sign to enable code signing, or omit -SignCertificate.')
    }
    if ($ReleaseUrl -and !$Zip) {
        throw (New-ReleaseException 'RELEASE_URL_WITHOUT_ZIP' 'Pass -Zip when setting -ReleaseUrl or -ReleaseMirrors.')
    }

    $repositoryRoot = Get-ReleaseNormalizedPath ((Resolve-Path (Join-Path $PSScriptRoot '../..')).Path)
    if (!$OutputRoot) { $OutputRoot = Join-Path $repositoryRoot 'output/local-release' }
    if (!$StagingRoot) { $StagingRoot = Join-Path $OutputRoot 'staging' }
    if (!$RuntimeRoot) { $RuntimeRoot = Get-LayoutDefaultRuntimeRoot }
    $OutputRoot = Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $OutputRoot)
    $StagingRoot = Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $StagingRoot)
    $RuntimeRoot = Get-ReleaseNormalizedPath (Resolve-ReleaseFullPath $RuntimeRoot)

    Assert-RequiredInputs $repositoryRoot
    New-Item -ItemType Directory -Force -Path $OutputRoot, $StagingRoot | Out-Null

    $bundleName = "MusicRecognition-$Version-win-x64"
    $bundleRoot = Join-Path $OutputRoot $bundleName
    $zipPath = Join-Path $OutputRoot ($bundleName + '.zip')
    $releaseManifestPath = Join-Path $OutputRoot ($bundleName + '-release.json')
    if ((Test-Path -LiteralPath $bundleRoot) -and !$Force) {
        throw (New-ReleaseException 'BUNDLE_EXISTS' "Bundle already exists: $bundleRoot. Pass -Force to replace it.")
    }
    if ((Test-Path -LiteralPath $zipPath) -and !$Force) {
        throw (New-ReleaseException 'PACKAGE_EXISTS' "Package already exists: $zipPath. Pass -Force to replace it.")
    }

    $stagingApp = Join-Path $StagingRoot 'app'
    if (!$SkipBuild) {
        Assert-ReleaseCommand 'dotnet' 'Install the .NET 10 SDK to build the bundle.'
        Assert-ReleaseCommand 'node' 'Install Node.js 20 or newer to build the Nuxt web output.'
        Assert-ReleaseCommand 'npm.cmd' 'Install Node.js 20 or newer to build the Nuxt web output.'
        $webRoot = Join-Path $repositoryRoot 'MusicRecognition.Web'
        if ($RestoreNpm) {
            Write-ReleaseStep 'Restoring Nuxt dependencies (npm ci)'
            Push-Location $webRoot
            try {
                & npm.cmd ci
                if ($LASTEXITCODE) { throw (New-ReleaseException 'NPM_INSTALL_FAILED' "npm ci failed with exit code $LASTEXITCODE.") }
            }
            finally { Pop-Location }
        }
        elseif (!(Test-Path -LiteralPath (Join-Path $webRoot 'node_modules') -PathType Container)) {
            throw (New-ReleaseException 'PREREQUISITE_MISSING' 'MusicRecognition.Web/node_modules is missing. Run npm ci in MusicRecognition.Web or pass -RestoreNpm.')
        }

        if (Test-Path -LiteralPath $stagingApp) { Remove-ReleaseTree -Path $stagingApp -Root $StagingRoot -Code 'STAGING_DELETE_REFUSED' | Out-Null }
        foreach ($name in @('api', 'worker', 'agent', 'web')) { New-Item -ItemType Directory -Force -Path (Join-Path $stagingApp $name) | Out-Null }

        Write-ReleaseStep 'Publishing .NET API, Worker and Agent (Release)'
        Invoke-DotnetPublish (Join-Path $repositoryRoot 'MusicRecognition.Api/MusicRecognition.Api.csproj') (Join-Path $stagingApp 'api')
        Invoke-DotnetPublish (Join-Path $repositoryRoot 'MusicRecognition.Worker/MusicRecognition.Worker.csproj') (Join-Path $stagingApp 'worker')
        Invoke-DotnetPublish (Join-Path $repositoryRoot 'MusicRecognition.Agent/MusicRecognition.Agent.csproj') (Join-Path $stagingApp 'agent')

        Write-ReleaseStep 'Building Nuxt web (production)'
        Push-Location $webRoot
        try {
            & npm.cmd run build
            if ($LASTEXITCODE) { throw (New-ReleaseException 'WEB_BUILD_FAILED' "npm run build failed with exit code $LASTEXITCODE.") }
        }
        finally { Pop-Location }
        $webOutput = Join-Path $webRoot '.output'
        if (!(Test-Path -LiteralPath (Join-Path $webOutput 'server/index.mjs') -PathType Leaf)) {
            throw (New-ReleaseException 'WEB_BUILD_OUTPUT_MISSING' "Nuxt build output not found: $($webOutput)/server/index.mjs")
        }
        Copy-ReleaseDirectoryTree -Source $webOutput -Destination (Join-Path $stagingApp 'web') | Out-Null
        Write-ReleaseOk "Staged outputs in $stagingApp"
    }
    else {
        Write-ReleaseStep 'Skipping builds; using existing staging outputs'
        if (!(Test-Path -LiteralPath $stagingApp -PathType Container)) {
            throw (New-ReleaseException 'STAGING_MISSING' "Staging directory not found: $stagingApp. Run without -SkipBuild, or pre-populate StagingRoot/app/{api,worker,agent,web}.")
        }
    }
    $staged = Get-StagingOutputs $stagingApp

    Write-ReleaseStep "Assembling bundle $bundleName"
    if (Test-Path -LiteralPath $bundleRoot) {
        Remove-ReleaseTree -Path $bundleRoot -Root $OutputRoot -Code 'BUNDLE_DELETE_REFUSED' | Out-Null
    }
    foreach ($directory in @('app', 'scripts/local', 'scripts/release/lib', 'scripts/lib', 'scripts/setup', 'scripts/runtime', 'docs', 'LICENSES')) {
        New-Item -ItemType Directory -Force -Path (Join-Path $bundleRoot $directory) | Out-Null
    }
    foreach ($pair in @(
        @{ Source = (Join-Path $stagingApp 'api'); Destination = (Join-Path $bundleRoot 'app/api') },
        @{ Source = (Join-Path $stagingApp 'worker'); Destination = (Join-Path $bundleRoot 'app/worker') },
        @{ Source = (Join-Path $stagingApp 'agent'); Destination = (Join-Path $bundleRoot 'app/agent') },
        @{ Source = (Join-Path $stagingApp 'web'); Destination = (Join-Path $bundleRoot 'app/web') })) {
        Copy-ReleaseDirectoryTree -Source $pair.Source -Destination $pair.Destination | Out-Null
    }

    Write-ReleaseStep 'Copying scripts, docs and license files'
    Copy-RequiredFile (Join-Path $repositoryRoot 'scripts/local/stop-local.ps1') (Join-Path $bundleRoot 'scripts/local/stop-local.ps1')
    Copy-RequiredFile (Join-Path $repositoryRoot 'scripts/release/start-local.bundle.ps1') (Join-Path $bundleRoot 'scripts/local/start-local.ps1')
    foreach ($name in @('install-local.ps1', 'launcher.ps1', 'update-local.ps1', 'uninstall-local.ps1', 'local-release.example.json')) {
        Copy-RequiredFile (Join-Path $repositoryRoot ('scripts/release/' + $name)) (Join-Path $bundleRoot ('scripts/release/' + $name))
    }
    Copy-RequiredFile (Join-Path $repositoryRoot 'scripts/release/lib/release-common.ps1') (Join-Path $bundleRoot 'scripts/release/lib/release-common.ps1')
    Copy-RequiredFile (Join-Path $repositoryRoot 'scripts/lib/layout.ps1') (Join-Path $bundleRoot 'scripts/lib/layout.ps1')
    Copy-ReleaseDirectoryTree -Source (Join-Path $repositoryRoot 'scripts/setup') -Destination (Join-Path $bundleRoot 'scripts/setup') -ExcludeNames @('__pycache__') | Out-Null
    Copy-ReleaseDirectoryTree -Source (Join-Path $repositoryRoot 'scripts/runtime') -Destination (Join-Path $bundleRoot 'scripts/runtime') -ExcludeNames @('__pycache__') | Out-Null
    Copy-RequiredFile (Join-Path $repositoryRoot 'docs/local/local-distribution.md') (Join-Path $bundleRoot 'docs/local-distribution.md')
    Copy-RequiredFile (Join-Path $repositoryRoot 'docs/operations/privacy.md') (Join-Path $bundleRoot 'docs/privacy.md')
    Copy-RequiredFile (Join-Path $repositoryRoot 'docs/operations/release-signing.md') (Join-Path $bundleRoot 'docs/release-signing.md')
    Copy-RequiredFile (Join-Path $repositoryRoot 'THIRD-PARTY-NOTICES.md') (Join-Path $bundleRoot 'THIRD-PARTY-NOTICES.md')
    Copy-ReleaseDirectoryTree -Source (Join-Path $repositoryRoot 'LICENSES') -Destination (Join-Path $bundleRoot 'LICENSES') | Out-Null
    Write-ReleaseTextAtomic -Path (Join-Path $bundleRoot 'VERSION') -Text ($Version + [Environment]::NewLine)

    $runtimeInfo = [ordered]@{ included = $false; relativePath = $null; fileCount = 0; totalBytes = 0; manifestSha256 = $null; reason = 'Runtime was not included. Pass -IncludeRuntime to ship the staged runtime.' }
    if ($IncludeRuntime) {
        $runtimeManifest = Join-Path $RuntimeRoot 'runtime.json'
        if (!(Test-Path -LiteralPath $runtimeManifest -PathType Leaf)) {
            throw (New-ReleaseException 'RUNTIME_NOT_STAGED' "Runtime manifest not found: $runtimeManifest. Run scripts/setup/bootstrap-local-runtime.ps1 first or pass -RuntimeRoot.")
        }
        $runtime = Read-ReleaseJson $runtimeManifest
        if ([string](Get-ReleaseJsonProperty -Object $runtime -Name 'status' -Default '') -ne 'ready') {
            throw (New-ReleaseException 'RUNTIME_INVALID' "Runtime manifest at $runtimeManifest is not ready.")
        }
        Write-ReleaseStep "Copying staged runtime from $RuntimeRoot"
        Copy-ReleaseDirectoryTree -Source $RuntimeRoot -Destination (Join-Path $bundleRoot 'runtime') -ExcludeNames @('__pycache__') | Out-Null
        $runtimeStats = Get-ReleaseDirectoryStats (Join-Path $bundleRoot 'runtime')
        $engine = Get-ReleaseJsonProperty -Object $runtime -Name 'engine'
        $runtimeInfo = [ordered]@{
            included = $true
            relativePath = 'runtime'
            fileCount = $runtimeStats.FileCount
            totalBytes = $runtimeStats.TotalBytes
            manifestSha256 = Get-ReleaseSha256 (Join-Path $bundleRoot 'runtime/runtime.json')
            engineVersion = [string](Get-ReleaseJsonProperty -Object $engine -Name 'version' -Default '')
        }
        Write-ReleaseOk "Runtime copied ($($runtimeStats.FileCount) files, $($runtimeStats.TotalBytes) bytes)"
    }

    $agplInfo = [ordered]@{ included = $false; relativePath = $null; sha256 = $null; size = 0 }
    if ($AgplSourceArchive) {
        $sourceArchive = Resolve-ReleaseFullPath $AgplSourceArchive
        if (!(Test-Path -LiteralPath $sourceArchive -PathType Leaf)) {
            throw (New-ReleaseException 'AGPL_SOURCE_MISSING' "AGPL source archive not found: $sourceArchive")
        }
        $sourceName = [System.IO.Path]::GetFileName($sourceArchive)
        if ($sourceName -match '[\\/:*?"<>|]') {
            throw (New-ReleaseException 'AGPL_SOURCE_NAME_INVALID' "AGPL source archive file name is not safe: $sourceName")
        }
        Copy-RequiredFile $sourceArchive (Join-Path $bundleRoot ('source/' + $sourceName))
        $copiedSource = Join-Path $bundleRoot ('source/' + $sourceName)
        $agplInfo = [ordered]@{
            included = $true
            relativePath = 'source/' + $sourceName
            sha256 = Get-ReleaseSha256 $copiedSource
            size = (Get-Item -LiteralPath $copiedSource).Length
        }
        Write-ReleaseOk 'Bundled the corresponding Audiveris source archive.'
    }
    elseif ($IncludeRuntime) {
        Write-ReleaseWarn 'The bundle includes the Audiveris engine but no corresponding source archive. Distributing it without source is not AGPL compliant; rebuild with -AgplSourceArchive <archive> and document the source offer.'
    }

    $engineInfo = Read-EngineInfo $repositoryRoot
    $signingInfo = [ordered]@{
        status = 'unsigned'
        method = 'none'
        certificate = $null
        signedAt = $null
        files = @()
        note = 'No code-signing certificate is configured. This bundle is unsigned and must not be presented as signed.'
    }
    if ($Sign) {
        Write-ReleaseStep 'Signing application binaries'
        $signTool = Find-SignTool
        $certificate = Resolve-ReleaseFullPath $SignCertificate
        if (!(Test-Path -LiteralPath $certificate -PathType Leaf)) {
            throw (New-ReleaseException 'SIGNING_CERTIFICATE_MISSING' "Signing certificate not found: $certificate")
        }
        $password = $SignPassword
        if (!$password) { $password = [Environment]::GetEnvironmentVariable('MUSICRECOGNITION_SIGNING_PASSWORD') }
        if (!$password) {
            throw (New-ReleaseException 'SIGNING_PASSWORD_MISSING' 'Pass -SignPassword or set the MUSICRECOGNITION_SIGNING_PASSWORD environment variable for the certificate password.')
        }
        $targets = @()
        foreach ($file in [System.IO.Directory]::EnumerateFiles((Join-Path $bundleRoot 'app'), '*', [System.IO.SearchOption]::AllDirectories)) {
            $name = [System.IO.Path]::GetFileName($file)
            if ($name -match '^MusicRecognition\..+\.(exe|dll)$' -or $name -match '^MusicRecognition\.(Api|Worker|Agent)\.(exe|dll)$') {
                $targets += $file
            }
        }
        $signedEntries = @()
        foreach ($target in @($targets | Sort-Object)) {
            Invoke-SignTool $signTool $target $certificate $password
            $status = Get-ReleaseAuthenticodeStatus $target
            if ($status -ne 'Valid') {
                throw (New-ReleaseException 'SIGNING_FAILED' "Authenticode status for '$target' is '$status' after signing.")
            }
            $signedEntries += [ordered]@{ path = ([System.IO.Path]::GetRelativePath($bundleRoot, $target).Replace('\', '/')); authenticode = $status }
        }
        $signingInfo = [ordered]@{
            status = 'signed'
            method = 'signtool'
            certificate = [System.IO.Path]::GetFileName($certificate)
            signedAt = [DateTime]::UtcNow.ToString('o')
            files = $signedEntries
            note = 'Signed with signtool. Verify Authenticode trust separately; this manifest does not pin a publisher identity.'
        }
        Write-ReleaseOk "Signed $($signedEntries.Count) binaries."
    }
    else {
        Write-ReleaseWarn 'Building an unsigned bundle. Unsigned builds are incomplete for real distribution: SmartScreen warnings and tamper trust are expected. Configure -Sign/-SignCertificate before publishing.'
    }

    $entrypoints = [ordered]@{
        api = 'app/api/MusicRecognition.Api.dll'
        worker = 'app/worker/MusicRecognition.Worker.dll'
        agent = 'app/agent/MusicRecognition.Agent.dll'
        web = 'app/web/server/index.mjs'
        start = 'scripts/local/start-local.ps1'
        stop = 'scripts/local/stop-local.ps1'
        install = 'scripts/release/install-local.ps1'
        update = 'scripts/release/update-local.ps1'
        uninstall = 'scripts/release/uninstall-local.ps1'
        launcher = 'scripts/release/launcher.ps1'
    }
    foreach ($entry in $entrypoints.GetEnumerator()) {
        if (!(Test-Path -LiteralPath (Join-Path $bundleRoot ($entry.Value.Replace('/', '\'))) -PathType Leaf)) {
            throw (New-ReleaseException 'ENTRYPOINT_MISSING' "Bundle entrypoint '$($entry.Key)' does not exist: $($entry.Value)")
        }
    }

    Write-ReleaseStep 'Computing bundle manifest (SHA256 for every file)'
    $files = Get-ReleaseBundleFiles -BundleRoot $bundleRoot
    $fileEntries = @()
    $totalBytes = [long]0
    foreach ($file in $files) {
        $hash = Get-ReleaseSha256 $file.FullPath
        $fileEntries += [ordered]@{ path = $file.RelativePath; size = $file.Size; sha256 = $hash }
        $totalBytes += $file.Size
    }
    $git = Get-ReleaseGitInfo $repositoryRoot
    $dotnetVersion = $null
    $nodeVersion = $null
    if (!$SkipBuild) {
        $dotnetVersion = ((& dotnet --version 2>$null | Out-String).Trim())
        $nodeVersion = ((& node --version 2>$null | Out-String).Trim())
    }
    $manifest = [ordered]@{
        schemaVersion = 1
        product = $script:ReleaseProduct
        platform = $script:ReleasePlatform
        version = $Version
        channel = 'local'
        createdAt = [DateTime]::UtcNow.ToString('o')
        source = [ordered]@{ commit = $git.commit; branch = $git.branch; dirty = $git.dirty }
        build = [ordered]@{ skipBuild = $SkipBuild.IsPresent; selfContained = $SelfContained.IsPresent; dotnetVersion = $dotnetVersion; nodeVersion = $nodeVersion }
        entrypoints = $entrypoints
        runtime = $runtimeInfo
        engine = $engineInfo
        signing = $signingInfo
        licensing = [ordered]@{
            thirdPartyNotices = 'THIRD-PARTY-NOTICES.md'
            licensesDirectory = 'LICENSES'
            agplSourceIncluded = $agplInfo.included
            agplSource = $agplInfo
        }
        files = @($fileEntries)
        fileCount = $fileEntries.Count
        totalBytes = $totalBytes
    }
    Write-ReleaseJsonAtomic -Path (Join-Path $bundleRoot 'bundle-manifest.json') -Value $manifest
    $verified = Assert-ReleaseBundleManifest -BundleRoot $bundleRoot
    Write-ReleaseOk "Manifest verified: $($verified.FileCount) files, $($verified.TotalBytes) bytes"

    $zipHash = $null
    $zipSize = [long]0
    if ($Zip) {
        Write-ReleaseStep "Creating package $bundleName.zip"
        if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
        Compress-Archive -Path (Join-Path $bundleRoot '*') -DestinationPath $zipPath -CompressionLevel Optimal
        $zipHash = Get-ReleaseSha256 $zipPath
        $zipSize = (Get-Item -LiteralPath $zipPath).Length
        Write-ReleaseOk "Package SHA256 $zipHash ($zipSize bytes)"
    }

    $createdReleaseManifest = $false
    if ($Zip) {
        $releaseManifest = [ordered]@{
            schemaVersion = 1
            product = $script:ReleaseProduct
            platform = $script:ReleasePlatform
            channel = 'local'
            version = $Version
            minVersion = $MinVersion
            notes = $Notes
            publishedAt = [DateTime]::UtcNow.ToString('o')
            url = $ReleaseUrl
            mirrors = @($ReleaseMirrors)
            sha256 = $zipHash
            size = $zipSize
            fileName = $bundleName + '.zip'
            engine = $engineInfo
            signing = [ordered]@{ status = $signingInfo['status']; method = $signingInfo['method']; certificate = $signingInfo['certificate'] }
        }
        Write-ReleaseJsonAtomic -Path $releaseManifestPath -Value $releaseManifest
        $createdReleaseManifest = $true
    }
    else {
        Write-ReleaseWarn 'No -Zip requested, so no release manifest was written. The updater needs a zip package plus a release manifest.'
    }

    $result = [ordered]@{
        status = 'built'
        version = $Version
        bundleRoot = $bundleRoot
        bundleManifest = (Join-Path $bundleRoot 'bundle-manifest.json')
        zipPath = if ($Zip) { $zipPath } else { $null }
        zipSha256 = $zipHash
        zipSize = $zipSize
        releaseManifest = if ($createdReleaseManifest) { $releaseManifestPath } else { $null }
        fileCount = $verified.FileCount
        totalBytes = $verified.TotalBytes
        runtimeIncluded = $runtimeInfo['included']
        agplSourceIncluded = $agplInfo['included']
        signingStatus = $signingInfo['status']
    }
    if (!$Quiet) {
        Write-Host ''
        Write-Host "Bundle ready: $bundleRoot" -ForegroundColor Green
        Write-Host ('  Install:  scripts/release/install-local.ps1 -BundlePath "' + $bundleRoot + '"')
        if ($Zip) { Write-Host "  Package:  $zipPath" }
        Write-Host "  Signing:  $($signingInfo['status'])"
    }
    Write-ReleaseResult $result
    exit 0
}
catch {
    $code = Get-ReleaseErrorCode $_
    Write-ReleaseError $_.Exception.Message
    if ($_.ScriptStackTrace) { Write-Host $_.ScriptStackTrace -ForegroundColor DarkGray }
    Write-ReleaseResult ([ordered]@{ status = 'failed'; code = $code; message = $_.Exception.Message })
    exit 1
}
