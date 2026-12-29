<h1 align="center">MusicRecognition · 谱间</h1>

<p align="center"><strong>给钢琴初学者的五线谱简谱音高辅助标注工具</strong></p>

<p align="center">
  <a href="https://dotnet.microsoft.com/"><img alt=".NET 10" src="https://img.shields.io/badge/.NET-10-512BD4?style=flat-square&amp;logo=dotnet&amp;logoColor=white"></a>
  <a href="https://nuxt.com/"><img alt="Nuxt 4" src="https://img.shields.io/badge/Nuxt-4-00DC82?style=flat-square&amp;logo=nuxt&amp;logoColor=white"></a>
  <a href="https://github.com/Audiveris/audiveris"><img alt="Audiveris 5.11.0" src="https://img.shields.io/badge/Audiveris-5.11.0-6B46C1?style=flat-square"></a>
  <a href="https://www.postgresql.org/"><img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&amp;logo=postgresql&amp;logoColor=white"></a>
  <img alt="状态：工程原型" src="https://img.shields.io/badge/status-engineering%20prototype-F59E0B?style=flat-square">
</p>

保留原谱排版，在音符旁的留白处叠加很小的简谱音高提示；识别结果可以逐页校对、修订，并导出为带标注的 PDF 或 PNG。

<p align="center">
  <img src="assets/readme/annotated-score.png" width="560" alt="《小步舞曲》原谱上的黑色简谱音高标注局部">
  <br>
  <sub>公版《小步舞曲》上的黑色简谱音高标注 · 仅作效果展示，不是完整校订后的教学版本</sub>
</p>

数字只表示音高，不表示指法，也不替代五线谱上的节奏、奏法和表情记号。项目目标不是“一键生成简谱”，而是提供一个可以检查、可以修改、可以追溯的读谱辅助层。

## 为什么做这个

初学钢琴时，五线谱上的节奏和奏法通常还能跟着老师理解，但把每个音快速换算成简谱仍要反复练习。直接在原谱旁边给出音高提示，可以缩短这段换算过程，又不破坏原谱的版式和音乐信息。

因此项目遵循三条基本取舍：

- **原谱优先。** 输出始终保留原页的绘图、页序、裁剪和旋转，只增加矢量标注，不重新排版整首乐谱。
- **识别必须可校对。** OMR 结果不是标准答案。每个音都能查看、纠错、拖动、隐藏，保存为不可变修订。
- **失败要看得见。** 不确定的音符保留黄色提示，无法可靠关联原谱坐标的页面明确失败，不静默丢音或猜测。

## 界面一览

| 起始页 | 工作台 |
| :---: | :---: |
| [<img src="assets/readme/welcome.png" width="420" alt="起始页：导入钢琴谱或打开内置示例">](assets/readme/welcome.png) | [<img src="assets/readme/workbench.png" width="420" alt="工作台：查看并校对原谱上的简谱标注">](assets/readme/workbench.png) |
| 拖入 PDF / JPG / PNG，或打开内置的《小步舞曲》示例 | 在原谱上查看、校对和修订简谱音高标注 |

> 截图为开发验证环境中的界面示意；工作台支持中文 / English 与深浅主题，实际界面以当前版本为准。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 原谱叠加 | 在 PDF 原页上增加黑色简谱数字、升降号和八度点，保留原谱的 MediaBox、CropBox 与旋转 |
| 多页识别 | PDF 按页拆分任务，逐页渲染、识别、校验和标注；单页失败不影响其他页面继续处理 |
| 逐页校对 | 选择音符查看音名与八度，修改音高；拖动、隐藏单个标注，框选成组移动；漏掉的音符可在原谱上手动补录 |
| 谱号校对 | 原谱叠加自动/待确认/courtesy 谱号事件；按事件确认种类、大小、courtesy 或新增/删除，保存后按统一时间轴重算受影响音符并保留不可变修订 |
| 编辑体验 | 本机草稿、50 步撤销/重做、快捷键、修订版本只读、刷新后恢复 |
| 标注样式 | 自适应字号（单音约 7–10 pt）、3–16 pt 固定字号、黑色默认，也可选灰/蓝/红/绿或自定义 Hex |
| 多格式导出 | 整份合并 PDF、当前页 PDF、当前页 300 DPI PNG、按页分组的 PNG，以及识别结果的 MusicXML 预览 |
| 质量保护 | 谱号、八度、音高与 MusicXML 锚点一致性校验；异常时硬失败或写入可追踪警告 |
| 双运行模式 | 本机直接运行识谱栈，或通过 Agent 把单页任务分发到用户机器；服务器不信任客户端产物 |
| 本机引擎面板 | 自动下载/复用 Audiveris、依赖检查、修复、代理设置与缓存清理 |

## 使用流程

```mermaid
flowchart LR
  A[上传 PDF / JPG / PNG] --> B[拆分页任务并保存原件]
  B --> C[渲染识别图<br/>目标 300 DPI，按像素上限降档]
  C --> D[Audiveris 5.11.0 OMR]
  D --> E[ExportNotes 从 .omr 读取符头、音高、谱号和坐标]
  E --> F[谱号时间轴与门禁<br/>ClefTimeline / NeedsReview]
  F --> G[统一 PitchResolver 音高与留白布局]
  G --> H[标注 PDF / SVG 预览]
  H --> I[逐页校对与修订]
  I --> J[整份 PDF / 单页 PDF / PNG / MusicXML]
```

一次典型使用：

1. 在欢迎页上传清晰印刷的钢琴谱，或直接打开内置示例。
2. 等待逐页识别完成；缩略图会显示每页状态。
3. 打开页面，在右侧面板逐音核对，必要时修改、拖动或隐藏标注；遇到谱号警告时，可在原谱或检查器确认、修正谱号事件。
4. 保存为新的修订；历史修订保持只读。
5. 导出当前页 PDF、PNG，或把各页选中的修订合并成整份 PDF。

## 设计与边界

### 音高提示，不是简谱重排

标注由数字 1–7、变化音记号和高低八度点组成。音的时值、连奏、跳音、力度等仍由原五线谱表达。系统不会把整首乐谱重新排版成简谱，也不会把 MusicXML 的排版坐标直接当成原 PDF 的像素坐标。

### 两种音高编号方式

| 方式 | 规则 | 使用要求 |
| --- | --- | --- |
| **固定 C 对照（默认）** | C=1、D=2、E=3、F=4、G=5、A=6、B=7；变化音单独标记，C4 为无八度点的基准 | 新识别任务默认使用 |
| **首调** | 根据明确的主音计算音级，支持大调和自然小调，并可按物理小节声明转调 | 必须从第 1 小节给出调性 |

首调需要用户明确选调，系统不会仅凭调号猜测大小调。新识别任务默认使用固定 C，避免把调性推断与坐标验证混在一起。

### 首版支持范围

支持清晰的印刷体钢琴谱 PDF、JPG、PNG。手写谱、严重倾斜或透视变形的照片、任意复杂谱面的全自动正确识别，不属于首版承诺。谱号漏认、八度虚线不完整、符头未挂接到小节等异常会进入警告或失败路径，需要人工复核。

### 坐标链路

原谱叠加依赖完整的页坐标系：PDF 用户空间、识别图像素、浏览器 CSS 像素是三个不同的坐标空间。导出时只向原页增加矢量内容，保留原 CropBox、MediaBox、旋转和原绘图指令；图片输入也有明确的页面坐标系。几何变换必须可逆，不能用音符顺序猜配原谱位置。

## 技术架构

```mermaid
flowchart TB
  Web[Nuxt 4 工作台] -->|hey-api SDK / Zod / TanStack Query| Api[ASP.NET Core API]
  Api --> Db[(PostgreSQL)]
  Api --> Cache[(Redis 修订缓存)]
  Worker --> Cache
  Api --> Worker[Worker + TickerQ]
  Worker --> Runtime[Python runtime]
  Runtime --> Adapter[Java ExportNotes 适配器]
  Adapter --> Audiveris[Audiveris 5.11.0]
  Worker --> Files[(原稿 / 任务目录 / 产物)]
  Agent[MusicRecognition.Agent] -->|/api/agent/*| Api
  AppHost[Aspire AppHost] -.编排.-> Web
  AppHost -.编排.-> Api
  AppHost -.编排.-> Worker
  AppHost -.编排.-> Db
```

依赖方向保持从外层指向内层：`Domain <- Application <- Infrastructure`。`Api`、`Worker` 和 `Agent` 作为组合根引用内层；其中 `Agent` 只通过 `/api/agent/*` 与服务器协作，不直接访问服务器数据库。

Redis 只作为已就绪修订的只读缓存：缓存键为任务 ID 与版本号，不含访问令牌，默认 30 分钟过期（`RevisionCache:TtlMinutes`）；Redis 不可用时回源 PostgreSQL，一次失败后默认 15 秒内跳过缓存尝试（`RevisionCache:FailureBackoffSeconds`），健康检查报告 Degraded，未配置 `ConnectionStrings:redis` 时不启用缓存。Mapperly 在构建期生成任务实体到 `JobView` / `AgentTaskSummary` 的字段映射。

TickerQ 10.4.0（固定为 MIT OR Apache-2.0 的开源稳定版；10.5.0 起改为 source-available 并需要签名许可证证书）负责后台任务持久化与调度，ticker 表位于同一个 PostgreSQL 的 `ticker` schema。识谱并发由 `Recognition:WorkerCount` 控制（默认 1），排版另占 1 个 `maxConcurrency=1` 的专用槽位，TickerQ 全局并发为 `WorkerCount + 1`；批量导入时短排版不会被长识谱饿死。领域表仍是业务事实来源，`DispatchService` 作为 outbox 投递任务并在启动时接管旧 Hangfire 数字作业号上未完成的工作。

| 项目 | 职责 |
| --- | --- |
| **MusicRecognition.Domain** | 音高拼写、简谱换算、调性与转调、标注位置、修订快照等纯领域规则 |
| **MusicRecognition.Application** | 上传、识别、校对、修订、导出等用例，文件/识谱/存储/缓存端口，以及 Mapperly 编译期 DTO 映射 |
| **MusicRecognition.Infrastructure** | EF Core/PostgreSQL、TickerQ 调度、Redis 缓存、ToolEngine、文件存储、Audiveris 适配、本机引擎与遥测 |
| **MusicRecognition.Api** | Minimal API、认证与限流、OpenAPI 契约、错误响应 |
| **MusicRecognition.Worker** | 执行耗时识别与导出任务，写入任务目录和数据库 |
| **MusicRecognition.Agent** | 在用户机器领取单页任务并调用本地 runtime，不直接访问服务器数据库 |
| **MusicRecognition.Web** | Nuxt 4 工作台：上传、PDF.js 预览、SVG 标注、校对、修订与下载 |
| **MusicRecognition.AppHost** | Aspire 编排 API、Worker、Nuxt、PostgreSQL、Redis 与部署资源 |
| **MusicRecognition.ServiceDefaults** | WolverineFx.ServiceDefaults 提供的 Critter Stack OpenTelemetry 与健康检查默认配置，加上项目工具遥测、Aspire 服务发现与 HTTP 韧性 |

### 主要技术栈

| 层 | 选型 |
| --- | --- |
| 后端 | .NET 10 / ASP.NET Core 10、EF Core 10、Npgsql、TickerQ 10.4（与 EF Core 共用 PostgreSQL）、Redis 分布式缓存、Mapperly、CliWrap |
| 编排 | Aspire 13.6，开发期本机编排，发布期生成 Docker Compose |
| 前端 | Nuxt 4、Vue 3、TypeScript、Nuxt UI、Pinia、VueUse、TanStack Query、Zod |
| 谱面显示 | PDF.js 负责原谱渲染，SVG 负责标注层，OpenSheetMusicDisplay 负责 MusicXML 预览 |
| 识谱 | Audiveris 5.11.0（默认）、隔离的 Java 适配器、可选第二引擎 Copisteria 1.3.4、Python runtime（Poppler 渲染、ReportLab/pypdf 标注、音高校验、谱面字体选择） |
| 可选图像增强 | OpenCV：扫描光照预处理、谱面字体自动判断、漏认谱号补检、八度虚线恢复；图像增强默认不改变几何 |
| 数据与部署 | PostgreSQL、Redis、Docker Compose、GitHub Actions |

Java 适配器从同一个 Audiveris HeadInter 同时读取符头边界、音高、谱号和变化音，因此音符与原谱坐标的关联不依赖按顺序猜配。Python 负责渲染、布局、谱号时间轴与统一 `PitchResolver` 音高重算；C# 领域层持有音高/简谱编号规则、修订合并和门禁展示，不再维护第二套谱号音高算法。

## 仓库结构

```text
MusicRecognition.Domain/          领域模型与规则
MusicRecognition.Application/     用例、端口、DTO 与序列化
MusicRecognition.Infrastructure/  EF Core、TickerQ、存储、识谱与引擎适配
MusicRecognition.Api/             HTTP API 与 OpenAPI
MusicRecognition.Worker/          后台识别与导出
MusicRecognition.Agent/           服务端协调模式的本机执行客户端
MusicRecognition.Web/             Nuxt 4 工作台与同源代理
MusicRecognition.AppHost/         Aspire 资源编排
scripts/runtime/                  Python 工具、PDF 坐标、标注、校验、Java 适配器源码
scripts/setup/                    环境准备、Audiveris/Python/Poppler 安装
scripts/local/                    安装包版本机启动/停止脚本（开发入口在 AppHost）
scripts/ops/                      备份、隔离恢复与数据清理
tests/                            Python、.NET、前端契约、布局、SDK 与真实流程验收
tests/acceptance/                 真实样本复跑入口
tools/evaluation/                 识谱质量评估
docs/                             设计、阶段报告、故障诊断与运维说明
deploy/                           Dockerfile、Compose 模板与部署脚本
samples/                          公开样谱来源与许可说明
assets/readme/                    README 使用的效果图与界面截图
```

## 快速开始

### 环境要求

- Windows 10/11 x64（当前本机脚本的主要验证平台）
- PowerShell 7、.NET 10 SDK
- uv（用于创建项目 Python 虚拟环境和安装依赖；当前验证版本 0.14.0，需在 PATH 中可用）
- Node.js 与 npm（版本以 **MusicRecognition.Web/package.json** 和 CI 为准）
- Docker Desktop（本机模式用它运行 PostgreSQL 与 Redis）
- 首次准备需要网络；默认识谱在本机运行（Audiveris 使用 CPU；可选的 Copisteria 引擎可使用本机 GPU，通过 `COPISTERIA_DEVICE=cuda` 选择），谱面不会发到外部服务。可选的谱号视觉复核（clef-review）会把局部裁图发送到显式配置的模型，默认关闭

### 本机开发

```powershell
# 1. 准备 Python 环境、Audiveris、Poppler、字体与预编译适配器
pwsh -File scripts/setup/setup.ps1

# 可选：同时安装 OpenCV，用于光照预处理、谱号补检和八度虚线恢复
pwsh -File scripts/setup/setup.ps1 -WithOpenCV

# 2. 启动 API、Worker、Nuxt、PostgreSQL 和 Redis（唯一开发入口）
$appHost = 'MusicRecognition.AppHost/MusicRecognition.AppHost.csproj'
aspire start --apphost $appHost --non-interactive
aspire describe --apphost $appHost --non-interactive
```

开发入口通常为 **http://localhost:3000**，实际端口以 **aspire describe** 输出为准。Development 环境的 API 提供 **`/scalar/v1`** 作为 Scalar 接口调试页，OpenAPI JSON 为 **`/openapi/v1.json`**；生产环境不会映射这两个端点。日志查看与代理排障见 [Aspire 支持说明](docs/operations/aspire-agent-support.md)。

可选的本机 runtime 开发模式（与安装版使用同一份每用户 runtime，并显示本机引擎管理入口）：

```powershell
$env:LocalRuntime__Enabled = 'true'
# runtime 缺失/损坏时允许 AppHost 先运行 bootstrap-local-runtime.ps1 -WithOpenCV
$env:LocalRuntime__Bootstrap = 'true'
aspire start --apphost $appHost --non-interactive
```

默认 AppHost 使用仓库 `.tools` 与 `output/backend`；LocalRuntime 模式默认使用 `%LOCALAPPDATA%\MusicRecognition\runtime` 与 `%LOCALAPPDATA%\MusicRecognition\local`。可设置 `LocalRuntime__RuntimeRoot`、`LocalRuntime__DataRoot`、`LocalRuntime__TimeoutSeconds`。安装包仍使用独立的本机启动器，命令和状态见 [scripts/README.md](scripts/README.md) 与 [本地分发文档](docs/local/local-distribution.md)。

### 测试

```powershell
# Python、.NET 单元测试、前端契约、布局、SDK 一致性、类型与 Lint
pwsh -File tests/run.ps1

# 额外运行需要本机 Python 与真实工具链的基础设施集成测试
pwsh -File tests/run.ps1 -Integration

# 只验证解决方案构建
dotnet build MusicRecognition.slnx
```

真实样本的逐页识别、人工校对、PDF 合并与浏览器流程按 [验收说明](tests/acceptance/README.md) 单独执行，不包含在默认单元测试中。

### Docker Compose 部署

发布模式由 AppHost 生成 Compose 资源，目标为 Linux amd64：

```powershell
aspire deploy --apphost MusicRecognition.AppHost/MusicRecognition.AppHost.csproj --environment p5 --output-path output/p5-compose --non-interactive
```

默认 Web 监听 **http://127.0.0.1:3080**，API、Worker、PostgreSQL 和 Redis 只在内网；Aspire Dashboard 监听 **127.0.0.1:18888**。远程 HTTPS、反向代理、容量和备份策略见 [deploy/README.md](deploy/README.md) 与 [P5 运维说明](docs/operations/p5-operations.md)。不要用 **docker compose down -v** 作为日常停止方式，它可能删除持久数据。

## 识别质量与失败处理

识别链路不是“调用一次 OMR 就结束”，而是多层校验：

1. **页级任务隔离。** 每页有独立的识别目录、日志和错误记录；失败页可以重试，不会污染其他页。
2. **结构校验。** Audiveris 的符头必须能关联到小节、谱表和和弦；MusicXML 的音高集合会与原谱锚点做一致性检查。
3. **谱面字体匹配。** 运行时默认根据 PDF 内嵌字体提示或整音符/高音谱号模板自动判断 Bravura/Leland/Primus（整音符证据不足时用高音谱号复核），仍不确定时回落 Bravura，也可在上传时手动指定。MuseScore 4 等 Leland 谱面若按默认 Bravura 识别，整类无符干全音符和行中换谱号可能被漏掉；详见 [谱面字体选择](docs/recognition/music-font.md)。
4. **谱号与八度检查。** 行中换谱号、courtesy clef、8va/8vb 虚线都会单独扫描；谱号证据写入统一 `ClefTimeline`，由 `clef_gate` 决定 Pass/NeedsReview。证据不足、冲突或缺失行首时受影响音符跳过标注并在工作台突出显示，不会默认按上一个谱号继续；人工确认后按同一时间轴重算。
5. **部分识别也保留证据。** 无法挂接的符头不会被静默删除；能确认的音符继续导出，未识别部分在工作台显示黄色提示，并记录 **unrecognized-head** 等警告。另提供默认关闭的 [辅助漏音扫描](docs/recognition/auxiliary-note-scan.md)：用可选第二引擎 Copisteria 对账，找出 Audiveris 漏检的符头：高置信候选自动补录并走统一排版，低置信候选留给用户对照原谱确认后补录。
6. **不可变修订。** 每次保存生成新版本；样式、位置或人工谱号变化只重算/重新布局，不重跑 OMR；谱号修改在快照中保留前后时间轴与操作者。旧修订保持只读。

> 当前六页真实样本的验证结果约为 2,927 个已识别音符、2,592 个已放置标注、335 个待人工放置、9 个节奏待定。这些数字用于验证链路完整性，不是音高准确率；项目尚未建立整曲人工真值，不能据此宣称“全曲识别正确”。

> 谱号识别新架构（独立谱号时间轴、统一 PitchResolver、NeedsReview 门禁和按谱号校对）已落地，C2 的真实页人工基准与外部模型对比仍待完成；实现与验收见 [谱号补检](docs/recognition/clef-review.md)，旧 raw 无时间轴时需要重新识别。

## 当前状态

- **P0–P3 的本机闭环已经打通**：上传、拆分页任务、Audiveris 识别、坐标映射、简谱音高、留白布局、逐页校对、不可变修订、整份合并导出和浏览器下载均有真实样本验证。前端通过生成的 hey-api SDK、类型和 Zod 校验访问 API；TanStack Query 管理任务轮询和服务端状态，Pinia 管理本机草稿与撤销历史。
- **C5/C6 谱号工作台与收口**：原谱叠加与检查器支持确认/修改/新增/删除谱号事件；保存后写入不可变修订并重算受影响音符，保留操作者与前后时间轴。接受/待确认/跳过策略已集中到 `clef/gate.py`，真实样本和浏览器验收记录见 [谱号补检](docs/recognition/clef-review.md#2026-12-19-c5c6-实现与验收)。
- **真实样本复跑**：同一份六页真实 PDF 已重新跑通上传、逐页打开校对、保存修订、整份黑色标注合并与浏览器下载，独立验证保留原谱内容与页序。仍有漏识别、节奏/声部不确定及待人工放置的标注；全曲人工音高真值、真实 iOS / Safari 与生产发布尚未验收，依赖审计剩余问题见 [P3 多页报告](docs/reports/p3-multipage.md)。
- **P5 部署与运维**：已完成本机 Docker Compose 部署、Linux 工具链、持久卷、限流、Worker 正常中断恢复、成对备份/隔离还原与过期清理演练。部署 Web 默认 **http://127.0.0.1:3080**，开发入口仍为 **http://localhost:3000**。P5 整阶段尚未验收：前端已知漏洞、远程主机与 HTTPS、生产容量、持续备份告警和实际使用反馈仍待完成。

> 这是一个可运行、可验收的工程原型，不是生产就绪的在线服务。涉及真实用户谱面时，请先阅读 [隐私说明](docs/operations/privacy.md)，并在本机或受控环境中验证。

## 文档地图

完整索引、状态说明和按主题的阅读顺序见 [docs/README.md](docs/README.md)。

- 产品与架构：[设计方案](docs/architecture/design.md)、[分阶段实施](docs/architecture/implementation-plan.md)、[脚本与测试目录](docs/architecture/repository-layout.md)
- 标注与工作台：[自适应字号](docs/annotation/adaptive-font-sizing.md)、[下方优先布局](docs/annotation/below-first-layout.md)、[谱号补检](docs/recognition/clef-review.md)、[谱号识别新架构](docs/recognition/clef-architecture.md)、[辅助漏音扫描](docs/recognition/auxiliary-note-scan.md)、[快捷键](docs/annotation/keyboard-shortcuts.md)
- 本地运行与发布：[本地 Audiveris](docs/local/local-audiveris-bootstrap.md)、[安装与更新](docs/local/local-distribution.md)、[路径布局](docs/architecture/layout-modularization.md)、[隐私](docs/operations/privacy.md)、[签名](docs/operations/release-signing.md)
- 运维与验收：[P5 部署](docs/operations/p5-operations.md)、[P5 使用验收](docs/reports/p5-user-acceptance.md)、[CI](docs/operations/ci.md)
- 其他入口：[样谱出处](samples/README.md)、[环境准备](scripts/README.md)、[测试与验收](tests/README.md)、[部署](deploy/README.md)、[备份恢复](scripts/ops/README.md)

## 第三方组件与许可

识谱默认使用 [Audiveris](https://github.com/Audiveris/audiveris) 5.11.0，以隔离的批处理适配器调用；Audiveris 采用 AGPL-3.0，正式产品分发前需要确认集成方式与许可义务。其他依赖、版本和声明见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

README 中的《小步舞曲》效果图来自内置公版示例，来源与许可见 [samples/README.md](samples/README.md)。