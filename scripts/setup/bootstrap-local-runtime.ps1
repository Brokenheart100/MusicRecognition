#requires -Version 7.0
<#
.SYNOPSIS
  P0 local runtime staging: engine + adapter + Python + Poppler + font.
.DESCRIPTION
  Builds a per-user runtime folder under %LOCALAPPDATA%\MusicRecognition\runtime.
  It does not require a JDK, administrator rights, or a system-wide install.
  This is a staging POC; P1 will point the Windows runner at runtime.json.
#>
[CmdletBinding()]
param(
    [string]$RuntimeRoot = '',
    [string]$Python = 'python',
    [string]$PopplerDirectory = '',
    [string]$ExistingEngineRoot = '',
    [string]$EngineManifestPath = '',
    [string]$EngineManifestUrl = '',
    [string]$EngineManifestSha256 = '',
    [string]$ExpectedEngineVersion = '',
    [string]$Font = 'C:/Windows/Fonts/seguisym.ttf',
    [string]$OfflineMsi = '',
    [switch]$WithOpenCV,
    [switch]$Force,
    [switch]$SkipEngine,
    [switch]$SkipPython,
    [switch]$SkipPoppler,
    [switch]$SkipFont,
    [switch]$SkipAdapter,
    [switch]$ValidateOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function New-RuntimeException([string]$Code, [string]$Message) {
    $exception = [System.InvalidOperationException]::new($Message)
    $exception.Data['Code'] = $Code
    return $exception
}

function Assert-File([string]$Path, [string]$Code) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw (New-RuntimeException $Code "Required file is missing: $Path")
    }
}

function Get-UvExecutable {
    if ($env:UV) {
        $configured = Get-Command $env:UV -ErrorAction SilentlyContinue
        if ($configured -and $configured.Source) { return $configured.Source }
        if (Test-Path -LiteralPath $env:UV -PathType Leaf) { return $env:UV }
    }
    $command = Get-Command uv -ErrorAction SilentlyContinue
    if ($command -and $command.Source) { return $command.Source }
    $homeDir = [Environment]::GetFolderPath('UserProfile')
    foreach ($candidate in @((Join-Path $homeDir '.local/bin/uv.exe'), (Join-Path $homeDir '.local/bin/uv'))) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    throw (New-RuntimeException 'LOCAL_RUNTIME_UV_MISSING' 'uv is required to create the local Python environment. Install uv 0.14.0 or newer and make it available on PATH.')
}

$layoutPath = Join-Path $PSScriptRoot '../lib/layout.ps1'
if (!(Test-Path -LiteralPath $layoutPath -PathType Leaf)) {
    throw (New-RuntimeException 'LOCAL_RUNTIME_LAYOUT_MISSING' "Layout library not found: $layoutPath")
}
. $layoutPath

$root = (Resolve-Path "$PSScriptRoot/../..").Path
if (!$IsWindows) { throw (New-RuntimeException 'LOCAL_RUNTIME_PLATFORM_UNSUPPORTED' 'This P0 runtime staging supports Windows only.') }
if (!$RuntimeRoot) { $RuntimeRoot = Get-LayoutDefaultRuntimeRoot }
$RuntimeRoot = Get-LayoutNormalizedPath -Path $RuntimeRoot -BaseDirectory (Get-Location).ProviderPath

try {
$engineManifestPath = if ($EngineManifestPath) { [System.IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($EngineManifestPath)) } else { Join-Path $PSScriptRoot 'audiveris-engine.json' }
if ($EngineManifestUrl) {
    $resolverArguments = @{
        ManifestUrl = $EngineManifestUrl
        ManifestSha256 = $EngineManifestSha256
        CacheDirectory = Join-Path $RuntimeRoot 'cache/engine-manifests'
        Quiet = $true
    }
    $resolverOutput = @(& "$PSScriptRoot/resolve-engine-manifest.ps1" @resolverArguments)
    $resolverText = ($resolverOutput -join [Environment]::NewLine).Trim()
    if ($LASTEXITCODE) {
        $failure = $null
        try { $failure = $resolverText | ConvertFrom-Json } catch { }
        if ($null -ne $failure -and $failure.PSObject.Properties['code']) {
            throw (New-RuntimeException ([string]$failure.code) ([string]$failure.message))
        }
        throw (New-RuntimeException 'LOCAL_RUNTIME_MANIFEST_FAILED' 'Could not resolve the remote engine manifest.')
    }
    $resolvedManifest = $resolverText | ConvertFrom-Json
    $engineManifestPath = [string]$resolvedManifest.manifestPath
}
$adapterManifestPath = Join-Path $PSScriptRoot 'audiveris-adapter.json'
$engineManifest = Get-Content -LiteralPath $engineManifestPath -Raw | ConvertFrom-Json
$adapterManifest = Get-Content -LiteralPath $adapterManifestPath -Raw | ConvertFrom-Json

$engineVersion = [string]$engineManifest.version
if ($ExpectedEngineVersion -and $engineVersion -ne $ExpectedEngineVersion) {
    throw (New-RuntimeException 'LOCAL_RUNTIME_ENGINE_VERSION_MISMATCH' "Expected Audiveris $ExpectedEngineVersion, manifest declares $engineVersion.")
}
$engineRoot = Join-Path $RuntimeRoot "engines/audiveris/$engineVersion"
$engineSource = 'managed'
$java = Join-Path $engineRoot 'runtime/bin/java.exe'
$adapterRoot = Join-Path $RuntimeRoot 'adapter'
$adapterClasses = Join-Path $adapterRoot 'classes'
$adapterClassFile = Join-Path $adapterClasses 'musicrecognition/poc/ExportNotes.class'
$pythonRoot = Join-Path $RuntimeRoot 'python'
$pythonExe = Join-Path $pythonRoot 'Scripts/python.exe'
$popplerRoot = Join-Path $RuntimeRoot 'poppler'
$pdftoppm = Join-Path $popplerRoot 'bin/pdftoppm.exe'
$fontRoot = Join-Path $RuntimeRoot 'fonts'
$fontPath = Join-Path $fontRoot 'seguisym.ttf'
$runtimeManifestPath = Join-Path $RuntimeRoot 'runtime.json'
$requirements = Join-Path $root 'scripts/setup/requirements.txt'
if ($WithOpenCV) { $requirements = Join-Path $root 'scripts/setup/requirements-opencv.txt' }

    New-Item -ItemType Directory -Force -Path $RuntimeRoot | Out-Null

    # 1. Audiveris 引擎。已有安装只校验并让 runtime.json 指向它，不复制也不修改原目录。
    if (!$SkipEngine -and $ExistingEngineRoot) {
        $existing = (Resolve-Path -LiteralPath ([Environment]::ExpandEnvironmentVariables($ExistingEngineRoot))).Path
        & "$PSScriptRoot/bootstrap-audiveris.ps1" -ExistingEngineRoot $existing -ManifestPath $engineManifestPath -ExpectedVersion $engineVersion | Out-Null
        if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_ENGINE_INVALID' 'Audiveris existing installation failed validation.') }
        $engineRoot = $existing
        $engineSource = 'existing'
        $java = Join-Path $engineRoot 'runtime/bin/java.exe'
    }
    elseif (!$SkipEngine -and !$ValidateOnly) {
        $arguments = @{
            InstallRoot = $engineRoot
            CacheDirectory = Join-Path $RuntimeRoot 'cache/audiveris'
            ManifestPath = $engineManifestPath
            ExpectedVersion = $engineVersion
        }
        if ($OfflineMsi) { $arguments.OfflineMsi = $OfflineMsi }
        if ($Force) { $arguments.Force = $true }
        & "$PSScriptRoot/bootstrap-audiveris.ps1" @arguments | Out-Null
        if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_ENGINE_FAILED' 'Audiveris bootstrap failed.') }
    }
    Assert-File $java 'LOCAL_RUNTIME_ENGINE_MISSING'
    & $java -version 2>$null
    if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_ENGINE_BROKEN' 'Audiveris Java runtime cannot start.') }

    # 2. Python 虚拟环境由 uv 创建；依赖仍使用仓库锁定的 requirements.txt。
    if (!$SkipPython -and !$ValidateOnly) {
        $uv = Get-UvExecutable
        if (!(Test-Path -LiteralPath $pythonExe)) {
            & $uv venv --seed --clear --python $Python $pythonRoot
            if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_PYTHON_FAILED' 'Could not create the local Python environment with uv.') }
        }
        & $uv pip install --python $pythonExe -r $requirements 2>&1 | ForEach-Object { Write-Host "    $_" }
        if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_PYTHON_FAILED' 'Could not install recognition Python dependencies with uv.') }
    }
    Assert-File $pythonExe 'LOCAL_RUNTIME_PYTHON_MISSING'
    & $pythonExe -c 'import PIL,numpy,pypdf,reportlab,fontTools'
    if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_PYTHON_BROKEN' 'Recognition Python dependencies are incomplete.') }
    if ($WithOpenCV) {
        & $pythonExe -c 'import cv2'
        if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_OPENCV_MISSING' 'OpenCV is required for octave recovery and adaptive preprocessing.') }
    }

    # 3. Poppler；可复用已有便携目录，否则下载固定版本。
    if (!$SkipPoppler -and !$ValidateOnly) {
        New-Item -ItemType Directory -Force -Path $popplerRoot | Out-Null
        if ($PopplerDirectory) {
            $sourcePoppler = (Resolve-Path -LiteralPath $PopplerDirectory).Path
            if (!(Test-Path -LiteralPath (Join-Path $sourcePoppler 'bin/pdftoppm.exe'))) {
                throw (New-RuntimeException 'LOCAL_RUNTIME_POPPLER_INVALID' 'PopplerDirectory must contain bin/pdftoppm.exe.')
            }
            Get-ChildItem -LiteralPath $sourcePoppler | Copy-Item -Destination $popplerRoot -Recurse -Force
        }
        else {
            & "$PSScriptRoot/provision-poppler.ps1" -Destination $popplerRoot -CacheDirectory (Join-Path $RuntimeRoot 'cache/poppler') | Out-Null
            if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_POPPLER_FAILED' 'Poppler provisioning failed.') }
        }
    }
    Assert-File $pdftoppm 'LOCAL_RUNTIME_POPPLER_MISSING'
    & $pdftoppm -v 2>$null | Out-Null
    if ($LASTEXITCODE) { throw (New-RuntimeException 'LOCAL_RUNTIME_POPPLER_BROKEN' 'Poppler pdftoppm cannot start.') }

    # 4. 简谱字体；只复制一个文件，不修改系统字体目录。
    if (!$SkipFont -and !$ValidateOnly) {
        $sourceFont = (Resolve-Path -LiteralPath $Font).Path
        New-Item -ItemType Directory -Force -Path $fontRoot | Out-Null
        Copy-Item -LiteralPath $sourceFont -Destination $fontPath -Force
    }
    Assert-File $fontPath 'LOCAL_RUNTIME_FONT_MISSING'

    $pythonVersion = ((& $pythonExe -c "import sys; print(sys.version.split()[0])").Trim())
    if ($LASTEXITCODE) { $pythonVersion = '' }
    $popplerVersion = (((& $pdftoppm -v 2>&1 | Select-Object -First 1) -join '').Trim())
    if ($popplerVersion -match 'version\s+([^\s]+)') { $popplerVersion = $Matches[1] } else { $popplerVersion = '' }

    # 5. 预编译 Java 适配器；运行时不调用 javac。
    if (!$SkipAdapter -and !$ValidateOnly) {
        $archive = Join-Path $root $adapterManifest.artifact
        Assert-File $archive 'LOCAL_RUNTIME_ADAPTER_MISSING'
        $actualHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualHash -ne $adapterManifest.sha256) {
            throw (New-RuntimeException 'LOCAL_RUNTIME_ADAPTER_HASH_MISMATCH' 'Adapter archive SHA256 mismatch.')
        }
        $extractRoot = Join-Path $RuntimeRoot ('.adapter-staging-' + [Guid]::NewGuid().ToString('N'))
        try {
            Expand-Archive -LiteralPath $archive -DestinationPath $extractRoot -Force
            foreach ($classFile in @($adapterManifest.classes)) {
                if (!(Test-Path -LiteralPath (Join-Path $extractRoot $classFile))) {
                    throw (New-RuntimeException 'LOCAL_RUNTIME_ADAPTER_INVALID' "Adapter archive is missing: $classFile")
                }
            }
            New-Item -ItemType Directory -Force -Path $adapterRoot | Out-Null
            if (Test-Path -LiteralPath $adapterClasses) { Remove-Item -LiteralPath $adapterClasses -Recurse -Force }
            New-Item -ItemType Directory -Force -Path $adapterClasses | Out-Null
            Copy-Item -LiteralPath (Join-Path $extractRoot 'musicrecognition') -Destination $adapterClasses -Recurse -Force
            Copy-Item -LiteralPath $archive -Destination (Join-Path $adapterRoot ("audiveris-adapter-$($adapterManifest.version).zip")) -Force
        }
        finally {
            if (Test-Path -LiteralPath $extractRoot) {
                $resolved = Get-Item -LiteralPath $extractRoot -Force
                $prefix = [System.IO.Path]::GetFullPath($RuntimeRoot) + [System.IO.Path]::DirectorySeparatorChar
                if ($resolved.FullName.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and
                    $resolved.Name.StartsWith('.adapter-staging-') -and
                    !($resolved.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                    Remove-Item -LiteralPath $resolved.FullName -Recurse -Force
                }
            }
        }
    }
    Assert-File $adapterClassFile 'LOCAL_RUNTIME_ADAPTER_MISSING'
    $adapterClassSha256 = (Get-FileHash -LiteralPath $adapterClassFile -Algorithm SHA256).Hash.ToLowerInvariant()

    $result = [ordered]@{
        status = 'ready'
        runtimeRoot = $RuntimeRoot
        engine = [ordered]@{ version = $engineVersion; source = $engineSource; root = $engineRoot; java = $java }
        adapter = [ordered]@{ version = [string]$adapterManifest.version; classes = $adapterClasses; sha256 = [string]$adapterManifest.sha256; classSha256 = $adapterClassSha256 }
        python = [ordered]@{ root = $pythonRoot; executable = $pythonExe; version = $pythonVersion; requirements = $requirements; openCv = [bool]$WithOpenCV }
        poppler = [ordered]@{ root = $popplerRoot; executable = $pdftoppm; version = $popplerVersion }
        font = [ordered]@{ path = $fontPath }
        generatedAt = [DateTime]::UtcNow.ToString('o')
    }
    if (!$ValidateOnly) {
        $result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $runtimeManifestPath -Encoding utf8
    }
    Write-Output ($result | ConvertTo-Json -Depth 6)
}
catch {
    $code = 'LOCAL_RUNTIME_FAILED'
    if ($null -ne $_.Exception.Data -and $_.Exception.Data.Contains('Code')) {
        $code = [string]$_.Exception.Data['Code']
    }
    $failure = [ordered]@{
        status = 'failed'
        code = $code
        message = $_.Exception.Message
        runtimeRoot = $RuntimeRoot
        timestamp = [DateTime]::UtcNow.ToString('o')
    }
    Write-Output ($failure | ConvertTo-Json -Depth 6)
    exit 1
}
