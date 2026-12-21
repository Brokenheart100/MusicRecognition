#requires -Version 7.0
<#
.SYNOPSIS
  Optional Copisteria v1.3.4 staging under .tools/copisteria.
.DESCRIPTION
  Fetches the pinned Copisteria source, installs its Python dependencies into the selected
  interpreter, and downloads the required model weights. This script is intentionally
  separate from setup.ps1; Audiveris remains the default recognition engine.
#>
[CmdletBinding()]
param(
    [string]$Root = '',
    [string]$Python = '',
    [string]$Version = '1.3.4',
    [string]$SourceCommit = '9d7583ff83e365b189eca52ba8d162a53f3ed848',
    [string]$SourceUrl = '',
    [string]$EvidenceUrl = '',
    [string]$Detector28mUrl = '',
    [string]$Detector2mUrl = '',
    [string]$EvidenceSha256 = '7a3eb0362b44016e941680c5df1e133239576592ab134057c3dbac8e9f3b8838',
    [string]$Detector28mSha256 = '9f1db282271fb1064461387da4a2e15de14b099c49b619c21429cdc45be85cfe',
    [string]$Detector2mSha256 = 'b6dd1d9e0431e267f088ab5a2201c102920cd3da806f77950c9df6217aeb76e4',
    [string]$TorchIndexUrl = 'https://download.pytorch.org/whl/cpu',
    [switch]$SkipSource,
    [switch]$SkipDependencies,
    [switch]$SkipWeights,
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Assert-File([string]$Path, [string]$Code) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "$Code`: required file is missing: $Path"
    }
}

function Get-RemoteFile([string]$Url, [string]$Destination) {
    $parent = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    if ((Test-Path -LiteralPath $Destination) -and !$Force) {
        Write-Host "    reuse $Destination"
        return
    }
    $temporary = $Destination + '.download-' + [Guid]::NewGuid().ToString('N')
    try {
        Write-Host "    download $Url"
        Invoke-WebRequest -Uri $Url -OutFile $temporary
        Move-Item -LiteralPath $temporary -Destination $Destination -Force
    }
    finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }
    }
}

function Assert-Hash([string]$Path, [string]$Expected, [string]$Label) {
    if (!$Expected) { return }
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $Expected.ToLowerInvariant()) {
        throw "$Label SHA256 mismatch: expected $Expected, got $actual"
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
    throw 'uv is required to install Copisteria dependencies (verified with uv 0.14.0). Install uv and make it available on PATH.'
}

$repoRoot = (Resolve-Path "$PSScriptRoot/../..").Path
if (!$Root) { $Root = Join-Path $repoRoot ".tools/copisteria" }
$Root = [System.IO.Path]::GetFullPath($Root)
if (!$Python) {
    $candidate = Join-Path $repoRoot ".tools/poc-python/Scripts/python.exe"
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $Python = $candidate } else { $Python = "python" }
}
if (!$SourceUrl) { $SourceUrl = "https://github.com/kobimusic/copisteria/archive/$SourceCommit.zip" }
if (!$EvidenceUrl) { $EvidenceUrl = "https://huggingface.co/kobimusic/copista-28m/resolve/main/evidence-2m.pt" }
if (!$Detector28mUrl) { $Detector28mUrl = "https://huggingface.co/kobimusic/copista-28m/resolve/main/small/v7_obj-recall-30m_best.pt" }
if (!$Detector2mUrl) { $Detector2mUrl = "https://huggingface.co/kobimusic/copista-2m/resolve/main/small/v7_obj-recall_best.pt" }

New-Item -ItemType Directory -Force -Path $Root | Out-Null
& $Python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)"
if ($LASTEXITCODE) { throw "Copisteria requires Python 3.12 or newer: $Python" }

$requirementsPath = $null
if (!$SkipSource) {
    $cache = Join-Path $Root "cache"
    New-Item -ItemType Directory -Force -Path $cache | Out-Null
    $archive = Join-Path $cache "copisteria-$Version.zip"
    Get-RemoteFile -Url $SourceUrl -Destination $archive
    $staging = Join-Path $Root (".source-staging-" + [Guid]::NewGuid().ToString("N"))
    try {
        Expand-Archive -LiteralPath $archive -DestinationPath $staging -Force
        $top = Get-ChildItem -LiteralPath $staging -Directory | Select-Object -First 1
        if ($null -eq $top) { throw "The Copisteria source archive is empty: $archive" }
        $source = Join-Path $top.FullName "src"
        if (!(Test-Path -LiteralPath (Join-Path $source "copisteria") -PathType Container)) {
            throw "The Copisteria source archive does not contain src/copisteria: $archive"
        }
        $sourceModels = Join-Path $top.FullName "models"
        if (Test-Path -LiteralPath $sourceModels -PathType Container) {
            $targetModels = Join-Path $Root "models"
            New-Item -ItemType Directory -Force -Path $targetModels | Out-Null
            Copy-Item -Path (Join-Path $sourceModels '*') -Destination $targetModels -Recurse -Force
        }
        $upstreamRequirements = Join-Path $top.FullName "requirements.txt"
        if (Test-Path -LiteralPath $upstreamRequirements -PathType Leaf) {
            $requirementsPath = Join-Path $Root "upstream-requirements.txt"
            Copy-Item -LiteralPath $upstreamRequirements -Destination $requirementsPath -Force
        }
        $target = Join-Path $Root "src"
        if (Test-Path -LiteralPath $target) {
            if (!$Force) { throw "Copisteria src already exists at $target; pass -Force to replace it." }
            Remove-Item -LiteralPath $target -Recurse -Force
        }
        Move-Item -LiteralPath $source -Destination $target
        Write-Host "Copisteria $Version source ready: $target"
    }
    finally {
        if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
    }
}
else {
    $existingRequirements = Join-Path $Root "upstream-requirements.txt"
    if (Test-Path -LiteralPath $existingRequirements -PathType Leaf) { $requirementsPath = $existingRequirements }
}

if (!$SkipDependencies) {
    $uv = Get-UvExecutable
    Write-Host "Installing Copisteria Python dependencies into $Python with uv"
    if ($requirementsPath) {
        & $uv pip install --python $Python -r $requirementsPath
        if ($LASTEXITCODE) { throw "Could not install Copisteria upstream requirements: $requirementsPath" }
    }
    else {
        & $uv pip install --python $Python numpy pillow scipy opencv-python
        if ($LASTEXITCODE) { throw "Could not install Copisteria base dependencies." }
    }
    & $Python -c "import torch, torchvision" 2>$null
    if ($LASTEXITCODE) {
        & $uv pip install --python $Python torch torchvision --index-url $TorchIndexUrl --extra-index-url https://pypi.org/simple --index-strategy unsafe-best-match
        if ($LASTEXITCODE) { throw "Could not install torch/torchvision from $TorchIndexUrl" }
    }
    & $Python -c "import cv2, numpy, PIL, scipy, torch, torchvision"
    if ($LASTEXITCODE) { throw "Copisteria Python dependencies are incomplete in $Python" }
}

if (!$SkipWeights) {
    $models = Join-Path $Root "models"
    Assert-File (Join-Path $models "yolo_v7_taxonomy.json") "COPISTERIA_TAXONOMY_MISSING"
    $evidence = Join-Path $models "evidence-2m.pt"
    $detector28m = Join-Path $models "small/v7_obj-recall-30m_best.pt"
    $detector2m = Join-Path $models "small/v7_obj-recall_best.pt"
    Get-RemoteFile -Url $EvidenceUrl -Destination $evidence
    Get-RemoteFile -Url $Detector28mUrl -Destination $detector28m
    Get-RemoteFile -Url $Detector2mUrl -Destination $detector2m
    Assert-File $evidence "COPISTERIA_WEIGHT_MISSING"
    Assert-File $detector28m "COPISTERIA_WEIGHT_MISSING"
    Assert-File $detector2m "COPISTERIA_WEIGHT_MISSING"
    Assert-Hash $evidence $EvidenceSha256 "evidence-2m.pt"
    Assert-Hash $detector28m $Detector28mSha256 "v7_obj-recall-30m_best.pt"
    Assert-Hash $detector2m $Detector2mSha256 "v7_obj-recall_best.pt"
    Write-Host "Copisteria model weights ready under $models"
}

Write-Output "Copisteria $Version (source $SourceCommit) staged at $Root"
Write-Output "Next: set COPISTERIA_ROOT=$Root (or rely on the default .tools/copisteria lookup)."
Write-Output "Next: set COPISTERIA_DEVICE=cpu (or another torch device) and COPISTERIA_DETECTOR=28m (or 2m)."
Write-Output "Next: run the pipeline with --engine copisteria. Audiveris remains the default engine."
Write-Output "The runtime Python must be $Python and contain torch/torchvision plus the Copisteria source at $Root/src."
