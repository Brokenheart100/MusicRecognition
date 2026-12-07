# 检查并补齐"跑识别"所需的运行时：Audiveris、Poppler、字体和 Python 依赖。
# 不下载大件工具，只做校验和收尾；下载由 setup.ps1 和各自的 provision 脚本负责。
# 安装预编译 Java 适配器并跑 preflight 自检；需要重编译时加 -RebuildAdapter。
param([string]$Python = '', [switch]$WithOpenCV, [string]$PopplerDirectory = '', [string]$Font = 'C:/Windows/Fonts/seguisym.ttf', [switch]$RebuildAdapter, [string]$AdapterArchive = '')
$ErrorActionPreference = 'Stop'
# 仓库根目录（本脚本位于 scripts/setup，向上两级）。
$root = (Resolve-Path "$PSScriptRoot/../..").Path
# 没传 -Python 就用项目内置环境：Windows 在 Scripts 下，Linux 在 bin 下。
if (!$Python) { $Python = Join-Path $root $(if ($IsWindows) { '.tools/poc-python/Scripts/python.exe' } else { '.tools/poc-python/bin/python' }) }
# Audiveris 是可执行目录；适配器预编译后只需要它自带的 Java 运行时。
$app = Join-Path $root '.tools/audiveris/Audiveris'
$java = Join-Path $app 'runtime/bin/java.exe'
# 缺工具就直接报错，提示先运行 provision 脚本；不在这里偷偷下载。
if (!(Test-Path -LiteralPath $java)) { throw 'Provision the pinned P0 Audiveris tools first; see tests/acceptance/README.md.' }
# 试导入关键 Python 库，缺哪个就说明依赖没装好。
& $Python -c 'import PIL,numpy,pypdf,reportlab,fontTools'
if ($LASTEXITCODE) { throw 'Install scripts/setup/requirements.txt in the selected Python environment.' }
# 只有明确要求 OpenCV 时才检查它，它是可选能力。
if ($WithOpenCV) {
    & $Python -c 'import cv2; print("Optional OpenCV ready:", cv2.__version__)'
    if ($LASTEXITCODE) { throw 'Install scripts/setup/requirements-opencv.txt to enable Adaptive preprocessing.' }
}
# Poppler 负责把 PDF 每页转成图片，识别前必须能调用 pdftoppm。
$projectPoppler = Join-Path $root '.tools/poppler'
$projectRenderer = Join-Path $projectPoppler 'bin/pdftoppm.exe'
# 没指定 Poppler 目录、或项目内还没有时，进入查找/安装流程。
if ($PopplerDirectory -or !(Test-Path -LiteralPath $projectRenderer)) {
    if (!$PopplerDirectory) {
        # 先看系统 PATH 里有没有 pdftoppm，有就直接复用。
        $renderer = Get-Command pdftoppm -ErrorAction SilentlyContinue
        if ($renderer) { $PopplerDirectory = Split-Path (Split-Path $renderer.Source) }
        # Windows 上没有就调用 provision-poppler.ps1 下载到 .tools。
        elseif ($IsWindows) {
            & "$PSScriptRoot/provision-poppler.ps1"
            $PopplerDirectory = $projectPoppler
        }
        # 其它系统必须显式传入便携版 Poppler 目录。
        else { throw 'Supply -PopplerDirectory <portable Poppler Library folder containing bin/pdftoppm>.' }
    }
    $PopplerDirectory = (Resolve-Path -LiteralPath $PopplerDirectory).Path
    # 指定目录必须真的含 bin/pdftoppm.exe，否则后面识别会失败。
    if (!(Test-Path -LiteralPath (Join-Path $PopplerDirectory 'bin/pdftoppm.exe'))) {
        throw '-PopplerDirectory must contain bin/pdftoppm.exe and its runtime DLLs.'
    }
    if ($PopplerDirectory -ne $projectPoppler) {
        New-Item -ItemType Directory -Force $projectPoppler | Out-Null
        # 复制到项目内，让运行时不再依赖外部目录。
        Get-ChildItem -LiteralPath $PopplerDirectory | Copy-Item -Destination $projectPoppler -Recurse -Force
    }
}
# Java 适配器（导出 OMR 结果）的 .class 输出目录。
$classes = Join-Path $root '.tools/poc-classes'
New-Item -ItemType Directory -Force $classes | Out-Null
# 适配器使用仓库里预编译好的压缩包，运行时不再要求 JDK。
$adapterManifestPath = Join-Path $PSScriptRoot 'audiveris-adapter.json'
if ($RebuildAdapter) {
    & "$PSScriptRoot/build-audiveris-adapter.ps1"
    if ($LASTEXITCODE) { throw 'Java adapter build failed.' }
}
if (!(Test-Path -LiteralPath $adapterManifestPath)) { throw 'Adapter manifest is missing; run scripts/setup/build-audiveris-adapter.ps1.' }
$adapterManifest = Get-Content -LiteralPath $adapterManifestPath -Raw | ConvertFrom-Json
$archivePath = if ($AdapterArchive) { $AdapterArchive } else { Join-Path $root $adapterManifest.artifact }
if (!(Test-Path -LiteralPath $archivePath)) { throw "Adapter archive is missing: $archivePath" }
$actualHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualHash -ne $adapterManifest.sha256) { throw "Adapter archive SHA256 mismatch: $archivePath" }
$sourcePath = Join-Path $root $adapterManifest.source
if (!(Test-Path -LiteralPath $sourcePath)) { throw "Adapter source is missing: $sourcePath" }
$sourceHash = (Get-FileHash -LiteralPath $sourcePath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($sourceHash -ne $adapterManifest.sourceSha256) { throw 'Adapter source changed; rebuild the precompiled adapter.' }
# 解压到暂存目录，校验清单后再替换 .tools/poc-classes 中的适配器。
$extractRoot = Join-Path $root ('.tools/adapter-extract-' + [Guid]::NewGuid().ToString('N'))
try {
    Expand-Archive -LiteralPath $archivePath -DestinationPath $extractRoot -Force
    foreach ($classFile in @($adapterManifest.classes)) {
        if (!(Test-Path -LiteralPath (Join-Path $extractRoot $classFile))) { throw "Adapter archive is missing: $classFile" }
    }
    $target = Join-Path $classes 'musicrecognition'
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
    Copy-Item -LiteralPath (Join-Path $extractRoot 'musicrecognition') -Destination $classes -Recurse -Force
    # 固定 ZIP 时间戳会让 class 显得比源码旧；以安装时间绕过误判。
    (Get-Item -LiteralPath (Join-Path $target 'poc/ExportNotes.class')).LastWriteTime = Get-Date
} finally {
    if (Test-Path -LiteralPath $extractRoot) { Remove-Item -LiteralPath $extractRoot -Recurse -Force }
}
# 跑一次 preflight，逐项确认工具、字体和 Python 库都能用。
& $Python "$root/scripts/runtime/preflight.py" --root $root --pdftoppm $projectRenderer --font $Font
if ($LASTEXITCODE) { throw 'Recognition dependency validation failed.' }
Write-Output "Recognition runtime ready: $Python. AppHost defaults to .tools/poc-python; explicit overrides remain supported."
