# MusicRecognition 待办清单

> 谱号识别新架构的实施任务另见 [谱号识别架构待办](docs/recognition/clef-architecture-todolist.md)。

- 更新时间：2026-12-09
- 分支：`feat/local-audiveris-bootstrap`
- HEAD：`ab0df1f`
- 当前状态：P0–P6 已完成；工作树尚未提交

## 0. 当前基线

已完成的部分：

- 布局解析已集中到 `MusicRecognition.Infrastructure/Configuration/Layout/` 和 `scripts/lib/layout.ps1`。
- 开发版、安装版、Agent 的路径来源已有跨语言契约：`tests/layout/layout-cases.json`。
- `docs/layout-modularization.md` 已记录 P0–P6 的实现、验证和风险。
- 最近一次完整构建：0 警告 0 错误。
- 最近一次 `tests/run.ps1`：Python 125、Domain 37、Infrastructure 66、前端单元 19 全部通过。
- 最近一次发布自测：`verify-release-tools.ps1` 15/15，191 秒，合成 bundle。
- 当前工作树：17 个已修改文件 + 6 组未跟踪内容（含本文件）；未提交、未推送。

已知限制：

- 隔离 `--artifacts-path` 下 `dotnet test` 的 testhost 仍可能报 `Win32Exception(5)`；普通输出路径和 `tests/run.ps1` 已通过，不能把隔离路径说成 VSTest 全绿。
- 发布自测使用 `-SkipBuild` 合成 staging，不等同于当前二进制真实打包安装验收。
- 未覆盖完整 GB 级 runtime、代码签名、Docker/真实识谱任务。

---

## 1. 立即执行：AppHost 宿主配置收口（P6.5）

### 背景

AppHost 里的 5 个环境变量仍然需要，不能因为 P5/P6 抽出了 `LayoutResolver` 就删除：

- `Recognition__RepositoryRoot`：`RecognitionOptions.RepositoryRoot` 默认是空字符串，DI 启动校验会拒绝。
- `Recognition__DataRoot`：默认也是空字符串，同样会被拒绝。
- `Recognition__Python`：默认是 `python`，但 AppHost 要传项目 `.tools/poc-python` 解释器。
- `Recognition__ApplyMigrationsOnStart=false`：API/Worker 默认 `true`，本地迁移由 `api-migrations` 资源负责；API 和 Worker 两份都要设。
- `ASPNETCORE_ENVIRONMENT`：控制 API 是否走 Development（例如 OpenAPI），不是布局必需，但建议保留以保持行为确定。

所以优化方向不是删变量，而是消除 API/Worker 的重复注入。

### 任务

- [ ] **1.1 记录基线**：确认 API 和 Worker 当前各注入 5 个环境变量，值分别为 `repository.Root`、`output/backend`、`python`、`builder.Environment.EnvironmentName`、`false`。
- [ ] **1.2 提取数据根**：在 `MusicRecognition.AppHost/AppHost.cs` 中只计算一次 `dataRoot = Path.Combine(root, "output", "backend")`。
- [ ] **1.3 新增 helper**：在 AppHost 增加本地静态方法 `ConfigureRecognition`，集中写入 5 个环境变量。
- [ ] **1.4 替换重复链**：API 和 Worker 各调用一次 helper，环境变量名、值、顺序语义不变。
- [ ] **1.5 修正注释**：把 `RecognitionOptions` 中“每个参数都有默认值，本地开发不配置也能先跑起来”改成“路径类参数由宿主显式提供；缺失时启动校验失败”。
- [ ] **1.6 构建**：`dotnet build MusicRecognition.slnx --artifacts-path output/validation/apphost-env --nologo -v minimal`，要求 0 警告 0 错误。
- [ ] **1.7 Aspire 冒烟**：启动 AppHost，`aspire describe` 确认 api、worker、web 均 Healthy；请求 API `/health` 和开发环境 OpenAPI；停止 AppHost。
- [ ] **1.8 工作树检查**：`git diff --check`；确认没有新增服务、端口、数据库表或 state 字段。
- [ ] **1.9 记录**：在 `docs/layout-modularization.md` 增加 P6.5 小节（如实际实施）。
- [ ] **1.10 提交**：等用户确认后，单独提交“AppHost 宿主配置收口”。

### 参考 helper 形状

```csharp
var dataRoot = Path.Combine(root, "output", "backend");

api = ConfigureRecognition(
    api,
    repository.Root,
    dataRoot,
    python,
    builder.Environment.EnvironmentName);

static IResourceBuilder<ProjectResource> ConfigureRecognition(
    IResourceBuilder<ProjectResource> resource,
    string repositoryRoot,
    string dataRoot,
    string python,
    string environmentName)
{
    return resource
        .WithEnvironment("Recognition__RepositoryRoot", repositoryRoot)
        .WithEnvironment("ASPNETCORE_ENVIRONMENT", environmentName)
        .WithEnvironment("Recognition__DataRoot", dataRoot)
        .WithEnvironment("Recognition__Python", python)
        .WithEnvironment("Recognition__ApplyMigrationsOnStart", "false");
}
```

需要 `using Aspire.Hosting.ApplicationModel;`。

### 完成标准

- API/Worker 的 5 个环境变量名称和值与改动前完全一致。
- 两组重复配置变成一个 helper，未来新增变量只改一处。
- 构建 0 警告 0 错误；AppHost 冒烟通过；`git diff --check` 通过。
- 不修改 `RecognitionOptions` 的公开属性、默认值、DI 校验、`state.json` 或迁移语义。

预计 30 分钟内完成，低风险。

---

## 2. 发布验收缺口（P6 遗留）

这些不是 P6 代码未完成，而是 P6 明确未覆盖的真实验收；需要时逐项补。

- [ ] **2.1 当前二进制真实打包**：用当前工作树运行 `build-local-bundle.ps1`（不使用 `-SkipBuild`），记录文件数、字节数、zip 大小和 SHA256。
- [ ] **2.2 真实安装/启动/卸载**：安装到临时自定义根，执行 `bin/launcher.ps1 -Status`，确认 current 版本、ready 状态、data/runtime 位置；再卸载并检查保留/清理策略。
- [ ] **2.3 完整 runtime**：使用 `-IncludeRuntime` 打包完整多 GB runtime，核对 runtime.json、engines/audiveris、Python、Poppler、字体和哈希。
- [ ] **2.4 代码签名**：自测只覆盖“未签名拒绝”；需要真实证书验证签名安装、签名更新和篡改拒绝。
- [ ] **2.5 Docker/真实任务**：用 Compose 启动 API/Worker/Postgres/Web，跑一次真实识谱和导出，检查卷、健康检查和日志。
- [ ] **2.6 隔离 testhost 问题**：定位 `--artifacts-path` 下 `Win32Exception(5)` 是本机句柄/杀软/路径问题还是可规避；在定位前保留“普通输出路径通过、隔离路径未通过”的如实记录。

完成标准：每条都记录实际命令、版本、结果和产物哈希；未执行的项不能写成通过。

---

## 3. 中期方案：HostProfile（待决策，不立即做）

当前开发版、安装版、容器使用的路径来源不同。如果未来要真正统一，再引入 HostProfile，而不是继续在 AppHost 里堆默认值。

- [ ] **3.1 决策**：确认是否真的需要统一开发/安装/容器启动配置；如果不需要，关闭本节，不做额外抽象。
- [ ] **3.2 定义 profile**：至少覆盖 `Development`、`Local`、`Installed`、`Container` 四种模式，字段包括 RepositoryRoot、DataRoot、RuntimeRoot、Python、ApplyMigrationsOnStart、EnvironmentName。
- [ ] **3.3 C# resolver**：AppHost 只选择 Development profile；不把安装版逻辑硬编码进 AppHost。
- [ ] **3.4 PowerShell resolver**：`start-local.ps1`、`launcher.ps1`、bundle 启动脚本选择 Local/Installed profile。
- [ ] **3.5 跨语言契约**：增加 `tests/layout/host-profile-cases.json`，C# 与 PowerShell 共用用例。
- [ ] **3.6 入口迁移**：按“先只读选择、后替换写入者”的顺序迁移，不同时改 `runtime.json` 和 `state.json`。
- [ ] **3.7 文档/ADR**：记录为什么需要 profile、各模式的字段来源和回滚方式。

完成标准：同一 profile 在 C#/PowerShell 得到相同结果；任一入口缺少必需字段时启动即失败并给出明确错误码。

注意：这个方案会改变启动语义，不要和 P6.5 的 5 行收口同批做。

---

## 4. 可选：P7 抽取布局项目

原清单中 P7 保持可选，当前条件未到。

- [ ] **4.1 条件检查**：出现第二个 C# 宿主、独立安装器 CLI，或需要脱离 Infrastructure 复用 `Layout/` 时再启动。
- [ ] **4.2 抽项目**：新增 `MusicRecognition.Layout`，迁移 `LayoutPaths`、`InstallationLayout`、`RepositoryLayout`、`RuntimeLayout`、`LayoutResolver`、`RecognitionPaths`，保留现有命名空间兼容层。
- [ ] **4.3 回归**：C#/PowerShell cases 不变，构建和布局测试通过。

条件不满足时保持 `[ ]`，不做“为了分层而分层”的项目拆分。

---

## 5. 提交与工作树清理

当前分支 `feat/local-audiveris-bootstrap`，HEAD `ab0df1f`，工作树未提交。建议先审阅再提交，不要直接 `git add .`。

- [ ] **5.1 审阅**：检查 `git status --short` 和 `git diff`，排除 `output/`、`tmp/`、`.tools/` 等本机数据。
- [ ] **5.2 拆分提交**：建议按“布局 C# 核心与测试 → PowerShell 布局库与脚本迁移 → AppHost/launcher 接入 → 文档与验证记录”拆分。
- [ ] **5.3 提交前验证**：重新跑构建、布局测试/契约脚本和必要的发布自测。
- [ ] **5.4 推送**：只有用户明确要求时再 push。

不要声称已提交，直到实际产生 commit。

---

## 6. 已完成归档（P0–P6）

- [x] **P0** 基线与边界：记录开发版、安装版、Agent 的路径来源；确认只做路径解析。
- [x] **P1** 纯 C# 布局核心：`LayoutPaths`、`InstallationLayout`、`RepositoryLayout`、`RuntimeLayout`、`LayoutResolver`、`RecognitionPaths`。
- [x] **P2** 配置委托：`RecognitionOptions`、`LocalHostOptions` 委托布局类型，公开 API 不变。
- [x] **P3** PowerShell 共享布局：`scripts/lib/layout.ps1`，迁移安装/更新/卸载/launcher/启动/打包脚本。
- [x] **P4** 跨语言契约：`tests/layout/layout-cases.json`、C# `LayoutContractTests`、`verify-layout.ps1`（37 checks）。
- [x] **P5** AppHost 接入与安装版校验：`RepositoryLayout`、launcher 的 state/current/runtime/manifest 校验（12 checks）。
- [x] **P6** 文档、去重、全量验证：P6 记录在 `docs/layout-modularization.md` 6.4；DoD 8 项已完成。

---

## 7. 边界与“不做”

- 不新增服务、端口、数据库表或常驻进程。
- 不把 `RepositoryRoot`/`DataRoot` 改成仓库路径默认值；安装版和容器不适用。
- 不把 `ApplyMigrationsOnStart` 全局默认改成 `false`；独立运行和容器部署仍依赖启动迁移。
- 不删除 `ASPNETCORE_ENVIRONMENT` 来减少行数；它影响 API 的 Development 行为。
- 不在 P7 条件未满足时抽布局项目。
- 不把隔离 `--artifacts-path` 下 `dotnet test` 的结果说成 VSTest 全绿。

---

## 8. 建议执行顺序

1. 完成第 1 节 P6.5，先拿到低风险的配置收口。
2. 需要交付安装版时，执行第 2 节 2.1–2.3。
3. 只有确认要统一多宿主启动方式时，才启动第 3 节 HostProfile。
4. 第 4 节 P7 保持观望。
5. 任何提交前先做第 5 节审阅。
