# 编译并打包 Java 适配器，供未安装 JDK 的机器直接复用。
# 输出 scripts/setup/artifacts/audiveris-adapter-<version>.zip 和 scripts/setup/audiveris-adapter.json。
[CmdletBinding()]
param(
    [string]$Version = '1.0.0',
    [string]$JdkHome = '',
    [string]$OutputDirectory = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$root = (Resolve-Path "$PSScriptRoot/../..").Path
$app = Join-Path $root '.tools/audiveris/Audiveris'
$source = Join-Path $root 'scripts/runtime/recognition/ExportNotes.java'
$artifacts = if ($OutputDirectory) { $OutputDirectory } else { Join-Path $PSScriptRoot 'artifacts' }
$manifestPath = Join-Path $PSScriptRoot 'audiveris-adapter.json'

if (!(Test-Path -LiteralPath $app)) { throw "Audiveris app directory not found: $app" }
if (!(Test-Path -LiteralPath $source)) { throw "Adapter source not found: $source" }

# 优先使用项目锁定的 JDK；没有时允许本机 javac，方便维护者重新打包。
if (!$JdkHome) {
    $pinned = Join-Path $root '.tools/jdk25/jdk-25.0.4.1+1'
    if (Test-Path -LiteralPath (Join-Path $pinned 'bin/javac.exe')) { $JdkHome = $pinned }
}
if ($JdkHome) {
    $javac = Join-Path $JdkHome 'bin/javac.exe'
    if (!(Test-Path -LiteralPath $javac)) { $javac = Join-Path $JdkHome 'bin/javac' }
} else {
    $cmd = Get-Command javac -ErrorAction SilentlyContinue
    if ($cmd) { $javac = $cmd.Source }
}
if (!$javac -or !(Test-Path -LiteralPath $javac)) {
    throw 'javac was not found. Install the pinned JDK or pass -JdkHome.'
}

New-Item -ItemType Directory -Force -Path $artifacts | Out-Null
$stage = Join-Path $root ('.tools/adapter-build-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $stage | Out-Null
try {
    # 用 Audiveris 自带库编译；--release 25 保证目标 JRE 能直接运行。
    & $javac --release 25 -encoding UTF-8 -cp "$app/app/*" -d $stage $source
    if ($LASTEXITCODE) { throw 'Java adapter compilation failed.' }

    $classFiles = @(Get-ChildItem -LiteralPath $stage -Recurse -Filter '*.class' | Sort-Object FullName)
    if (!$classFiles.Count) { throw 'Compilation produced no class files.' }
    $required = @('musicrecognition/poc/ExportNotes.class')
    foreach ($requiredFile in $required) {
        if (!(Test-Path -LiteralPath (Join-Path $stage $requiredFile))) {
            throw "Compilation is missing required class: $requiredFile"
        }
    }

    $artifactName = "audiveris-adapter-$Version.zip"
    $artifactPath = Join-Path $artifacts $artifactName
    if (Test-Path -LiteralPath $artifactPath) { Remove-Item -LiteralPath $artifactPath -Force }

    # 固定 ZIP 内时间戳，让同一份源码重复打包得到相同哈希。
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::Open($artifactPath, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($file in $classFiles) {
            $relative = [System.IO.Path]::GetRelativePath($stage, $file.FullName).Replace('\', '/')
            $entry = $zip.CreateEntry($relative, [System.IO.Compression.CompressionLevel]::Optimal)
            $entry.LastWriteTime = [DateTimeOffset]::new(2000, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
            $input = [System.IO.File]::OpenRead($file.FullName)
            $output = $entry.Open()
            try { $input.CopyTo($output) } finally { $output.Dispose(); $input.Dispose() }
        }
    } finally {
        $zip.Dispose()
    }

    $artifactHash = (Get-FileHash -LiteralPath $artifactPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $sourceHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
    $relativeArtifact = [System.IO.Path]::GetRelativePath($root, $artifactPath).Replace('\', '/')
    $manifest = [ordered]@{
        schemaVersion = 1
        adapter = 'audiveris-export-notes'
        version = $Version
        engineVersion = '5.11.0'
        source = 'scripts/runtime/recognition/ExportNotes.java'
        sourceSha256 = $sourceHash
        artifact = $relativeArtifact
        sha256 = $artifactHash
        classes = @($classFiles | ForEach-Object { [System.IO.Path]::GetRelativePath($stage, $_.FullName).Replace('\', '/') })
    }
    $json = ($manifest | ConvertTo-Json -Depth 5) -replace "`r`n", "`n"
    [IO.File]::WriteAllText($manifestPath, $json + "`n", [Text.UTF8Encoding]::new($false))

    [pscustomobject]@{
        status = 'built'
        artifact = $artifactPath
        sha256 = $artifactHash
        manifest = $manifestPath
        classes = $manifest.classes
    } | ConvertTo-Json -Depth 5
} finally {
    if (Test-Path -LiteralPath $stage) {
        $resolved = Get-Item -LiteralPath $stage -Force
        $prefix = [System.IO.Path]::GetFullPath((Join-Path $root '.tools')) + [System.IO.Path]::DirectorySeparatorChar
        if ($resolved.FullName.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and
            $resolved.Name.StartsWith('adapter-build-')) {
            Remove-Item -LiteralPath $resolved.FullName -Recurse -Force
        }
    }
}
