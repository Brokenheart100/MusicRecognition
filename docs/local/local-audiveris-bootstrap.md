# 本地 Audiveris 引擎 Bootstrap 计划

2026-12-06，状态：**P0 本机 POC 已完成，干净 VM/P1 未开始**。分支：**feat/local-audiveris-bootstrap**，基于 **main** 的 **f591f6c**。本文记录计划与本机验证结果；不修改 main，不触发生产部署。

> 2026-12-21 迁移：开发态 `scripts/local/start-local.ps1` 已删除并合并进 `MusicRecognition.AppHost` 的可选 LocalRuntime 模式（`LocalRuntime__Enabled=true`）；安装包仍使用 `scripts/release/start-local.bundle.ps1`（安装后为 `scripts/local/start-local.ps1`）。下文 P1/P3/P6 中的 start-local 命令保留为当时的历史验收记录。
>
> 2026-12-22 界面调整：识别设置和本机引擎管理已合并到 `/settings` 设置页，顶栏 CPU 入口和设置弹窗已移除；下文关于顶栏入口的浏览器验证保留为历史记录。

本文已扩展为完整的“用户调用自己 CPU”方案；完整清单见下方 **完整方案 Todo List**。

## 与“用户调用自己 CPU”方案的关系

本文是“用户调用自己 CPU”方案的 **P0 第一步**，不是完整改进过程。它先解决一个前置问题：用户机器上有没有可用的 Audiveris 引擎。

- **P0（本文详细）**：本地引擎 bootstrap、校验、探测、健康检查
- **P1（本文只列提纲）**：本地 Agent/桌面壳、任务领取、原谱下载、产物上传、鉴权与状态同步
- **P2（本文只列提纲）**：安装包、代码签名、自动更新、许可证与支持文档
- **非目标**：浏览器 WebAssembly 识谱；那需要重写 OMR 链路，不是本阶段

完整方案还需要任务协议、制品校验、版本同步和更新通道；这些不在本文的 P0 范围内。

## 背景与目标

2C2G 成都节点只适合部署验证，不适合正式识谱。B 方案把识谱算力放到用户本机：安装包保持较小，首次启动时由应用引导下载并校验 Audiveris 引擎，然后在本机运行识别。

目标：

- Windows 10/11 x64 用户无需预装 Java，无需管理员权限
- 从官方地址下载 Audiveris 5.11.0，校验后解压到用户目录
- 检测已有安装，支持修复、离线和版本校验
- 先做独立 POC，不接 UI；验证通过后再决定本地 Agent 或桌面壳

## 本阶段范围

**做：**

- 引擎清单、下载、SHA256 校验、解压、布局、探测、健康检查
- 干净 Windows 虚拟机验收
- 用公开样本跑通一次本地识谱

**不做：**

- 不修改服务器部署和 CI/CD
- 不修改 main
- 不先做完整桌面 UI 或任务同步协议
- 不做浏览器 WebAssembly 识谱

## 关键事实

- Windows 官方包：Audiveris-5.11.0-windowsConsole-x86_64.msi
- 官方地址：https://github.com/Audiveris/audiveris/releases/download/5.11.0/Audiveris-5.11.0-windowsConsole-x86_64.msi
- SHA256：5f1b4e96a12c53c7da426814b76e599363c4181e291855996e0a6878dda95f71
- MSI 内含 Java runtime；解压后至少检查 Audiveris.exe、runtime/bin/java.exe、app/audiveris.jar
- JDK 25 只用于编译项目 Java 适配器；桌面版应预编译适配器，不能要求用户安装 JDK
- 除 Audiveris 外还需要 Python 虚拟环境及固定依赖、Poppler、字体；OpenCV 可选
- 安装位置默认使用 %LOCALAPPDATA%\MusicRecognition，按用户安装，避免管理员权限和系统污染；交互安装可直接回车用默认，也可输入其他目录（-Browse 打开选择器）
- 识谱 runtime 默认使用 %LOCALAPPDATA%\MusicRecognition\runtime；安装版默认在 <InstallRoot>\runtime，可用 -RuntimeRoot 覆盖。应用安装布局由 scripts/lib/layout.ps1 与 C# Layout 共用，state.json 的 installRoot 只作诊断
- Audiveris 为 AGPL；优先引导用户从官方地址下载；如做镜像或再分发，先做许可证审查


## 完整方案 Todo List（以此为准）

> 这一节覆盖从架构决策、引擎、本地 Runner、任务协议、UI、打包到发布的全过程。

### 1. 产品与架构决策

- [ ] 选择首发形态：本地桌面版 A，还是本地 Agent + 服务器 B
- [ ] 明确服务器是否参与；若参与，只保留 API、数据库和结果存储
- [ ] 定义原谱、中间文件和产物的数据流与保留策略
- [ ] 明确隐私边界：原谱是否上传，日志是否包含路径或文件名
- [ ] 首发平台确定为 Windows 10/11 x64；macOS/Linux 暂不承诺
- [ ] 选择本地数据库：随包 PostgreSQL、SQLite，或纯文件
- [ ] 确定每用户安装、无管理员权限的安装方式
- [ ] 确定更新策略：应用内更新、离线包、版本兼容窗口
- [ ] 确定 Audiveris AGPL 合规方式和再分发边界
- [ ] 写出 M1 的验收标准和失败标准

### 2. 里程碑

| 里程碑 | 内容 | 完成标志 |
| --- | --- | --- |
| M0 | 架构决策 | 明确 A/B、服务器职责、数据流、首发平台 |
| M1 | 引擎 POC | 干净 Windows 能下载、校验、解压、检测并跑样例 |
| M2 | 本地端到端 | 本机完成 PDF 到标注 PDF/MusicXML，不依赖服务器 |
| M3 | 混合任务链路 | Agent 能领取任务、上传产物、恢复失败 |
| M4 | 安装与更新 | 可安装、可升级、可回滚、有离线包 |
| M5 | Beta | 小范围真实用户验证，收集错误和性能数据 |

### 3. P0 本地引擎 Bootstrap

- [x] 定义 engine-manifest：版本、平台、官方 URL、SHA256、大小、必需文件、适配器版本
- [x] 固定 Audiveris 5.11.0 的 Windows MSI 地址与摘要
- [x] 实现 HTTPS 下载、临时文件、断点或重试、缓存复用
- [x] 实现 SHA256 校验；失败时删除临时文件并提示（失败路径已测 `AUDIVERIS_SIZE_MISMATCH`）
- [x] 实现无管理员的 MSI 管理式解压到 %LOCALAPPDATA%（管理式解压已验证；无管理员身份待干净 VM）
- [x] 处理中文用户名、空格路径、长路径、只读目录和磁盘不足（中文/空格已验证；其余待干净 VM）
- [x] 使用原子替换和失败回滚，避免半安装状态（强制替换已验证；故障回滚待演练）
- [x] 检测 Audiveris.exe、runtime/bin/java.exe、app/audiveris.jar
- [x] 检测版本并固定为 5.11.0；不匹配时阻止继续
- [x] 支持选择已有 Audiveris 安装；做版本和文件校验
- [x] 准备预编译 Java 适配器，避免要求用户安装 JDK 25（`setup/artifacts/audiveris-adapter-1.0.0.zip`）
- [x] 准备 Python 虚拟环境、Poppler、字体；OpenCV 可选（`bootstrap-local-runtime.ps1 -WithOpenCV` 默认由本地 Runner 安装并验证）
- [x] 提供修复、重新下载、离线 MSI + 预编译适配器 zip 和代理配置说明（完整 runtime 离线包留到 P4）
- [x] 记录下载体积、解压耗时和失败码

### P0 POC 记录（2026-12-06）

- 清单：[audiveris-engine.json](../../scripts/setup/audiveris-engine.json)，固定官方 Windows x64 MSI 地址、SHA256 `5f1b4e96a12c53c7da426814b76e599363c4181e291855996e0a6878dda95f71`、85,062,430 字节。
- 脚本：[bootstrap-audiveris.ps1](../../scripts/setup/bootstrap-audiveris.ps1)，实现只校验、下载/缓存、摘要校验、管理式解压、已有安装检测、原子替换和 JSON 失败码。
- 本机已验证：只校验成功；已有 `.tools/audiveris/Audiveris` 检测成功；离线 MSI 解压约 7.6 秒；含空格/中文路径解压约 8.2 秒；真实下载约 3.9 秒、解压约 8.3 秒、安装约 574 毫秒；缓存复用下载 0 毫秒；重复运行返回 already-installed。
- 未验证：干净 Windows VM、失败回滚、长路径/只读目录/磁盘不足。
- 本阶段已补齐：预编译 Java 适配器、Python/Poppler/字体 staging、离线 MSI 与代理说明；完整 runtime 离线包、失败回滚和干净 VM 仍待做。

### P0 适配器与本地运行时记录（2026-12-06）

- 适配器打包：[build-audiveris-adapter.ps1](../../scripts/setup/build-audiveris-adapter.ps1) 用 `.tools/jdk25` 编译 `runtime/recognition/ExportNotes.java`，固定 ZIP 时间戳，写 [audiveris-adapter.json](../../scripts/setup/audiveris-adapter.json)。
- 产物：[audiveris-adapter-1.0.0.zip](../../scripts/setup/artifacts/audiveris-adapter-1.0.0.zip)，SHA256 `653c830121cc98b549cf390f2c7a5db157a1b04a48c4bdd5b67d4deabf26542d`，源码 SHA256 `df0db4baf9924e83ea5e6776713ad3f8d3b55e79154a6abac13b6b311b330d6f`；当前包含 `ExportNotes.class`、`ExportNotes$ClefEvent.class`、`ExportNotes$ClefOverride.class`。
- [prepare.ps1](../../scripts/setup/prepare.ps1) 不再要求 `javac`，只要求 Audiveris 自带 `runtime/bin/java.exe`；新增 `-AdapterArchive`、`-RebuildAdapter`，校验 ZIP 与源码摘要，解压到 `.tools/poc-classes` 后刷新 class 时间戳。
- 本机 `prepare.ps1` 通过：Python、Poppler 26.07.0、Java 25.0.3、`seguisym.ttf`、适配器路径和 PDF smoke raster 均正常；OpenCV 4.13.0 可用。
- 本地 runtime staging：[bootstrap-local-runtime.ps1](../../scripts/setup/bootstrap-local-runtime.ps1) 安装引擎、Python venv、Poppler、字体和适配器，写 `runtime.json`。
- 本机全量验证：`RuntimeRoot` 为含空格的 `C:/Users/123/AppData/Local/Temp/mr local runtime p0`，`-OfflineMsi` + `-PopplerDirectory` 返回 `status=ready`；engine 5.11.0、adapter 1.0.0、Python 3.14.7、Poppler 26.07.0、字体复制成功。
- 首次全量运行暴露 `LOCAL_RUNTIME_ADAPTER_MISSING`：`Copy-Item` 目标目录不存在时，`musicrecognition/poc` 层级被压平；已在复制前创建 `adapter/classes` 并复测通过。
- 本机目录布局：`engines/audiveris/5.11.0/`、`python/`、`poppler/`、`fonts/seguisym.ttf`、`adapter/classes/`、`runtime.json`。
- 已补测：Poppler `-Destination/-CacheDirectory` 自定义目录可用；`bootstrap-local-runtime.ps1 -ValidateOnly` 返回 `status=ready`；错误 MSI 返回 `AUDIVERIS_SIZE_MISMATCH`，错误 adapter ZIP 返回 SHA256 失败并退出 1。
- 适配器构建可复现：重跑 `build-audiveris-adapter.ps1` 后 ZIP SHA256 仍为 `653c830121cc98b549cf390f2c7a5db157a1b04a48c4bdd5b67d4deabf26542d`；清单改为 UTF-8/LF 写入。
- 未验证：干净 Windows 10/11 VM、失败回滚、长路径/只读目录/磁盘不足、完整 runtime 离线 zip；与 Web/Worker 的接线已在 P1 验证。

### 4. P1 本地识谱 Runner

- [x] 复用 MusicRecognition.Worker 和 ScoreProcessor，不另写识谱引擎
- [x] 确定本机运行方式：API / Worker 原生进程，Docker 只运行 PostgreSQL
- [x] 管理本机临时目录、任务目录和产物目录
- [x] 实现任务超时、取消、清理和失败重试
- [x] 实现 PDF 转图、Audiveris、标注、导出的完整本地链路
- [x] 生成 notes、annotations、metrics 和标注 PDF
- [x] 支持 MusicXML/MXL 的本地导出
- [ ] 支持重新排版 PDF 的本地导出（当前产品没有该端点，见下方 P1 记录）
- [x] 记录 CPU、内存、耗时和工具版本，便于支持排查
- [x] 确保失败不会覆盖用户原文件
- [x] 用 minuet.pdf 跑通端到端样例

### P1 本地 Runner 记录（2026-12-06）

- 运行方式：`scripts/local/start-local.ps1` 在本机以原生 .NET 进程启动 API、Worker 和 Nuxt，Docker Desktop 只跑 PostgreSQL 17；识谱使用本机 CPU，不依赖服务器。
- 启停：`start-local.ps1` 读取 `%LOCALAPPDATA%/MusicRecognition/runtime/runtime.json`，缺失或无效时调用 `bootstrap-local-runtime.ps1`；`stop-local.ps1` 按 `local-run.json` 结束进程并停止 PostgreSQL，默认保留数据和卷。
- 目录：数据默认 `%LOCALAPPDATA%/MusicRecognition/local`；任务在 `jobs/<id>`，日志在 `logs/{api,worker,web}.{out,err}.log`，运行状态在 `local-run.json`。runtime 单独放在 `%LOCALAPPDATA%/MusicRecognition/runtime`。
- 端口：Web 3000、API 5080、Worker 5081、PostgreSQL 55432。API 与 Worker 使用 `ASPNETCORE_URLS`，Web 用 `NUXT_API_BASE` 指向本机 API。
- 端到端：`minuet.pdf` 上传返回 202，任务 `b6eeeed1-ea1f-4e53-a7c3-0af4d595187c` 最终 `Ready`，`attempts=1`，`currentRevision=1`。识别约 37.9 秒，标注导出约 3.6 秒。
- 产物：`annotations.json` 340,495 字节、`metrics.json` 3,931 字节、`annotated.pdf` 150,005 字节（1 页 A4）、`score.mxl` 5,398 字节；MXL 内 `engine-input.xml` 为 MusicXML 4.0.3，2 个 part、66 个 measure、202 个 note。
- 质量字段：`headCount=201`、`placed=201`、`manualPlacementRequired=0`、`pitchMultisetMatches=true`、`pitchAnchorMatches=true`、`octaveRepair.algorithm=opencv-dashed-octaves-v2`、`sameBackgroundStream=true`。
- 指标：`metrics.json.toolchain` 记录 engine `Audiveris 5.11.0`、adapterRevision `6`、preprocessing `none` 和识别耗时。Worker 日志同时记录进程树 CPU/内存峰值：识别 CPU 61.609375 秒、内存峰值 1256 MiB；标注 CPU 2.203125 秒、内存峰值 1326 MiB。
- CPU/内存由 Windows Job Object 统计整个工具进程树，不只看根 Python 进程；非 Windows 回退到根进程采样。`prepare` 这类几百毫秒的短操作可能记录 0 秒 / 0 MiB，这是已知限制。
- 取消/重试：任务 `aa901d70-9118-4f0f-9314-429511400c16` 上传后 2 秒请求取消，状态进入 `Cancelling` 后为 `Cancelled`，`attempts=1`、无错误码；`POST /retries` 后重新排队并最终 `Ready`，`attempts=2`。
- 超时：用 `-RecognitionTimeoutSeconds 10` 启动（配置允许的最小值），任务 `fad6052f-1cf3-4f82-91b0-9134e22640f5` 在约 10.27 秒后 `Failed`，`errorCode=processing-timeout`，无残留 Java/Python 进程；失败任务保留 `recognize-*` 诊断目录。配置小于 10 秒会被 Worker 拒绝启动。
- 清理：成功任务保留 `source.pdf`、`raw/` 和 `revisions/`；取消发生在发布前时没有 `raw/`；失败/超时保留 `recognize-*` 诊断目录和工具日志，便于排查。
- 原文件：`MusicRecognition.Web/public/samples/minuet.pdf` 与任务 `aa901d70-…`、`fad6052f-…` 的 `source.pdf` SHA256 均为 `5f167ba9902c6630514dbe63e4f2a99c04f9de6ff28d88470329b58804436ad7`；取消、超时和重试都没有覆盖上传原件。
- Web 接线：Nuxt 代理携带 `X-Score-Token` 请求 `http://127.0.0.1:3000/api/scores/<id>` 返回 200，说明 `NUXT_API_BASE` 与服务端代理已接通。
- 单页整份导出：`POST /api/scores/<id>/exports` 返回 400 `single-page-export`，这是现有契约：单页走对应修订的标注 PDF；多页合并未在本机样本验证。
- 未完成：重新排版 PDF 的本地导出。当前 API 只有标注 PDF 和 MusicXML/MXL 下载，MusicXML 预览由浏览器端 OSMD 排版，没有可下载的重新排版 PDF 端点；本阶段没有新增该能力。

### 5. P2 任务协议与服务器协调（仅形态 B）

- [x] 设计设备注册和短期任务令牌
- [x] 设计任务 manifest：任务 ID、原谱地址、期望引擎版本、过期时间
- [x] 设计领取、租约、心跳、完成、失败、取消状态机
- [x] 实现幂等领取和重复执行保护
- [x] 实现原谱下载和产物上传，校验大小与 SHA256
- [x] 服务端校验产物结构和版本，不信任客户端结果
- [x] 实现重试、超时、租约回收和失败原因分类
- [x] 限制任务并发和单用户配额
- [x] 不把服务器数据库直接暴露给用户 Agent
- [x] 定义离线时本地任务与服务器任务的冲突处理

### P2 任务协议与服务器协调记录（2026-12-06）

- 服务端：新增 `MusicRecognition.Infrastructure/Agents` 和 `/api/agent`。设备用 `X-Agent-Enrollment` 注册换取每设备 bearer token；领取后用独立 `X-Agent-Lease` 操作任务。数据库只保存设备/租约 token 的 SHA-256，Agent 不接触数据库连接串。
- Manifest：`taskId`、`fileName`、`extension`、`source{path,sha256,sizeBytes}`、`expectedEngine`、`preprocessing`、`lease{token,expiresAt,heartbeatSeconds,claimCount}`、`artifacts[]`（snapshot.json、annotations.json、metrics.json、annotated.pdf、score.mxl 及各自上限）。
- 状态机：`Queued -> Leased(agent) -> Completed/Released`。租约过期后 reaper 每 15 秒扫描，任务回 `Queued` 并写 `lease-expired`；取消请求由心跳/失败/回收优先转 `Cancelled`。`agent-offline/upload-failed/lease-lost/agent-timeout` 回 `Queued`，其它错误进 `Failed`。
- 幂等：同一设备重复 claim 轮换租约 token 并递增 `claimCount`，不新建任务；第二台设备持活跃租约时返回 409 `task-claimed`；`CurrentRevision>0`、非 `Queued`、带父任务或多页任务不可再领。
- 校验：上传必须带 `Content-Length` 与 `X-Content-SHA256`；错哈希返回 400 `artifact-hash-mismatch`，缺产物返回 422 `artifact-missing`。服务端校验 snapshot/annotations 数量、ID、pitch，metrics 的 `headCount/pdfSourceSha256`，`toolchain.engine/preprocessing`，PDF 魔数和 MXL ZIP；版本不符返回 422 `engine-version-mismatch`。
- 本机端到端：任务 `2984cc66-d55e-4655-9747-5b35b70a3f2f`，`minuet.pdf` 51,888 字节，源 SHA256 `5f167ba9902c6630514dbe63e4f2a99c04f9de6ff28d88470329b58804436ad7`；Agent 跑完后 `Ready`、`attempts=3`、`revision=1`。产物：snapshot.json 77,274、annotations.json 340,495、metrics.json 3,932、annotated.pdf 150,005、score.mxl 5,407 字节。
- 工具指标：识别 39,566 ms、CPU 59.640625 秒、峰值 1260 MiB；标注 2,998 ms、CPU 1.21875 秒、峰值 1326 MiB。服务端 `annotations/metrics/annotated-pdf/musicxml` 均返回 200。
- 租约/取消/失败：`dba35ae7-7f75-4e24-abd2-41c5979c306e` 45 秒租约未心跳，reaper 后回 `Queued`、`errorCode=lease-expired`；`967d4b44-f8e8-4769-aeb9-89fb328e6e8d` claim 后取消，心跳返回 `Cancelled`；`40686d63-70de-4ad0-99bb-0ec36c9c5da5` 上报 `agent-offline` 回 `Queued`，再领后上报 `engine-crashed` 进 `Failed`。
- 配额：同一 owner 已有 2 个活跃租约时第三台设备返回 429 `owner-quota-exceeded`；同一设备再领第二个任务返回 429 `device-quota-exceeded`（本机配置 `MaxConcurrentTasksPerDevice=1`、`MaxActiveTasksPerOwner=2`、`MaxActiveTasks=8`）。
- 拒绝后可恢复：`64f8594e-9094-402f-99d8-2a5988df232f` 先上传伪造 `toolchain.engine=Audiveris 9.9.9` 的 metrics，完成返回 422 `engine-version-mismatch`；同设备重新 claim 会清空 staging，重传合法产物后完成返回 200、`Ready`、revision 1。
- 离线冲突：服务器是任务状态的唯一权威。Agent 每次 claim 清空该 claim 的 staging 并重新下载服务端原谱；断网或失去租约时 `agent-offline/lease-lost` 使任务回 `Queued`，本地未上传产物不会覆盖服务端结果；当前没有离线队列，重连后重新领取。
- 安全边界：Agent 只访问 `/api/agent/*`；数据库仍只在本机/容器网络，不向 Agent 暴露连接串或数据库端口。当前传输依赖反向代理 TLS，设备注册令牌由部署平台注入，尚未接入账号体系。
- 限制：租约 reaper 只在 API 进程运行；服务端最低 `Agent:LeaseSeconds=30`；本机验证用 5090 API + 独立 p2server 库，未做干净 Windows VM、长时间断网和多页任务验收。

### P2 谱面字体字段补充（2026-12-15）

- `pipeline.py recognize` 新增 `--music-family auto|bravura|leland|primus`（默认 `auto`），按显式选择、PDF 字体提示、整音符模板图像分类、全音符证据不足时的高音谱号模板复核依次解析 Bravura/Leland/Primus，仍低置信则回落 Bravura；详见 [谱面字体选择](../recognition/music-font.md)。
- 任务模型新增 `MusicFamily`（`Auto/Bravura/Leland/Primus`）；上传 API 字段 `musicFamily` 非法时返回 400 `invalid-music-family`，同一幂等键更换字体会返回 409 `idempotency-conflict`。
- Agent 任务 manifest 增加 `musicFamily`（请求值小写）；`raw/manifest.json` 增加解析后的 `musicFamily`、`musicFamilyRequested`、`musicFamilySource`。
- `metrics.json.toolchain` 增加 `musicFamily` 和 `musicFamilyRequested`。服务端校验请求值；`Auto` 任务的解析值必须是 `Bravura`、`Leland` 或 `Primus`，显式字体任务必须与请求一致。
- 识别 raw 复用按 `musicFamilyRequested` 比较，旧 manifest 视为 `bravura`。

### 6. P3 用户界面

- [x] 首次启动向导：自动下载、手动选择、修复三条路径
- [x] 引擎状态页：版本、健康检查、重新检测（内部路径不展示，遵循下一条文案要求）
- [x] 文件选择、任务进度、取消、重试和错误提示
- [x] 结果页：标注 PDF 预览、下载、MusicXML 导出
- [x] 设置页：代理、缓存、日志大小与清理（目录不直接展示）
- [x] 本地历史记录和失败任务恢复（浏览器 localStorage 记录状态；失败/取消行提供重试）
- [ ] 混合模式下的登录、设备绑定和同步状态（无账号体系，阻塞）
- [x] 界面文案避免暴露内部路径和令牌

P3 本机记录：

- 载体：现有 Nuxt 工作台 + 本机 API；LocalHost__Enabled=true 时顶栏显示 CPU 入口，远端部署没有 /api/local，入口保持隐藏。
- 首次向导：自动下载、修复安装、使用已有安装三条路径；已有安装要求填写 Audiveris 根目录，由 bootstrap-local-runtime.ps1 -ExistingEngineRoot 校验后指向该目录。
- 状态页：GET /api/local/engine 返回 ready 和 runtime.json 的 engine/adapter/python/poppler 版本；依赖检查覆盖运行清单、Audiveris、内置 Java、适配器、Python、Poppler、字体、OpenCV、磁盘；重新检测走 POST /api/local/engine/recheck。
- 本机验证：start-local.ps1 -SkipRuntimeBootstrap 启动 3000/5080/5081/55432；POST /api/local/engine/provision {"mode":"auto"} 约 18 秒返回 succeeded，之后 Python 3.14.7、Poppler 26.07.0、全部检查通过。
- 浏览器验证：headless Chrome 打开工作台，点击“本机识谱引擎”后显示“已就绪”、Audiveris 5.11.0、适配器 1.0.0、全部依赖检查通过；主操作区有删除引擎按钮，高级设置显示代理输入、缓存/日志大小、自动清理缓存和清理日志按钮。
- 存储与清理：GET /api/local/engine/storage 返回缓存 134,354,442 字节 / 3 个文件、日志 4,971 字节 / 6 个文件；清理后缓存为 0，正在写入的日志可能被占用而保留，接口会返回清理后的实际大小。
- 引擎删除与缓存：DELETE /api/local/engine 只删除托管 engines/audiveris 和 runtime.json，保留适配器、Python、Poppler、字体与缓存；runtime.json 的 engine.source=existing 返回 409 local-engine-external，安装/修复进行中返回 409 local-engine-busy。POST /api/local/engine/storage/cleanup 传 {"cache":true,"logs":false} 只清缓存，不影响已安装引擎。
- 文案：界面只显示版本、检查结果和大小/数量，不显示本机路径、下载链接或令牌；访问令牌不进入浏览器。
- minuet 回归：P3 改动后再次上传 `MusicRecognition.Web/public/samples/minuet.pdf`，任务 `43b3b7a9-98d9-41ba-90da-f541200d2c1a` 约 36 秒到 `Ready`、revision 1、attempts 1；`annotated.pdf` 150,005 字节 1 页，`annotations.json` 340,495 字节，`metrics.json` 3,932 字节，MXL 5,400 字节；headCount=201、placed=201、pitchMultisetMatches=true、pitchAnchorMatches=true。
- 本地历史与恢复：最近乐谱仍保存在浏览器 localStorage，但每条记录现在同步 `state`、`currentRevision`、`errorCode` 和 `updatedAt`；侧栏显示已就绪/识别中/排队中/取消中/已取消/识别失败/部分完成/记录缺失，只有失败和取消显示重试按钮。浏览器验收：向 localStorage 注入 Ready/Failed/Cancelled 三条记录，状态文案和颜色正确，点击失败行重试后 `pujian:active` 切到该任务并走现有 retry 链路。
- 未完成：混合模式登录/设备绑定/同步没有账号体系；历史只存在当前浏览器配置中，没有跨设备同步；已有安装没有系统目录选择器；代理只验证了非法值拒绝，未验证真实代理下载；未在状态为 missing 的真实首次环境验证自动弹窗（自动下载路径已单独验证）。

### 7. P4 安装、更新与分发

- [x] 每用户安装包，不要求管理员权限
- [ ] 应用和安装包代码签名（脚本支持 signtool，但仓库没有证书，未生成签名包）
- [x] 应用内更新、增量更新或完整包更新（完整包更新、镜像回退和离线包已验证；没有应用内更新 UI，未做增量）
- [x] 引擎清单远程更新，但固定版本和摘要（resolve-engine-manifest.ps1 强制 HTTPS + 固定 SHA256）
- [x] 离线完整包和离线引擎包（离线 zip + -OfflineBundle 已验证，-IncludeRuntime 用合成 runtime 验证；真实 GB 级 runtime 未打包验收；引擎离线 MSI 在 P0 验证）
- [x] 镜像源、代理和下载失败回退（镜像回退和失败重试已验证；代理参数已实现但未实测）
- [x] 更新失败回滚，保留上一可用版本（切换前健康检查失败保持当前；-Rollback 和更新后启动失败自动回滚已验证）
- [x] 卸载时清理引擎、缓存和用户数据的选择项
- [x] AGPL 源代码获取方式和第三方许可证清单（LICENSES/ 已含官方 AGPL/GPL-2.0/GPL-3.0/LGPL-3.0/Classpath/Apache/PSF/OFL 正文与 Audiveris 通知；项目 LICENSE、字体再分发和部分依赖审计仍是发布阻塞）

P4 本机记录：

- 工具：scripts/release/ 下的 build-local-bundle.ps1、install-local.ps1、update-local.ps1、uninstall-local.ps1、launcher.ps1、start-local.bundle.ps1、lib/release-common.ps1、local-release.example.json 和 verify-release-tools.ps1；详细命令和布局见 [本地分发文档](local-distribution.md)。
- 构建：bundle-manifest.json 记录每个文件的大小和 SHA256；-SkipBuild 用已 staging 的 api/worker/agent/web 输出打包；-IncludeRuntime 要求 runtime.json 为 ready 并记录 runtime 文件数/字节数/清单摘要；-Zip 生成更新用 release manifest；-Sign 需要 PFX 和 signtool，没有证书时明确标记 unsigned。
- 安装：先校验清单和所有文件摘要，再复制到 app/<version>、写 state.json、切换 app/current junction，创建 bin 启动器、开始菜单快捷方式和 HKCU 卸载项；默认不启动服务。
- 更新：release manifest 的 url 失败后按 mirrors 回退并重试；校验大小和 SHA256，重新校验 bundle，切换前跑健康检查，保留上一版本；支持 -Rollback、-OfflineBundle、-Proxy 和 -RequireSignature。
- 卸载：默认保留 local/ 数据和 runtime/；-RemoveData/-RemoveRuntime 显式删除；删除 app/bin/快捷方式/HKCU 项前做根目录包含检查。
- 自测：`pwsh -NoProfile -ExecutionPolicy Bypass -File scripts/release/verify-release-tools.ps1` 返回 15/15 checks passed、exit 0、约 56 秒；期间修复 launcher -Status 的局部变量遮蔽问题。覆盖缺 staging 的清晰错误、0.1.0/0.2.0 合成 bundle、-IncludeRuntime 合成 runtime、安装/幂等安装、安装后 launcher -Status、-RequireSignature 拒绝未签名包、篡改 DLL 在安装前被拒、主下载地址失败后镜像回退、手动 -Rollback、-OfflineBundle、新版本启动失败自动回滚、卸载保留数据和显式清理；临时目录和测试 HKCU 项已清理。
- 构建与检查：dotnet build MusicRecognition.slnx --artifacts-path output/validation/p4 通过（0 警告 0 错误）；P3 的 npm run typecheck 和 npm run lint 通过；git diff --check 干净。
- 真实构建与安装：2026-12-06 用真实 dotnet publish + Nuxt production build 生成 0.1.0 包（753 个文件、55,589,807 字节）；加入启动失败自动回滚、许可证正文和文档后，用同一 staging 重建最终 unsigned 包为 762 个文件、55,763,473 字节，zip 19,588,712 字节、SHA256 e16e53dcef6515d81aae271437f3fdadfcbab847dd3225111b36e7a9102cd6c6。最终包安装到临时根（762 个文件），`bin/launcher.ps1 -Status` 输出 Current 0.1.0、Run status ready、Signing unsigned，包内 LICENSES/ 含 9 个许可证/通知文件，卸载成功。自测还修复了 launcher -Status 的局部变量遮蔽、安装输出路径字面量，以及 scripts/local/stop-local.ps1 对 npm 子进程的端口兜底。 P5 加固后重新构建最终 unsigned 包为 764 个文件、55,869,601 字节，zip 19,642,947 字节、SHA256 656d2bfd9bfe80bdd017da8f8b08de521b4a6425843606e660a0a3fe9412cb77；安装、`launcher.ps1 -Status`、包内 `docs/privacy.md`/`docs/release-signing.md` 和卸载均复验通过。
- 远程引擎清单：`resolve-engine-manifest.ps1` 只接受 HTTPS 和固定的 64 位 SHA256，限制 1 MiB、校验 schema/source/mirrors，摘要错误立即失败不重试；`bootstrap-local-runtime.ps1` 与 P3 安装接口通过 `-EngineManifestUrl/-EngineManifestSha256/-ExpectedEngineVersion`（或 `LocalHost__*`）使用它，不做自动刷新。本机 HTTPS 端到端验证了成功解析、错误摘要 `ENGINE_MANIFEST_HASH_MISMATCH`、版本不匹配和 HTTP 拒绝。
- 未验证/阻塞：没有代码签名证书，签名包和 SmartScreen 行为不可验收；未打包真实 GB 级 runtime；未从真实 HTTPS 镜像下载；增量更新和应用内更新未实现。
- 许可证：[THIRD-PARTY-NOTICES.md](../../THIRD-PARTY-NOTICES.md) 已整理 15 节组件清单、Audiveris AGPL 源码要约模板和风险；LICENSES/ 已加入官方 AGPL-3.0、GPL-2.0、GPL-3.0、LGPL-3.0、GPL-2.0+Classpath、Apache-2.0、PSF-2.0、Bravura OFL 正文和 Audiveris 组件通知，构建包会整目录复制。仍未解决：项目自身没有 LICENSE、`seguisym.ttf` 不可再分发、书面要约缺经销商信息、Poppler 原生 DLL/55 个 Java JAR/npm 依赖未逐项审计；公开发布前需法律审阅。

### 8. P5 安全、合规与隐私

- [x] 只执行固定清单中的引擎和工具，不执行任意路径
- [x] 校验下载文件摘要，拒绝 HTTP 和未知来源
- [x] 限制文件系统访问范围，保护用户原谱
- [x] 日志脱敏，不记录访问令牌、数据库连接串和完整路径
- [x] 遥测默认关闭或明确征得同意
- [x] 任务产物上传前做大小、类型和摘要校验
- [x] 完成 AGPL、隐私政策、第三方许可证审查
- [x] 评估代码签名、SmartScreen 和杀毒软件误报


### P5 本机记录（2026-12-06）

- 固定执行：`ToolEngine` 只接受 `pipeline.py` 和 `document.py`，解析后的脚本路径必须位于 `RepositoryRoot/scripts/runtime`；`LocalEngineProvisioner` 只运行配置的 `bootstrap-local-runtime.ps1`，参数由服务端拼装，普通用户不能提交任意脚本或参数。
- 下载校验：`resolve-engine-manifest.ps1` 只接受 HTTPS 清单和固定的 64 位 SHA256，限制 1 MiB、三次重试、按摘要缓存；Audiveris MSI 固定 `5f1b4e96...5f71`，适配器 ZIP 固定 `653c8301...542d`，Poppler 固定 `a711b056...b7e2`，JDK 固定 `00c847d8...9283`。HTTP、错误摘要和版本不符分别返回 `ENGINE_MANIFEST_URL_INVALID`、`ENGINE_MANIFEST_HASH_MISMATCH`、`ENGINE_MANIFEST_VERSION_MISMATCH`。
- 文件系统：`LocalEngineService` 要求受管引擎、Java、适配器、Python、Poppler 和字体都在 runtime 根内；`engine.source=existing` 才允许外部引擎；适配器 `classSha256` 必须等于 `ExportNotes.class` 实际摘要；缓存/日志的 reparse point 会被跳过，清理不会越出目录。任务目录只用 `source.<ext>`，不把用户文件名拼进路径。
- 本机接口：`/api/local/engine`、`/api/agent/*` 之外的管理接口只接受回环地址；Nuxt 代理校验 peer/Host 回环和 POST 同源。`start-local.ps1` 改用 `npm run dev:local`，Nuxt 只监听 `127.0.0.1:3000`；实测 `netstat` 只有 `127.0.0.1:3000`，从 LAN 地址连接被拒绝。
- 安全响应头：API `/api` 返回 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: same-origin`、`Permissions-Policy`、`Cache-Control: private, no-store` 和 `Content-Security-Policy: default-src none; frame-ancestors none; base-uri none; form-action none`；Nuxt 页面返回 nosniff、DENY、same-origin 和 Permissions-Policy。
- 日志脱敏：新增 `LogRedaction`，把仓库/数据/runtime 根替换为 `<root>`，其它绝对路径替换为 `<path>`，并把 `token=`、`password=` 等参数替换为 `***`；`ToolEngine`、`RecognitionRuntime`、`ApiErrorHandling`、`ScoreProcessor`、Agent 服务、调度和文件存储的异常日志均改为脱敏文本。探针输出为 `failed <root>/minuet.pdf token=*** Password=***;` 和 `System.InvalidOperationException: missing <path>`。
- 遥测：默认不配置 OTLP 端点，数据只留在进程内；宿主显式设置 `OTEL_EXPORTER_OTLP_ENDPOINT` 时启用 OTLP 导出（本机 Aspire Dashboard 走这条路径），没有广告、统计 SDK 或第三方分析。隐私说明见 [docs/privacy.md](../operations/privacy.md)。
- 产物上传：只允许 `snapshot.json`、`annotations.json`、`metrics.json`、`annotated.pdf`、`score.mxl`；上传阶段检查 `Content-Length`、流式字节数、`X-Content-SHA256`、JSON 起始 `{`、PDF 魔数 `%PDF-` 和 MXL 的 ZIP 头；完成后再次校验 JSON 结构、页几何、音符 ID、pitch、headCount、引擎版本、预处理和 ZIP 内容。错误码包括 `artifact-too-large`、`artifact-hash-mismatch`、`artifact-type-mismatch`。
- 合规审查：[THIRD-PARTY-NOTICES.md](../../THIRD-PARTY-NOTICES.md) 已列出 15 节组件、AGPL 源码要约模板和 11 项缺口；`LICENSES/` 已有 AGPL-3.0、GPL-2.0、GPL-3.0、LGPL-3.0、GPL-2.0+Classpath、Apache-2.0、PSF-2.0、Bravura OFL 和 Audiveris 通知。隐私说明见 [docs/privacy.md](../operations/privacy.md)。签名评估见 [docs/release-signing.md](../operations/release-signing.md)。
- 签名评估：当前包 unsigned，无受信任证书，未做 SmartScreen 或杀毒实测；评估记录了 SmartScreen 未知发布者、下载拦截和杀毒误报风险，建议 Authenticode OV/EV 或 Azure Trusted Signing、RFC3161 时间戳、CI `signtool verify /pa /all`、发布 SHA256/证书指纹和误报申诉。
- 验证：`dotnet build MusicRecognition.slnx` 0 警告 0 错误；Web `typecheck`、`lint`、19 个单元测试、契约测试（14 个资源操作）和 `api:check`（18 个文件可复现）通过；Python `pytest` 122 passed、13 subtests passed。runtime.json 篡改测试：受管引擎指向 runtime 外返回 `engine invalid`，适配器摘要改为全 0 返回 `adapter invalid`，恢复后 `state=ready`。
- P5 加固包：2026-12-06 用真实 dotnet publish + Nuxt production build 重新构建 0.1.0，764 个文件、55,869,601 字节，zip 19,642,947 字节、SHA256 656d2bfd9bfe80bdd017da8f8b08de521b4a6425843606e660a0a3fe9412cb77，unsigned；安装到临时根后 `launcher.ps1 -Status` 返回 Current 0.1.0、Run status ready，包内已有 `docs/privacy.md`（5,060 字节）和 `docs/release-signing.md`（2,779 字节），卸载成功。
- 限制：Python 依赖按精确版本从 HTTPS PyPI 安装，但没有 `--require-hashes`；受保护工具日志仍可能包含第三方工具的原始路径；项目根 LICENSE、`seguisym.ttf` 再分发、Poppler 原生 DLL/55 个 Java JAR/npm 逐项审计仍未解决；未做干净 VM、正式法律审阅、签名包、SmartScreen 和杀毒实测。
### 9. P6 测试与验收

- [ ] 干净 Windows 10/11 虚拟机，无 Java、无管理员权限（未做；当前只有本机 Windows 11）
- [ ] 断网、代理、DNS 失败、下载中断、校验失败（DNS 失败和 P5 校验失败已验证；代理和下载中断未验证）
- [ ] Defender、中文用户名、空格路径、长路径、低磁盘（Defender、空格、长路径、低磁盘已完成；中文用户名未做）
- [x] 低配机器和并发任务下的内存、CPU、耗时
- [x] 引擎版本不匹配、文件缺失、目录只读
- [x] 任务取消、应用崩溃、重启后的恢复
- [ ] 混合模式下断网、租约过期、重复上传（协议级租约过期和重复上传已通过；完整 Agent 识谱链路被当前主机 ACL 阻塞）
- [ ] 样例识谱结果与服务器基线对比（本机样例结果稳定，但没有独立服务器基线）
- [x] 记录安装体积、首次启动耗时和识谱耗时

### P6 本机记录（2026-12-06）

- 验收环境：本机 Windows 11 x64，普通用户；未使用干净虚拟机，未创建中文用户名账户；Defender 已启用，病毒库 1.463.629.0。所有安装均为当前用户目录，未注册快捷方式或卸载项，测试后清理。
- 安装矩阵：P5 加固包（764 files、55,869,601 B、zip 19,642,947 B）分别安装到短路径（48 字符）、带中文和空格的路径（43 字符）、163 字符长路径。三次均 exit 0，安装 769 files、约 56,083,600 B，耗时 27,634/28,259/27,758 ms；`launcher.ps1 -Status` 均返回 Current 0.1.0、Run status ready、Signing unsigned；卸载后目录删除。长路径安装依赖本机已启用 LongPathsEnabled，未在禁用长路径的机器上验证。
- 只读安装根：对安装根设置当前用户 Write Deny 后安装，exit 1，输出 `Access to the path ...\app is denied.`，结果码为 `UNEXPECTED_ERROR`。失败是安全的，但错误分类没有识别为权限问题，记录为 P6 可用性缺口。
- 冷启动：`start-local.ps1 -SkipRuntimeBootstrap -NoBuild` 从进程启动到写 `local-run.json` 为 26,373 ms；API 5080、Worker 5081、Nuxt 127.0.0.1:3000、PostgreSQL 55432 ready。`GET /api/local/engine` 返回 200，runtime/engine/java/adapter/python/poppler/font/opencv/disk 全部 ok。
- 低磁盘和只读数据根：独立 API 设置 `Recognition__MinimumFreeSpaceMiB=1048576`（1 TiB）后 `/health` 返回 503 Unhealthy；DataRoot 设置当前用户 Write Deny 后 `/health` 也返回 503 Unhealthy（写探针失败）。说明磁盘余量和可写探针会在健康检查阶段拒绝服务，但低磁盘安装/识谱的实际用户体验未验证。
- 引擎故障：把 runtime.json 的 `engine.version` 改为 9.9.9，`GET /api/local/engine` 返回 200、state=incomplete，新增 version=warning，其余检查 ok；恢复 5.11.0 后回 ready。临时移走 `Audiveris.exe` 或 `ExportNotes.class`，对应 engine/adapter 检查为 missing，state=incomplete；恢复后全部 ok。
- 取消：任务 `5985d567-4066-488d-b9d4-42df2feecfcd`，上传 558 ms；Processing 4 秒后提交取消，状态 Queued→Cancelling→Cancelled，attempts=1、revision=0、errorCode=null，总 5,458 ms。数据库复核 State=Cancelled、Attempts=1、CurrentRevision=0。
- 2-CPU 单任务：把 Worker 进程 ProcessorAffinity 设为 3（CPU0/1），子进程继承；任务 `eb6656e5-2bec-47b0-af13-d8947124e925` 上传 148 ms、总 40,997 ms。metrics recognitionElapsedSeconds=37.0205883；Worker 日志 recognize 38,404 ms、CPU 49.453125 秒、内存峰值 1,222 MiB；render 2,989 ms、CPU 1.03125 秒、内存峰值 1,209 MiB。结果 headCount=201、placed=201、manualPlacementRequired=0、pitchMultisetMatches=true、pitchAnchorMatches=true、sameBackgroundStream=true。
- 两任务并发：A=`a03e553a-af33-4964-bf54-fba2281718f6`、B=`32d9a10f-782c-4e22-9737-d6f30b1e75d4`，0.2 秒内先后上传（207/231 ms），两者都 Ready、attempts=1、revision=1，总 76,602 ms。A/B recognition 36.2529/34.9776 秒，CPU 52.21875/49.890625 秒，内存峰值 1,280/1,281 MiB；A firstProcessing 1,687 ms、B firstProcessing 39,582 ms。总耗时约为单任务两倍，符合 WorkerCount=1 的串行行为；观察到 B 在 A Ready 前进入 Processing，但没有据此声称并行执行。
- 崩溃恢复：任务 `ab352537-892e-436c-84d0-32098ac1814d` 上传 49 ms，1.1 秒进入 Processing 后 `taskkill /T /F` 杀掉 Worker（PID 20704），约 5 秒后任务仍 Processing、attempts=1。旧实现用 Hangfire 分布式锁 `score-<id>`，新 Worker 要等 10 分钟锁过期。已改为 `MusicRecognition.Infrastructure/BackgroundJobs/ScoreTaskLock.cs` 的 PostgreSQL 会话级 advisory lock，连接断开即释放；新 Worker 接手后任务 Ready、attempts=2、revision=1，完整重跑 recognize 27,991 ms、CPU 50.078125 秒、内存峰值 1,278 MiB、render 2,292 ms。数据库复核 State=Ready、Attempts=2、CurrentRevision=1。
- 混合模式协议级复验：任务 `38bfd23c-7e62-43ab-9276-fce9eacaf378`，设备注册、claim 1 后等待 42 秒，任务状态回到 Queued、errorCode=lease-expired、attempts=1；同设备再次 claim 得到 claimCount=2。随后上传同一 `snapshot.json` 两次返回相同 SHA256，上传不同内容同名字段返回 409 artifact-conflict；说明租约过期回收和重复上传幂等/冲突行为可用。完整 Agent 识谱链路未通过：本机 `D:\Code\CSharp\MusicRecognition\output` 继承 `Everyone:(CI)(DENY)(DC)` 和 Low Mandatory Level，Audiveris 无法删除/替换 `.omr`；`.NET` 子进程也无法在 `C:\Users\123\AppData\Local\Temp` 创建日志文件。三次 Agent 尝试分别在 Java logback 和 zipfs 删除阶段失败，是当前 DSH/Codex 主机 ACL 沙箱问题，不是产品协议缺陷；P2 的本机完整 Agent 链路证据仍有效，但 P6 不能声称本轮重新通过。
- 网络失败：`resolve-engine-manifest.ps1` 对不存在域名返回 `ENGINE_MANIFEST_DOWNLOAD_FAILED`（不知道这样的主机），对 HTTP 和错误摘要的拒绝已在 P5 验证。代理环境变量测试没有形成有效代理证据（请求实际返回 example.com 的 404），下载中断也未验证。
- Defender：对 764 文件的解包目录执行 `Start-MpScan -ScanType CustomScan` 完成，未产生威胁检测记录；这不是 SmartScreen 或第三方杀毒兼容性证明。
- 样例基线：minuet.pdf 在本机 2-CPU 和并发任务中均为 headCount=201、placed=201、manualPlacementRequired=0、pitchMultisetMatches=true、pitchAnchorMatches=true、sameBackgroundStream=true，与 P1/P3 本机结果一致；没有独立服务器基线可用于对比。
- 结论：9 项中 4 项完整通过（低配/并发、引擎故障、取消/崩溃恢复、体积与耗时），3 项部分通过（Defender/路径/低磁盘、混合模式、样例基线），2 项未做（干净 VM、完整断网/代理/下载中断）。P6 不能标记为全部完成。

### 10. P7 发布与运营

- [ ] 版本矩阵：应用版本、引擎版本、适配器版本
- [ ] 错误码和用户可执行的自助修复步骤
- [ ] 崩溃报告和诊断包导出
- [ ] 小范围 Beta、反馈渠道和回滚预案
- [ ] 支持文档、常见问题和离线安装说明
- [ ] 发布检查清单和签名校验流程

## 完整方案验收

### M1：引擎 POC

- 干净 Windows 10/11 x64，无 Java、无管理员权限
- 从官方 URL 下载、校验 SHA256、解压并检测成功
- 当前状态：本机已完成；干净 VM 待做
- 版本固定 5.11.0，异常时有修复路径
- 用 minuet.pdf 跑通一次本地识谱

### M2：本地端到端

- 不连接服务器即可完成 PDF 到标注 PDF/MusicXML
- 原文件不被覆盖，失败可重试
- 记录 CPU、内存和耗时基线
- 当前状态：P1 单页 minuet 本地链路和 P2 服务端协调/本地 Agent 已完成本机验收；多页合并和重新排版 PDF 未做

### M3：混合任务链路

- Agent 能领取任务、下载原谱、上传产物
- 租约过期、断网、重复上传都能恢复
- 服务端校验产物，不信任客户端结果

### M4：安装与更新

- 无管理员权限安装、卸载和修复
- 自动更新可回滚，有离线包
- 代码签名和许可证信息（安装/更新/卸载脚本和清单已就绪；无签名证书；许可证正文和清单已加入，但项目自身 LICENSE、字体再分发和部分依赖审计仍缺）
- 当前状态：真实 dotnet publish + Nuxt production build 的 0.1.0 完整包已生成，并完成临时安装、launcher 状态与卸载验收；安装/更新/手动回滚/启动失败自动回滚/卸载脚本和 15 项本机自测完成；远程引擎清单可固定摘要解析；签名包、真实 GB 级 runtime、增量/应用内更新未完成

## 完整方案待确认

- 先做桌面版 A，还是直接做混合 Agent B？
- 服务器是否完全退出识谱路径，只保留账号和历史？
- 本地数据库用 SQLite、随包 PostgreSQL，还是纯文件？
- Python/Poppler/字体是内置还是首次下载？
- 离线包体积上限是多少？
- Windows 是否首发唯一平台？
- 是否允许高级用户选择已有 Audiveris 安装？
- 自动更新由应用自己做，还是随安装包整体升级？

## 当前状态

- 分支：**feat/local-audiveris-bootstrap**
- 基础提交：**main f591f6c**
- 文档和 P0/P1/P2/P3/P4/P5/P6 脚本：未提交、未推送（feat/local-audiveris-bootstrap）
- POC：P0 引擎、预编译适配器和本地 runtime staging 已在本机验证（非干净 VM）；P1 本地 Runner 已用 minuet.pdf 跑通（取消/重试、10 秒超时）；重新排版 PDF 尚无端点
- P2 任务协议与服务器协调：已完成本机验收（服务端协调层、本地 Agent、迁移、租约/取消/失败/配额/拒绝恢复）
- P3 用户界面：本机引擎状态/安装/修复/已有安装/依赖检查/代理/缓存日志清理已完成本机验证；本地历史保存在浏览器 localStorage 并记录状态、支持失败/取消重试，混合模式登录、设备绑定和同步未实现
- P4 安装/更新/分发：真实 dotnet publish + Nuxt production build 的 0.1.0 完整包已生成并完成临时安装/launcher/卸载验收；15 项本机自测通过，含更新后启动失败自动回滚；远程引擎清单支持固定摘要解析；签名包、真实 GB 级 runtime、增量/应用内更新未完成
- P5 安全与合规：脚本白名单、下载摘要/HTTPS、runtime 路径与适配器摘要校验、日志脱敏、安全响应头、回环绑定、上传大小/类型/摘要校验已完成本机验证；隐私说明、签名评估和许可证清单已整理；签名证书、项目 LICENSE、字体再分发、Poppler DLL/Java JAR/npm 逐项审计未完成
- P6 测试与验收：4 项完整通过（2-CPU/并发、引擎故障、取消/崩溃恢复、体积与耗时），3 项部分通过（Defender/路径/低磁盘、混合模式协议级、样例基线），2 项未做（干净 VM、代理/下载中断）；完整 Agent 识谱链路被当前主机 ACL 阻塞，未完成干净 VM、中文用户名、真实低磁盘安装、签名 SmartScreen/杀毒实测
- 服务器：成都 2C2G，仅用于部署验证，不进入本方案的识谱路径
- 方案清单：本文“完整方案 Todo List”是唯一版本

## 参考

- [Audiveris/JDK 准备脚本](../../scripts/setup/provision-tools.ps1)
- [首次环境准备](../../scripts/setup/setup.ps1)
- [工具版本锁](../../deploy/toolchain.lock.json)
- [后端镜像依赖](../../deploy/backend.Dockerfile)
- [本地引擎清单](../../scripts/setup/audiveris-engine.json)
- [本地引擎引导脚本](../../scripts/setup/bootstrap-audiveris.ps1)
- [工程脚本说明](../../scripts/README.md)
- [隐私说明](../operations/privacy.md)
- [代码签名与 SmartScreen 评估](../operations/release-signing.md)
- [预编译适配器打包](../../scripts/setup/build-audiveris-adapter.ps1)
- [预编译适配器清单](../../scripts/setup/audiveris-adapter.json)
- [本地运行时 staging](../../scripts/setup/bootstrap-local-runtime.ps1)
