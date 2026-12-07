# MusicRecognition

给钢琴初学者的五线谱简谱音高辅助标注工具。它保留原谱排版，在音符旁的留白处叠加很小的简谱音高提示；识别结果可以逐页校对、修订，并导出为带标注的 PDF 或 PNG。

数字只表示音高，不表示指法，也不替代五线谱上的节奏、奏法和表情记号。项目目标不是“一键生成简谱”，而是提供一个可以检查、可以修改、可以追溯的读谱辅助层。

## 为什么做这个

初学钢琴时，五线谱上的节奏和奏法通常还能跟着老师理解，但把每个音快速换算成简谱仍要反复练习。直接在原谱旁边给出音高提示，可以缩短这段换算过程，又不破坏原谱的版式和音乐信息。

因此项目遵循三条基本取舍：

- **原谱优先。** 输出始终保留原页的绘图、页序、裁剪和旋转，只增加矢量标注，不重新排版整首乐谱。
- **识别必须可校对。** OMR 结果不是标准答案。每个音都能查看、纠错、拖动、隐藏，保存为不可变修订。
- **失败要看得见。** 不确定的音符保留黄色提示，无法可靠关联原谱坐标的页面明确失败，不静默丢音或猜测。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 原谱叠加 | 在 PDF 原页上增加黑色简谱数字、升降号和八度点，保留原谱的 MediaBox、CropBox 与旋转 |
| 多页识别 | PDF 按页拆分任务，逐页渲染、识别、校验和标注；单页失败不影响其他页面继续处理 |
| 逐页校对 | 选择音符查看音名与八度，修改音高；拖动、隐藏单个标注，框选成组移动 |
| 编辑体验 | 本机草稿、50 步撤销/重做、快捷键、修订版本只读、刷新后恢复 |
| 标注样式 | 自适应字号（单音约 7–10 pt）、3–16 pt 固定字号、黑色默认，也可选灰/蓝/红/绿或自定义 Hex |
| 多格式导出 | 整份合并 PDF、当前页 PDF、当前页 300 DPI PNG、按页分组的 PNG，以及识别结果的 MusicXML 预览 |
| 质量保护 | 谱号、八度、音高与 MusicXML 锚点一致性校验；异常时硬失败或写入可追踪警告 |
| 双运行模式 | 本机直接运行识谱栈，或通过 Agent 把单页任务分发到用户机器；服务器不信任客户端产物 |
| 本机引擎面板 | 自动下载/复用 Audiveris、依赖检查、修复、代理设置与缓存清理 |

## 使用流程

~~~mermaid
flowchart LR
  A[上传 PDF / JPG / PNG] --> B[拆分页任务并保存原件]
  B --> C[渲染识别图<br/>目标 300 DPI，按像素上限降档]
  C --> D[Audiveris 5.11.0 OMR]
  D --> E[ExportNotes 从 .omr 读取符头、音高、谱号和坐标]
  E --> F[音乐结构校验<br/>谱号 / 八度 / 音高一致性]
  F --> G[简谱音高与留白布局]
  G --> H[标注 PDF / SVG 预览]
  H --> I[逐页校对与修订]
  I --> J[整份 PDF / 单页 PDF / PNG / MusicXML]
~~~

一次典型使用：

1. 在欢迎页上传清晰印刷的钢琴谱，或直接打开内置示例。
2. 等待逐页识别完成；缩略图会显示每页状态。
3. 打开页面，在右侧面板逐音核对，必要时修改、拖动或隐藏标注。
4. 保存为新的修订；历史修订保持只读。
5. 导出当前页 PDF、PNG，或把各页选中的修订合并成整份 PDF。

## 设计与边界

### 音高提示，不是简谱重排

标注由数字 1–7、变化音记号和高低八度点组成。音的时值、连奏、跳音、力度等仍由原五线谱表达。系统不会把整首乐谱重新排版成简谱，也不会把 MusicXML 的排版坐标直接当成原 PDF 的像素坐标。

### 两种音高编号方式

- **固定 C 对照（默认）：** C=1、D=2、E=3、F=4、G=5、A=6、B=7；变化音单独标记，C4 为无八度点的基准。
- **首调：** 根据明确的主音计算音级，支持大调和自然小调，并可按物理小节声明转调；使用首调时必须从第 1 小节给出调性。

首调需要用户明确选调，系统不会仅凭调号猜测大小调。新识别任务默认使用固定 C，避免把调性推断与坐标验证混在一起。

### 首版支持范围

支持清晰的印刷体钢琴谱 PDF、JPG、PNG。手写谱、严重倾斜或透视变形的照片、任意复杂谱面的全自动正确识别，不属于首版承诺。谱号漏认、八度虚线不完整、符头未挂接到小节等异常会进入警告或失败路径，需要人工复核。

### 坐标链路

原谱叠加依赖完整的页坐标系：PDF 用户空间、识别图像素、浏览器 CSS 像素是三个不同的坐标空间。导出时只向原页增加矢量内容，保留原 CropBox、MediaBox、旋转和原绘图指令；图片输入也有明确的页面坐标系。几何变换必须可逆，不能用音符顺序猜配原谱位置。

## 技术架构

~~~mermaid
flowchart TB
  Web[Nuxt 4 工作台] -->|hey-api SDK / Zod / TanStack Query| Api[ASP.NET Core API]
  Api --> Db[(PostgreSQL)]
  Api --> Worker[Worker + Hangfire]
  Worker --> Runtime[Python runtime]
  Runtime --> Adapter[Java ExportNotes 适配器]
  Adapter --> Audiveris[Audiveris 5.11.0]
  Worker --> Files[(原稿 / 任务目录 / 产物)]
  Agent[MusicRecognition.Agent] -->|/api/agent/*| Api
  AppHost[Aspire AppHost] -.编排.-> Web
  AppHost -.编排.-> Api
  AppHost -.编排.-> Worker
  AppHost -.编排.-> Db
~~~

依赖方向保持从外层指向内层：

~~~text
Domain <- Application <- Infrastructure
                         ^
                    Api / Worker / Agent（组合根）
~~~

| 项目 | 职责 |
| --- | --- |
| **MusicRecognition.Domain** | 音高拼写、简谱换算、调性与转调、标注位置、修订快照等纯领域规则 |
| **MusicRecognition.Application** | 上传、识别、校对、修订、导出等用例，以及文件、识谱、存储端口 |
| **MusicRecognition.Infrastructure** | EF Core/PostgreSQL、Hangfire、ToolEngine、文件存储、Audiveris 适配、本机引擎与遥测 |
| **MusicRecognition.Api** | Minimal API、认证与限流、OpenAPI 契约、错误响应 |
| **MusicRecognition.Worker** | 执行耗时识别与导出任务，写入任务目录和数据库 |
| **MusicRecognition.Agent** | 在用户机器领取单页任务并调用本地 runtime，不直接访问服务器数据库 |
| **MusicRecognition.Web** | Nuxt 4 工作台：上传、PDF.js 预览、SVG 标注、校对、修订与下载 |
| **MusicRecognition.AppHost** | Aspire 编排 API、Worker、Nuxt、PostgreSQL 与部署资源 |
| **MusicRecognition.ServiceDefaults** | 健康检查、OpenTelemetry 与服务发现默认配置 |

### 主要技术栈

| 层 | 选型 |
| --- | --- |
| 后端 | .NET 10 / ASP.NET Core 10、EF Core 10、Npgsql、Hangfire + PostgreSQL、CliWrap |
| 编排 | Aspire 13.6，开发期本机编排，发布期生成 Docker Compose |
| 前端 | Nuxt 4、Vue 3、TypeScript、Nuxt UI、Pinia、VueUse、TanStack Query、Zod |
| 谱面显示 | PDF.js 负责原谱渲染，SVG 负责标注层，OpenSheetMusicDisplay 负责 MusicXML 预览 |
| 识谱 | Audiveris 5.11.0、隔离的 Java 适配器、Python runtime（Poppler 渲染、ReportLab/pypdf 标注、音高校验） |
| 可选图像增强 | OpenCV：扫描光照预处理、漏认谱号补检、八度虚线恢复；默认不改变几何 |
| 数据与部署 | PostgreSQL、Docker Compose、GitHub Actions |

Java 适配器从同一个 Audiveris HeadInter 同时读取符头边界、音高、谱号和变化音，因此音符与原谱坐标的关联不依赖按顺序猜配。Python 只负责渲染、布局与导出，音高规则由 C# 领域层持有。

## 仓库结构

~~~text
MusicRecognition.Domain/          领域模型与规则
MusicRecognition.Application/     用例、端口、DTO 与序列化
MusicRecognition.Infrastructure/  EF Core、Hangfire、存储、识谱与引擎适配
MusicRecognition.Api/             HTTP API 与 OpenAPI
MusicRecognition.Worker/          后台识别与导出
MusicRecognition.Agent/           服务端协调模式的本机执行客户端
MusicRecognition.Web/             Nuxt 4 工作台与同源代理
MusicRecognition.AppHost/         Aspire 资源编排
scripts/runtime/                  Python 工具、PDF 坐标、标注、校验、Java 适配器源码
scripts/setup/                    环境准备、Audiveris/Python/Poppler 安装
scripts/local/                    本机 API/Worker/Nuxt/PostgreSQL 启动脚本
scripts/ops/                      备份、隔离恢复与数据清理
tests/                            Python、.NET、前端契约、布局、SDK 与真实流程验收
tests/acceptance/                 真实样本复跑入口
tools/evaluation/                 识谱质量评估
docs/                             设计、阶段报告、故障诊断与运维说明
deploy/                           Dockerfile、Compose 模板与部署脚本
samples/                          公开样谱来源与许可说明
~~~

## 快速开始

### 环境要求

- Windows 10/11 x64（当前本机脚本的主要验证平台）
- PowerShell 7、.NET 10 SDK
- Node.js 与 npm（版本以 **MusicRecognition.Web/package.json** 和 CI 为准）
- Docker Desktop（本机模式只用它运行 PostgreSQL）
- 首次准备需要网络；默认识谱全程在本机 CPU 上运行，谱面不会发到外部服务。可选的谱号视觉复核（clef-review）会把局部裁图发送到显式配置的模型，默认关闭

### 本机一键运行

~~~powershell
# 1. 准备 Python 环境、Audiveris、Poppler、字体与预编译适配器
pwsh -File scripts/setup/setup.ps1

# 可选：同时安装 OpenCV，用于光照预处理、谱号补检和八度虚线恢复
pwsh -File scripts/setup/setup.ps1 -WithOpenCV

# 2. 启动 API、Worker、Nuxt 和 PostgreSQL
pwsh -File scripts/local/start-local.ps1
~~~

打开 **http://127.0.0.1:3000**。默认端口为 Web 3000、API 5080、Worker 5081、PostgreSQL 55432；可用脚本参数修改。停止并保留任务数据：

~~~powershell
pwsh -File scripts/local/stop-local.ps1
~~~

首次运行 **start-local.ps1** 也会检查并补齐 runtime；如果只想验证已有环境，可加 **-SkipRuntimeBootstrap**。完整参数、数据目录和离线代理配置见 [scripts/README.md](scripts/README.md)。

### 用 Aspire 开发

~~~powershell
$appHost = 'MusicRecognition.AppHost/MusicRecognition.AppHost.csproj'
aspire start --apphost $appHost --non-interactive
aspire describe --apphost $appHost --non-interactive
~~~

开发入口通常为 **http://localhost:3000**，实际端口以 **aspire describe** 输出为准。日志查看与代理排障见 [Aspire 支持说明](docs/aspire-agent-support.md)。

### 测试

~~~powershell
# Python、.NET 单元测试、前端契约、布局、SDK 一致性、类型与 Lint
pwsh -File tests/run.ps1

# 额外运行需要本机 Python 与真实工具链的基础设施集成测试
pwsh -File tests/run.ps1 -Integration

# 只验证解决方案构建
dotnet build MusicRecognition.slnx
~~~

真实样本的逐页识别、人工校对、PDF 合并与浏览器流程按 [验收说明](tests/acceptance/README.md) 单独执行，不包含在默认单元测试中。

### Docker Compose 部署

发布模式由 AppHost 生成 Compose 资源，目标为 Linux amd64：

~~~powershell
aspire deploy --apphost MusicRecognition.AppHost/MusicRecognition.AppHost.csproj --environment p5 --output-path output/p5-compose --non-interactive
~~~

默认 Web 监听 **http://127.0.0.1:3080**，API、Worker 和 PostgreSQL 只在内网；Aspire Dashboard 监听 **127.0.0.1:18888**。远程 HTTPS、反向代理、容量和备份策略见 [deploy/README.md](deploy/README.md) 与 [P5 运维说明](docs/p5-operations.md)。不要用 **docker compose down -v** 作为日常停止方式，它可能删除持久数据。

## 识别质量与失败处理

识别链路不是“调用一次 OMR 就结束”，而是多层校验：

1. **页级任务隔离。** 每页有独立的识别目录、日志和错误记录；失败页可以重试，不会污染其他页。
2. **结构校验。** Audiveris 的符头必须能关联到小节、谱表和和弦；MusicXML 的音高集合会与原谱锚点做一致性检查。
3. **谱号与八度检查。** 行中换谱号、courtesy clef、8va/8vb 虚线都会单独扫描。证据不足时整页失败或写入警告，而不是默认按上一个谱号继续。
4. **部分识别也保留证据。** 无法挂接的符头不会被静默删除；能确认的音符继续导出，未识别部分在工作台显示黄色提示，并记录 **unrecognized-head** 等警告。
5. **不可变修订。** 每次保存生成新版本；样式或位置变化只重新布局，不重跑 OMR。旧修订保持只读。

当前六页真实样本的验证结果约为 2,927 个已识别音符、2,592 个已放置标注、335 个待人工放置、9 个节奏待定。这个数字用于验证链路完整性，不是音高准确率；项目尚未建立整曲人工真值，不能据此宣称“全曲识别正确”。

## 当前状态

**P0–P3 的本机闭环已经打通：** 上传、拆分页任务、Audiveris 识别、坐标映射、简谱音高、留白布局、逐页校对、不可变修订、整份合并导出和浏览器下载均有真实样本验证。前端通过生成的 hey-api SDK、类型和 Zod 校验访问 API；TanStack Query 管理任务轮询和服务端状态，Pinia 管理本机草稿与撤销历史。

同一份六页真实 PDF 已重新跑通上传、逐页打开校对、保存修订、整份黑色标注合并与浏览器下载，独立验证保留原谱内容与页序。仍有漏识别、节奏/声部不确定及待人工放置的标注；全曲人工音高真值、真实 iOS / Safari 与生产发布尚未验收，依赖审计剩余问题见 [P3 多页报告](docs/p3-multipage.md)。

**P5 已完成本机 Docker Compose 部署、Linux 工具链、持久卷、限流、Worker 正常中断恢复、成对备份/隔离还原与过期清理演练。** 部署 Web 默认 **http://127.0.0.1:3080**，开发入口仍为 **http://localhost:3000**。P5 整阶段尚未验收：前端已知漏洞、远程主机与 HTTPS、生产容量、持续备份告警和实际使用反馈仍待完成。

> 这是一个可运行、可验收的工程原型，不是生产就绪的在线服务。涉及真实用户谱面时，请先阅读 [隐私说明](docs/privacy.md)，并在本机或受控环境中验证。

## 文档地图

### 产品与设计

- [设计方案与产品边界](docs/design.md)
- [分阶段实施与验收](docs/implementation-plan.md)
- [标注字号、颜色与样式](docs/annotation-style.md)
- [工作台快捷键](docs/keyboard-shortcuts.md)

### 识别、坐标与质量

- [P0 可行性报告](docs/poc-report.md)
- [P1 后端设计与复跑](docs/p1-backend.md)
- [P1 验证报告](docs/p1-report.md)
- [音高一致性失败修复与三页真实谱验证](docs/pitch-consistency-fix.md)
- [谱号补检与 courtesy clef 处理](docs/clef-review.md)
- [Ninelie 页眉八度误识别修复](docs/octave-header-fix.md)
- [Python 修复与 OpenCV A/B 验证](docs/opencv-validation.md)
- [Poppler 路径、启动依赖检查与两页真实谱验证](docs/poppler-runtime-validation.md)
- [PDF 输入校验](docs/pdf-input-validation.md)
- [失败诊断与任务目录](docs/failure-diagnostics.md)
- [后端诊断日志](docs/backend-diagnostics.md)
- [下方优先标注与真实谱验证](docs/below-first-layout.md)
- [自适应字号与密集和弦验证](docs/adaptive-font-sizing.md)

### 工作台与接口

- [P2 工作台设计与验证](docs/p2-workbench.md)
- [P3 多页识别与导出](docs/p3-multipage.md)
- [P3 OpenAPI、SDK 与 Query 验证](docs/p3-api-query.md)
- [MusicXML 网页渲染试用](docs/musicxml-preview.md)

### 部署、安装与运维

- [P5 Docker Compose 部署与运维](docs/p5-operations.md)
- [P5 初学者与教师使用验收](docs/p5-user-acceptance.md)
- [本地 Audiveris 引导、安装与分发](docs/local-audiveris-bootstrap.md)
- [本地分发包安装与更新](docs/local-distribution.md)
- [代码签名与 SmartScreen 评估](docs/release-signing.md)
- [隐私说明](docs/privacy.md)
- [依赖版本集中管理](docs/dependency-management.md)
- [TickerQ / Hangfire 评估](docs/scheduler-evaluation.md)
- [GitHub Actions 持续集成](docs/ci.md)
- [脚本目录整理与验证](docs/repository-layout.md)
- [Aspire AI 代理支持与运行检查](docs/aspire-agent-support.md)
- [CliWrap 工具调用验证](docs/cliwrap-validation.md)
- [Docker Compose 部署说明](deploy/README.md)
- [部署 CI/CD](deploy/ci-cd.md)
- [备份、恢复与清理](scripts/ops/README.md)

### 样谱、环境与测试

- [样谱出处与许可](samples/README.md)
- [环境准备与运行工具](scripts/README.md)
- [测试与验收入口](tests/README.md)
- [一键复跑说明](tests/acceptance/README.md)
- [识谱质量评估](tools/evaluation/README.md)

## 第三方组件与许可

识谱默认使用 [Audiveris](https://github.com/Audiveris/audiveris) 5.11.0，以隔离的批处理适配器调用；Audiveris 采用 AGPL-3.0，正式产品分发前需要确认集成方式与许可义务。其他依赖、版本和声明见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
