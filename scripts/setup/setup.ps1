# 一键准备"第一次运行"所需的本机环境，Windows 首次安装时执行。
# 依次：建项目专用 Python 虚拟环境 → 装锁定版本依赖 → 下载校验 Audiveris/JDK
# → 准备 Poppler 等运行时。所有东西都放在仓库 .tools 下，不污染系统环境。
param([string]$Python = 'python', [switch]$WithOpenCV, [switch]$WithTestTools, [string]$PopplerDirectory = '', [string]$Font = 'C:/Windows/Fonts/seguisym.ttf')
$ErrorActionPreference = 'Stop'
# uv 负责创建/管理项目 Python 环境；本机验证版本 0.14.0，可从 PATH 或用户目录默认安装位置找到。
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
    throw 'uv is required (verified with uv 0.14.0). Install uv and make it available on PATH, for example: irm https://astral.sh/uv/install.ps1 | iex'
}
# 仓库根目录：脚本在 scripts/setup 下，向上两级就是仓库根。
$root = (Resolve-Path "$PSScriptRoot/../..").Path
# 项目专用 Python 环境放进仓库的 .tools 目录，方便整体删除或迁移。
$environmentPath = Join-Path $root '.tools/poc-python'
# Windows 的解释器在 Scripts 下，Linux/macOS 在 bin 下。
$projectPython = Join-Path $environmentPath $(if ($IsWindows) { 'Scripts/python.exe' } else { 'bin/python' })
$uv = Get-UvExecutable
if (!(Test-Path -LiteralPath $projectPython)) {
    & $uv venv --seed --clear --python $Python $environmentPath
    if ($LASTEXITCODE) { throw 'Could not create the project Python environment with uv.' }
}
# 普通安装与带 OpenCV 的安装使用不同依赖清单，OpenCV 是可选的图像增强能力。
$requirements = if ($WithOpenCV) { 'scripts/setup/requirements-opencv.txt' } else { 'scripts/setup/requirements.txt' }
& $uv pip install --python $projectPython -r (Join-Path $root $requirements)
if ($LASTEXITCODE) { throw 'Could not install the pinned recognition dependencies with uv.' }
# 测试运行器与验证 / 评估脚本的依赖单独安装，不进入 API / Worker 运行时镜像。
if ($WithTestTools) {
    & $uv pip install --python $projectPython -r (Join-Path $root 'scripts/setup/requirements-test.txt')
    if ($LASTEXITCODE) { throw 'Could not install the pinned test dependencies with uv.' }
}
# 下载并校验 Audiveris 与 JDK（识别引擎和它的 Java 运行环境）。
& "$PSScriptRoot/provision-tools.ps1" | Out-Null
# 校验 Poppler、字体、Java 适配器等运行时，并试编译一次。
& "$PSScriptRoot/prepare.ps1" -Python $projectPython -WithOpenCV:$WithOpenCV -PopplerDirectory $PopplerDirectory -Font $Font
Write-Output "Project Python ready: $projectPython. AppHost selects it by default."
