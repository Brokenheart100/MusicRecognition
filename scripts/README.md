# 工程脚本

此目录只放正式运行工具与环境准备。测试 / 验收入口见 [tests/README.md](../tests/README.md)，质量评估见 [tools/evaluation/README.md](../tools/evaluation/README.md)。

| 目录 | 用途 |
| --- | --- |
| `runtime/` | Worker / API 调用的 Python 工具、PDF 坐标和标注模块、音高校验、Audiveris Java 适配器源码 |
| `setup/` | 项目 Python 环境、固定依赖、便携 Audiveris / JDK 准备、预编译适配器打包和启动前检查 |
| `local/` | 本机 P1 识谱栈：原生 API / Worker、Nuxt 和只用于 PostgreSQL 的 Docker 容器 |
| `release/` | P4 每用户安装、更新、回滚、卸载和离线 bundle 工具；自测见 verify-release-tools.ps1 |
| `ops/` | Compose 停写备份、隔离恢复和默认只预览的过期数据清理 |

```powershell
# 初次准备；可复用自己的便携 Poppler
pwsh -File scripts/setup/setup.ps1 -PopplerDirectory C:/tools/poppler/Library
# 可选 OpenCV：图像预处理 + 漏认谱号视觉补检
pwsh -File scripts/setup/setup.ps1 -WithOpenCV
# 已装好依赖，只安装预编译适配器并检查环境
pwsh -File scripts/setup/prepare.ps1
```

Python 虚拟环境和依赖由 `uv` 创建/安装；脚本会在 PATH 或用户目录的 `~/.local/bin` 查找 `uv`（当前验证版本 0.14.0）。

## 本地 Audiveris 引擎（P0）

`bootstrap-audiveris.ps1` 只准备独立的 Audiveris 5.11.0 引擎目录，不安装 JDK、不修改系统 PATH，也不上传用户文件。

```powershell
# 只校验清单和现有依赖，不下载/安装
pwsh -File scripts/setup/bootstrap-audiveris.ps1 -ValidateOnly

# 下载或复用缓存，校验 SHA256/大小，管理式解压到 %LOCALAPPDATA%\MusicRecognition\engines\audiveris\5.11.0
pwsh -File scripts/setup/bootstrap-audiveris.ps1

# 使用已有 MSI（离线/内网）
pwsh -File scripts/setup/bootstrap-audiveris.ps1 -OfflineMsi .tools/Audiveris-5.11.0-windowsConsole-x86_64.msi

# 复用已有 Audiveris 安装；仍校验文件和版本
pwsh -File scripts/setup/bootstrap-audiveris.ps1 -ExistingEngineRoot C:/path/to/Audiveris

# 强制重新安装；旧目录先备份，成功后删除，失败回滚
pwsh -File scripts/setup/bootstrap-audiveris.ps1 -Force
```

- 清单：`scripts/setup/audiveris-engine.json`；固定 5.11.0、Windows x64、官方 MSI URL、SHA256、85,062,430 字节。
- 参数：`-ManifestPath`、`-InstallRoot`、`-CacheDirectory`、`-ExistingEngineRoot`、`-OfflineMsi`、`-Force`、`-ValidateOnly`、`-TimeoutSec`。
- 默认缓存：`%LOCALAPPDATA%\MusicRecognition\cache\audiveris\5.11.0`。
- 输出 JSON；失败退出码 1，`code` 字段用于自动化。
- 这是 P0 引擎 POC；完整本地 Runner 见「本地识谱 Runner（AppHost 开发态 / 安装态）」。预编译适配器已完成；干净 Windows VM、失败回滚和只读/磁盘不足测试仍待完成。方案与验收见 [本地 Audiveris 方案](../docs/local/local-audiveris-bootstrap.md)。

## 预编译 Java 适配器

`build-audiveris-adapter.ps1` 用项目 `.tools/jdk25` 编译 `runtime/ExportNotes.java`，生成固定 ZIP 时间戳的 `setup/artifacts/audiveris-adapter-1.0.0.zip`，并把源码/产物 SHA256 写入 `setup/audiveris-adapter.json`。运行时用户不需要 JDK 25。

```powershell
# 仅在修改 ExportNotes.java 或升级 Audiveris 后重新打包
pwsh -File scripts/setup/build-audiveris-adapter.ps1

# 安装 ZIP 中的适配器并检查运行时；不会要求 javac
pwsh -File scripts/setup/prepare.ps1

# 用指定 ZIP 覆盖安装（离线/回滚）
pwsh -File scripts/setup/prepare.ps1 -AdapterArchive D:/packages/audiveris-adapter-1.0.0.zip
```

- 产物：`setup/artifacts/audiveris-adapter-1.0.0.zip`，SHA256 `653c8301...`；当前包含 3 个 class。
- `prepare.ps1` 同时校验 ZIP SHA256 和源码 SHA256，解压到 `.tools/poc-classes` 后刷新预检时间戳。
- 需要 JDK 时仅构建机需要；运行机只要求 Audiveris 自带 `runtime/bin/java.exe`。

## 本地运行时（P0 staging）

`bootstrap-local-runtime.ps1` 把引擎、Python、Poppler、字体和适配器集中到每用户目录；AppHost 的 LocalRuntime 模式（`LocalRuntime__Enabled=true`）和安装版启动器读取 `runtime.json` 并注入 API / Worker。

```powershell
# 默认 %LOCALAPPDATA%\MusicRecognition\runtime
pwsh -File scripts/setup/bootstrap-local-runtime.ps1

# 离线 MSI + 已有 Poppler，适合内网/代理环境
pwsh -File scripts/setup/bootstrap-local-runtime.ps1 `
  -OfflineMsi .tools/Audiveris-5.11.0-windowsConsole-x86_64.msi `
  -PopplerDirectory .tools/poppler

# 只校验已有 runtime.json 和必需文件
pwsh -File scripts/setup/bootstrap-local-runtime.ps1 -ValidateOnly
```

目录：`engines/audiveris/5.11.0/`、`python/`、`poppler/`、`fonts/seguisym.ttf`、`adapter/classes/`、`runtime.json`。失败输出 `code` 并退出 1；`-SkipEngine/-SkipPython/-SkipPoppler/-SkipFont/-SkipAdapter` 可分段重试。

**离线/代理：**
- MSI：用 `-OfflineMsi` 指向已下载的官方文件；仍校验 SHA256。
- Poppler：用 `-PopplerDirectory` 复用现成目录，或先运行 `provision-poppler.ps1 -Destination <dir> -CacheDirectory <dir>`。
- 适配器：把 `setup/artifacts/audiveris-adapter-1.0.0.zip` 随安装包分发，`prepare.ps1 -AdapterArchive` 或本地 runtime 的 adapter 阶段解压。
- Python 依赖：`uv` 默认访问 PyPI；内网可先预置 wheel 缓存或通过 `UV_INDEX_URL` 等环境变量配置镜像（脚本当前未内置镜像参数）。
- 代理：PowerShell 和 `uv` 均读取 `HTTP_PROXY`/`HTTPS_PROXY` 环境变量；当前脚本不弹代理设置，需在启动前设置环境变量。

NuGet 依赖仍使用根目录集中管理；Python 基础 / 可选 OpenCV 清单分别为 `setup/requirements.txt`、`setup/requirements-opencv.txt`。`.tools/poc-python`、`.tools/poc-classes` 和 Java 包名 `musicrecognition.poc` 保留兼容，目录名称不代表测试依赖。处理上传文件时不下载或安装工具。

## 可选 Copisteria 引擎

第二引擎默认不启用；固定上游 1.3.4 源码与权重后，通过 `COPISTERIA_ROOT`（默认 `.tools/copisteria`）查找。独立准备脚本 `pwsh -File scripts/setup/bootstrap-copisteria.ps1 -Python <Python 3.12+>` 使用 uv 安装依赖并下载固定权重；当前机器已在 `.tools/poc-python`（Python 3.14.7）安装 torch 2.13.0+cu130、torchvision 0.28.0+cu130、scipy 1.18.1，用户环境 `COPISTERIA_DEVICE=cuda`，并在 `.tools/copisteria` 放置源码与权重。完整用法、输出映射、校验与第一阶段限制见 [Copisteria 可选识别引擎](../docs/recognition/copisteria.md)。

## 本地识谱 Runner（AppHost 开发态 / 安装态）

开发态已统一到 `MusicRecognition.AppHost`，不再维护独立的 `scripts/local/start-local.ps1`。默认 `aspire start` 使用仓库 `.tools` 和 `output/backend`；需要与安装版一致的每用户 runtime、并启用本机引擎管理接口（`/api/local/engine`）时，打开 AppHost 的 LocalRuntime 模式：

```powershell
# 可选：首次准备 runtime（%LOCALAPPDATA%\MusicRecognition\runtime）
$env:LocalRuntime__Enabled = 'true'
# runtime 缺失或校验失败时允许 AppHost 先运行 bootstrap-local-runtime.ps1 -WithOpenCV
$env:LocalRuntime__Bootstrap = 'true'

# 可选覆盖：runtime 根、数据根、识别超时（默认 1800 秒）
$env:LocalRuntime__RuntimeRoot = '...'
$env:LocalRuntime__DataRoot = '...'
$env:LocalRuntime__TimeoutSeconds = '1800'

$appHost = 'MusicRecognition.AppHost/MusicRecognition.AppHost.csproj'
aspire start --apphost $appHost --non-interactive
```

- LocalRuntime 模式读取并校验 `runtime.json`：引擎/Java、adapter classes/ExportNotes.class、Python、Poppler、字体都必须存在；随后把路径注入 API/Worker，并设置 `LocalHost__Enabled=true`、`LocalHost__RuntimeRoot`、`LocalHost__SetupScript`。
- 默认数据根为 `%LOCALAPPDATA%\MusicRecognition\local`；端口由 Aspire 分配，用 `aspire describe` 查看；PostgreSQL 由 Aspire 的 Docker 资源管理。
- 配置项位于 `MusicRecognition.AppHost/appsettings.Development.json`；LocalRuntime 关闭时保持普通开发行为，不启用 `/api/local/engine`。
- 本机安装版（bundle）继续使用独立启动器：`scripts/release/start-local.bundle.ps1`（安装后为 `scripts/local/start-local.ps1`）与 `scripts/local/stop-local.ps1`。它们运行发布产物和 bundled runtime，不依赖 .NET SDK/Aspire，详见 [本地分发文档](../docs/local/local-distribution.md)。
- 已知限制：本机模式下识谱占用本机 CPU；`prepare` 等短操作可能记录 0 CPU / 0 内存；干净 Windows VM 和重新排版 PDF 导出尚未验证。

验收记录与 P1/P3 清单见 [本地 Audiveris 方案](../docs/local/local-audiveris-bootstrap.md)。

## 本地 Agent（P2）

`MusicRecognition.Agent` 是服务端协调模式的客户端：它不连接数据库，只通过 `/api/agent/*` 注册设备、领取单页任务、下载原谱、在本机运行 P0/P1 runtime，并上传 snapshot、标注、metrics、标注 PDF 和 MXL。服务端必须显式启用 Agent：

```powershell
$env:Agent__Enabled = 'true'
$env:Agent__EnrollmentToken = '<16..200 字符的部署密钥>'
$env:Agent__ExpectedEngine = 'Audiveris 5.11.0'
$env:Agent__LeaseSeconds = '300'       # 30..3600
# 可选：MaxConcurrentTasksPerDevice=1、MaxActiveTasksPerOwner=2、MaxActiveTasks=8
```

AppHost 的默认开发模式只启动 API/Worker/Web，不会自动打开 Agent 协调；P2 验收时单独用 5090 端口和独立数据库启动 API。Agent 运行示例：

```powershell
dotnet build MusicRecognition.slnx
dotnet run --project MusicRecognition.Agent -- `
  --server http://127.0.0.1:5090 `
  --enrollment-token $env:MUSICRECOGNITION_AGENT_ENROLLMENT_TOKEN `
  --runtime-root "$env:LOCALAPPDATA\MusicRecognition\runtime" `
  --once
```

- 参数：`--server`、`--enrollment-token`、`--name`、`--owner`、`--runtime-root`、`--repository-root`、`--state`、`--workspace`、`--interval`（1–300 秒）、`--timeout`（10–1800 秒）、`--once`；`--help` 查看全部。
- 首次注册后设备凭据保存在 `--state` 目录（默认 `%LOCALAPPDATA%\MusicRecognition\agent`）；服务器只保存 token 的 SHA-256。运行工作区默认在 state 下的 `work/`。
- 任务只允许单页、首次识别且未完成；领取后必须按 `heartbeatSeconds` 心跳，租约默认 300 秒。取消由心跳返回，Agent 会终止本地工具进程并上报 `agent-cancelled`。
- 服务端校验上传哈希、产物结构、notes/annotations 对应关系、metrics 和引擎版本；错误会返回 400/422，任务不会被标记完成。错误码 `agent-offline/upload-failed/lease-lost/agent-timeout` 回队列，其它错误进失败。
- 离线语义：服务器是唯一权威。每次领取清空本次 staging 并重新下载原谱；断网或失去租约后任务回 `Queued`，本地未上传产物不会覆盖服务端结果；当前没有离线队列。
- 限制：Windows 单页任务；未接入账号体系，EnrollmentToken 和反向代理 TLS 由部署方负责；租约回收只在 API 进程运行。验收记录见 [本地 Audiveris 方案](../docs/local/local-audiveris-bootstrap.md)。

## 本机引擎管理（P3）

`LocalRuntime__Enabled=true` 模式下的 AppHost 会设置 `LocalHost__Enabled=true`，设置页的本机引擎区通过 `/api/local/engine` 提供状态、下载和修复入口。没有 `LocalHost` 的远端 API 或默认开发模式不注册这些接口，设置页会显示接口不可用。

- 状态：`GET /api/local/engine` 返回 `ready|missing|incomplete|unsupported`、引擎/适配器/Python/Poppler 版本和依赖检查；`POST /api/local/engine/recheck` 重新读取 runtime。
- 安装：`POST /api/local/engine/provision` 支持 `auto`、`repair`、`existing`；请求体可带 `proxy`，只写入安装子进程的 `HTTP_PROXY`/`HTTPS_PROXY`，不落盘。已有安装要求填写 Audiveris 根目录。
- 存储：`GET /api/local/engine/storage` 返回缓存和日志的字节数/文件数；`POST /api/local/engine/storage/cleanup` 清理下载缓存和 `logs/*.log`，正在写入的日志可能因占用而保留。
- 限制：只允许本机回环地址；界面不展示本机路径、下载链接或令牌。混合模式登录、设备绑定和同步尚未实现；本地历史保存在浏览器 localStorage，但已记录 Queued/Processing/Ready/Failed 等状态，并可对失败或取消的任务直接重试。

验收记录见 [本地 Audiveris 方案](../docs/local/local-audiveris-bootstrap.md)。

## 本地分发（P4）

scripts/release/ 提供不含管理员的每用户安装、完整包更新、回滚和卸载。命令与安全边界见 [本地分发文档](../docs/local/local-distribution.md)。

```powershell
# 构建 0.1.0 完整包（publish API/Worker/Agent + Nuxt production build）
pwsh -File scripts/release/build-local-bundle.ps1 -Version 0.1.0 -Zip

# 安装到 %LOCALAPPDATA%\MusicRecognition（不要求管理员；交互时回车用默认，或 -Browse 选择其他目录）
pwsh -File scripts/release/install-local.ps1 -BundlePath output/local-release/MusicRecognition-0.1.0-win-x64.zip

# 自定义安装位置（跳过询问）
pwsh -File scripts/release/install-local.ps1 -BundlePath <bundle-or-zip> -InstallRoot D:/Apps/MusicRecognition

# 从 release manifest 更新；url 失败时按 mirrors 回退
pwsh -File scripts/release/update-local.ps1 -ManifestPath D:/release/MusicRecognition-0.1.0-win-x64-release.json

# 回滚到 state.previous 记录的上一版本
pwsh -File scripts/release/update-local.ps1 -Rollback

# 卸载；默认保留 local/ 数据和 runtime/
pwsh -File scripts/release/uninstall-local.ps1
```

- 自测：`pwsh -File scripts/release/verify-release-tools.ps1`，2026-12-08 P6 本机 15/15 通过（191 秒）；覆盖安装/幂等/安装后 launcher 状态/篡改拒绝/未签名拒绝/镜像回退/离线更新/手动回滚/新版本启动失败自动回滚/卸载保留与清理。
- 路径布局：`scripts/lib/layout.ps1` 是 PowerShell 侧的唯一默认路径来源；C# 对应 `MusicRecognition.Infrastructure/Configuration/Layout/`。`tests/layout/layout-cases.json` 由两边共用。
- 布局验证：`pwsh -File tests/layout/verify-layout.ps1`（37 checks）和 `pwsh -File tests/layout/verify-launcher-errors.ps1`（12 checks）；`state.json` 的 `installRoot` 只作诊断，不作为解析依据。
- 默认构建是 framework-dependent、未签名；没有证书，SmartScreen 和发布者身份未验收。签名用 `-Sign -SignCertificate`，安装/更新可用 `-RequireSignature` 强制。
- 真实构建：2026-12-06 用 dotnet publish + Nuxt production build 生成 0.1.0 bundle，加入启动失败自动回滚、许可证正文和文档后重建最终 unsigned 包为 762 个文件、55,763,473 字节，zip 19,588,712 字节、SHA256 e16e53dcef6515d81aae271437f3fdadfcbab847dd3225111b36e7a9102cd6c6；在临时安装根完成 762 文件安装、launcher 状态检查（ready/unsigned）、LICENSES 9 个文件核对和卸载。scripts/local/stop-local.ps1 还增加了按监听端口回收 npm 子进程的兜底。 P5 加固后重新构建最终 unsigned 包为 764 个文件、55,869,601 字节，zip 19,642,947 字节、SHA256 656d2bfd9bfe80bdd017da8f8b08de521b4a6425843606e660a0a3fe9412cb77，包内加入 docs/privacy.md 与 docs/release-signing.md，并复验安装、launcher 和卸载。
- 远程引擎清单：`scripts/setup/resolve-engine-manifest.ps1` 要求 HTTPS URL 加固定的 64 位 SHA256，校验清单后才能供 `bootstrap-local-runtime.ps1`/P3 安装使用；不是自动刷新。
- 未完成：GB 级 runtime 打包、签名、增量更新、自动更新 UI；项目自身 LICENSE、字体再分发、Poppler 原生 DLL/Java JAR/npm 的逐项审计仍待确认。

## 安全、隐私与签名（P5）

- 执行范围：`ToolEngine` 只运行 `scripts/runtime/pipeline.py` 和 `document.py`，脚本路径必须落在仓库 `scripts/runtime`；本机引擎安装只运行配置的 `scripts/setup/bootstrap-local-runtime.ps1`，普通用户不能提交任意脚本或参数。
- 下载：引擎清单只接受 HTTPS 加固定 64 位 SHA256；Audiveris MSI、适配器 ZIP、Poppler 和 JDK 都有固定摘要，错误摘要或 HTTP 会被拒绝。
- 路径：本机引擎的受管文件必须在 runtime 根内，适配器要求 `classSha256` 与 `ExportNotes.class` 一致；缓存/日志跳过 reparse point；任务源文件固定为 `source.<ext>`。
- 本机接口：`/api/local/engine` 和 Nuxt 代理只接受回环地址；本机开发/安装版 Web 只应监听回环地址，生产/远端部署不映射这些接口。API `/api` 与 Nuxt 页面都返回 nosniff、DENY、same-origin 和 Permissions-Policy，API 额外返回 CSP。
- 日志：`LogRedaction` 把仓库/数据/runtime 根替换为 `<root>`、其它绝对路径替换为 `<path>`、`token=`/`password=` 替换为 `***`；新增异常日志不再直接传异常对象。
- 遥测：默认不配置 OTLP 端点；宿主显式设置 `OTEL_EXPORTER_OTLP_ENDPOINT` 时导出 OTLP（Aspire Dashboard 走这条路径）。
- 产物上传：只允许 5 个固定文件名，上传阶段校验大小、哈希、JSON/PDF/ZIP 魔数，完成阶段再校验结构、页几何、音符和版本。
- 文档：[隐私说明](../docs/operations/privacy.md)、[代码签名与 SmartScreen 评估](../docs/operations/release-signing.md)、[第三方许可证](../THIRD-PARTY-NOTICES.md) 和 [LICENSES](../LICENSES/)。
- 未完成：代码签名证书、项目自身 LICENSE、`seguisym.ttf` 再分发、Poppler 原生 DLL/Java JAR/npm 逐项审计；Python 依赖按精确版本安装但没有 `--require-hashes`。

## 测试与验收（P6）

2026-12-06 在本机 Windows 11 普通用户环境执行，详细记录见 [本地 Audiveris 方案](../docs/local/local-audiveris-bootstrap.md) 的 P6 记录。

- 安装矩阵：P5 包安装到短路径、中文/空格路径和 163 字符长路径，均 769 files、约 56.08 MB、27.6–28.3 秒，launcher ready，卸载成功；只读安装根会安全失败但返回 `UNEXPECTED_ERROR`。
- 冷启动和健康检查：完整本机栈 26,373 ms 到 ready；1 TiB 低磁盘阈值和只读 DataRoot 都让 `/health` 返回 503。
- 引擎故障：版本 9.9.9 显示 version warning，缺 `Audiveris.exe`/ExportNotes.class 显示 missing，恢复后 ready。
- 取消：5,458 ms 完成 Queued→Cancelling→Cancelled。
- 2-CPU：minuet 单任务 40,997 ms，识别 37.0 秒，CPU 49.5 秒，内存峰值 1,222 MiB；两任务并发总 76,602 ms，峰值约 1,280 MiB，符合单 Worker 串行。
- 崩溃恢复：杀掉 Worker 后任务不再等 Hangfire 10 分钟锁；改用 PostgreSQL advisory lock 后 Ready、attempts=2、revision=1，重跑识别 28.0 秒。
- 混合模式：协议级租约过期回 Queued、再次 claim、重复上传幂等和同名不同内容 409 已通过；完整 Agent 识谱链路被当前主机 ACL 阻塞，未在本轮重新通过。
- 覆盖：9 项中 4 项完整通过、3 项部分通过、2 项未做；干净 VM、中文用户名、真实低磁盘安装、代理/下载中断、独立服务器基线、签名 SmartScreen/杀毒实测仍未完成。

测试运行器与验证 / 评估脚本的固定依赖在 `setup/requirements-test.txt`，用 `setup.ps1 -WithTestTools` 安装，不进入运行时镜像。

Windows 下，`prepare.ps1` 找不到项目副本和 PATH 中的 Poppler 时，会调用 `provision-poppler.ps1`，下载并验证固定 26.07.0 发布包（约 42 MB），恢复完整 bin / DLL / etc / share 到 `.tools/poppler`。也可直接运行 `pwsh -File scripts/setup/provision-poppler.ps1` 修复部分缺失的安装。此动作仅发生在显式环境准备期间，Worker 启动检查不自动下载工具。

漏认谱号的视觉补检与可选大模型抽查见 [谱号补检](../docs/recognition/clef-review.md)。视觉补检需要 OpenCV；没装时跳过，不会自动修正。
