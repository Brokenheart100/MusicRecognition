# 路径布局模块化实施清单

> 状态：待执行
>
> 范围：只做“路径布局模块”，不改识谱 runtime，不新建微服务，不先抽独立项目。
>
> 目标：让开发版、安装版、Agent 用同一套路径规则，消除重复的默认根和路径拼接。

## 1. 目标

把“位置管理”收成一个薄模块：

1. **纯解析**：输入安装根、版本、数据根，输出所有路径；不读文件、不发网络请求。
2. **入口决定模式**：开发版、安装版、Agent 由入口选择布局，解析器不猜。
3. **单一事实源**：安装器写状态，launcher 读状态，API/Worker 只消费解析结果。
4. **跨语言一致**：C# 与 PowerShell 对同一组输入输出完全一致，并有契约测试。
5. **不引入分布式复杂度**：不新增服务、端口、进程或数据库表。

## 2. 非目标

- 不把 AppHost 改造成产品运行时。
- 不默认迁移识谱引擎 runtime；runtime 仍由 `runtime.json` / `-RuntimeRoot` 决定。
- 不改变 `state.json` 的现有字段和语义，不新增绝对路径字段。
- 不新建微服务，不为路径解析引入 HTTP。
- 第一阶段不新建 `MusicRecognition.Layout` 项目。
- 不改识谱、标注、导出业务逻辑。

## 3. 现状与问题

当前路径规则分散在：

- [RecognitionOptions.cs](../../MusicRecognition.Infrastructure/Configuration/RecognitionOptions.cs)：拼 `PdftoppmPath`、`AudiverisPath`、`AdapterClassesPath`、`JavaPath`、`AdapterClassPath`。
- [LocalHostOptions.cs](../../MusicRecognition.Infrastructure/Configuration/LocalHostOptions.cs)：拼 `RuntimeRoot` 和 `SetupScript`。
- [install-local.ps1](../../scripts/release/install-local.ps1)、[update-local.ps1](../../scripts/release/update-local.ps1)、[uninstall-local.ps1](../../scripts/release/uninstall-local.ps1)：各自解析默认安装根。
- [launcher.ps1](../../scripts/release/launcher.ps1)：解析 `InstallRoot`、`state.json`、`current`、`DataRoot`、`RuntimeRoot`。
- [start-local.bundle.ps1](../../scripts/release/start-local.bundle.ps1)：解析 bundle 根、data、runtime。开发版 start-local 已合并进 AppHost（见 `MusicRecognition.AppHost/AppHost.cs` 的 LocalRuntime 模式）。
- [AppHost.cs](../../MusicRecognition.AppHost/AppHost.cs)：计算仓库根并注入 `Recognition__RepositoryRoot`，LocalRuntime 模式还会读取 `runtime.json` 注入每用户工具路径。

问题不是“缺一个服务”，而是“缺一个共享解析器”：同一套路径规则在 C# 和 PowerShell 里各写一遍，容易漂移。

## 4. 目标结构

### C# 主体

```text
MusicRecognition.Infrastructure/
  Configuration/
    Layout/
      LayoutPaths.cs
      InstallationLayout.cs
      RepositoryLayout.cs
      RuntimeLayout.cs
      LayoutResolver.cs
```

命名空间：

```csharp
namespace MusicRecognition.Infrastructure.Configuration.Layout;
```

不新建项目：`Infrastructure` 已被 Api、Worker、Agent 引用，SDK 会自动包含 `**/*.cs`。

### PowerShell 共享库

```text
scripts/
  lib/
    layout.ps1
```

使用方：

- `scripts/local/start-local.ps1`
- `scripts/release/install-local.ps1`
- `scripts/release/update-local.ps1`
- `scripts/release/uninstall-local.ps1`
- `scripts/release/launcher.ps1`
- `scripts/release/start-local.bundle.ps1`

注意：`launcher.ps1` 在源码里位于 `scripts/release`，安装后位于 `bin`，需要兼容两种相对位置；`start-local.bundle.ps1` 安装后复制为 `scripts/local/start-local.ps1`，仍可用 `../lib/layout.ps1`。

### 测试

```text
tests/
  MusicRecognition.Infrastructure.Tests/
    Configuration/
      Layout/
        LayoutResolverTests.cs
        InstallationLayoutTests.cs
  layout/
    layout-cases.json
```

## 5. 设计规则

1. **纯核心 + IO 适配器**
   `LayoutResolver` 只做 `Path.GetFullPath`、`Path.Combine`、相对路径校验；不检查目录是否存在。目录存在性、可写性由启动校验负责。

2. **入口决定模式**
   - AppHost：`RepositoryLayout`
   - 开发版 `start-local.ps1`：仓库根 + LocalAppData data/runtime
   - 安装版 launcher：`InstallRoot` + version + `<InstallRoot>/local`
   - Agent：runtime 布局
   解析器不根据“文件存不存在”猜模式。

3. **优先级统一**
   ```text
   显式参数 / 环境变量
     > 状态文件（state.json / runtime.json）
     > 平台默认值（%LOCALAPPDATA%\MusicRecognition）
   ```

4. **状态文件以解析根为准**
   `state.json` 的现有字段（`schemaVersion`、`product`、`current`、`previous`、`installedAt`、`installRoot`、`signingStatus`）保留；`installRoot` 只作诊断，launcher 以 `-InstallRoot` 或解析出的根为准。不新增绝对路径字段；移动安装目录不在本阶段范围。

5. **每个事实一个写入者**
   - `state.json`：安装器 / 更新器写，launcher 读。
   - `runtime.json`：runtime bootstrap 写，API/Worker/Agent 读。
   - 仓库工具根：AppHost 决定，API/Worker 读。
   - 安装根：安装器决定，launcher 读。

6. **不做 `IPathService`**
   路径是值对象和纯函数，不需要 DI 服务包装；需要注入时注入解析结果 `InstallationLayout` / `RecognitionPaths`。

## 6. 基线矩阵

| 入口 | 模式 | 仓库/应用根 | DataRoot | RuntimeRoot |
| --- | --- | --- | --- | --- |
| AppHost | 开发 | 仓库根 | AppHost 注入 | 仓库 `.tools` 或 Recognition 配置 |
| `scripts/local/start-local.ps1` | 开发 | 仓库根 | `%LOCALAPPDATA%\MusicRecognition\local` | `%LOCALAPPDATA%\MusicRecognition\runtime` |
| `launcher.ps1` | 安装版 | `<InstallRoot>/app/<version>` | `<InstallRoot>/local` | `<InstallRoot>/runtime`（存在 runtime.json 时） |
| `start-local.bundle.ps1` 直接运行 | 安装包/构建输出 | bundle 根 | 默认 `%LOCALAPPDATA%\MusicRecognition\local` | 参数或默认 |

> 2026-12-21：开发版 `scripts/local/start-local.ps1` 已合并进 AppHost 的 LocalRuntime 模式；安装版 bundle 启动器不变，本表保留为迁移前基线。

安装版的 `Recognition__RepositoryRoot` 当前是版本根 `<InstallRoot>/app/<version>`（bundle 流程中为 `$bundleRoot`），不是安装根本身。

### 6.1 P0-1 基线记录（2026-12-08）

本记录是 P1–P7 的对照基线，采集自当前工作树（分支 `feat/local-audiveris-bootstrap`，HEAD `f591f6c`，含未提交改动）。以下均为默认值；未修改环境变量，也未依赖本机已有安装。

#### 开发版：AppHost

| 项 | 当前值 | 来源 |
| --- | --- | --- |
| 仓库/应用根 | `<repo>`，由 `AppHostDirectory/..` 取得 | `MusicRecognition.AppHost/AppHost.cs:40` |
| API/Worker `Recognition__RepositoryRoot` | `<repo>` | `AppHost.cs:102`、`:127` |
| API/Worker `Recognition__DataRoot` | `<repo>/output/backend` | `AppHost.cs:105`、`:129` |
| Python | `Recognition:Python` > `MUSICRECOGNITION_PYTHON` > `<repo>/.tools/poc-python/Scripts/python.exe` | `AppHost.cs:88-93` |
| Audiveris / Adapter / Poppler | 未注入；默认 `<repo>/.tools/audiveris/Audiveris`、`<repo>/.tools/poc-classes`、`<repo>/.tools/poppler/bin/pdftoppm.exe` | `RecognitionOptions.cs:16-32` |
| 字体 / 超时 / 并发 | `C:/Windows/Fonts/seguisym.ttf` / 300 秒 / 1 | `RecognitionOptions.cs:34-37` |
| 启动迁移 | API/Worker 均为 `false`，由 `api-migrations` 资源执行 | `AppHost.cs:108-117`、`:132` |

#### 开发版：`scripts/local/start-local.ps1`

| 项 | 当前值 | 来源 |
| --- | --- | --- |
| 仓库根 | `<repo>`，由脚本位置 `../..` 取得 | `start-local.ps1:34` |
| DataRoot | `%LOCALAPPDATA%\MusicRecognition\local` | `start-local.ps1:36` |
| RuntimeRoot | `%LOCALAPPDATA%\MusicRecognition\runtime` | `start-local.ps1:37` |
| 运行状态 / 日志 | `<DataRoot>/local-run.json`、`<DataRoot>/logs` | `start-local.ps1:40-41` |
| Recognition 环境 | `RepositoryRoot=<repo>`、`DataRoot`、runtime.json 的 Python/Poppler/Font/Audiveris/Adapter；Timeout 1800、WorkerCount 1、MinFree 128、ApplyMigrations true | `start-local.ps1:216-226` |
| LocalHost | `Enabled=true`、`RuntimeRoot`、`SetupScript=<repo>/scripts/setup/bootstrap-local-runtime.ps1` | `start-local.ps1:228-230` |
| 端口 | API 5080、Worker 5081、Web 3000、PostgreSQL 55432 | 脚本参数默认值 |

#### 安装版：`install-local.ps1` / `launcher.ps1`

| 项 | 当前值 | 来源 |
| --- | --- | --- |
| InstallRoot | `%LOCALAPPDATA%\MusicRecognition`；`-InstallRoot`、交互输入或 `-Browse` 可覆盖 | `install-local.ps1:54-67` |
| AppRoot / VersionRoot | `<InstallRoot>/app` / `<InstallRoot>/app/<version>` | `install-local.ps1:69`、`:94` |
| Current | `<InstallRoot>/app/current`，指向 VersionRoot 的 junction | `install-local.ps1:180`、`release-common.ps1:521-544` |
| State | `<InstallRoot>/app/state.json` | `release-common.ps1:499-514` |
| Bin | `<InstallRoot>/bin`，放 `launcher.ps1` 与 `uninstall-local.ps1` | `install-local.ps1:70`、`:140-153` |
| DataRoot | `<InstallRoot>/local` | `release-common.ps1:516-519`、`launcher.ps1:123` |
| RuntimeRoot | `<InstallRoot>/runtime`，仅当其中存在 `runtime.json`；否则 launcher 不传 `-RuntimeRoot`，start-local 回退 `%LOCALAPPDATA%\MusicRecognition\runtime` | `launcher.ps1:70-73` |
| 应用根语义 | `Recognition__RepositoryRoot=<InstallRoot>/app/<version>`，不是 InstallRoot | `start-local.ps1:34`、`:216`（bundle 流程为 `start-local.bundle.ps1:44`、`:296`） |

`launcher.ps1` 的默认安装根是脚本所在目录的父目录；安装器把 launcher 放在 `<InstallRoot>/bin`，所以默认解析为 `<InstallRoot>`（`launcher.ps1:24-30`）。

`start-local.bundle.ps1` 直接运行时以 bundle 根为应用根（`start-local.bundle.ps1:44`），DataRoot/RuntimeRoot 默认同为 `%LOCALAPPDATA%\MusicRecognition\{local,runtime}`（`:200-201`）；默认 runtime 缺少 `runtime.json` 且 bundle 内带 `runtime/runtime.json` 时，回退到 `<bundleRoot>/runtime`（`:207-214`）。

#### `state.json` 现有字段

`<InstallRoot>/app/state.json` 由安装器/更新器写，launcher 只读；当前字段如下（`install-local.ps1:170-178`）：

| 字段 | 值 |
| --- | --- |
| `schemaVersion` | `1` |
| `product` | `MusicRecognition` |
| `current` | 当前版本，`MAJOR.MINOR.PATCH` |
| `previous` | 上一个版本，或 `null` |
| `installedAt` | UTC ISO 8601（`o`） |
| `installRoot` | 安装根绝对路径；只作诊断，不作为解析依据 |
| `signingStatus` | 签名状态 |

#### Agent

| 项 | 当前值 | 来源 |
| --- | --- | --- |
| 仓库根 | `--repository-root` 或当前目录 | `MusicRecognition.Agent/AgentModels.cs:44` |
| State 目录 | `--state` 或 `%LOCALAPPDATA%\MusicRecognition\agent` | `AgentModels.cs:46` |
| Workspace | `--workspace` 或 `<State>/work` | `AgentModels.cs:47` |
| RuntimeRoot | `--runtime-root` 或 `%LOCALAPPDATA%\MusicRecognition\runtime` | `AgentModels.cs:48` |
| Agent state | `<State>/state.json`；字段 `ServerUrl`、`DeviceId`、`Token`、`Name`、`Owner` | `AgentModels.cs:96-110` |
| runtime.json | `<RuntimeRoot>/runtime.json`；读取 `engine.version/root`、`adapter.classes`、`python.executable`、`poppler.executable`、`font.path`，缺失或路径不存在即报错 | `AgentModels.cs:115-143` |
| RecognitionOptions | `RepositoryRoot=--repository-root`；`DataRoot=<Workspace>/jobs`；runtime 路径；`TimeoutSeconds=--timeout`（默认 1800）；`WorkerCount=1`；`MinimumFreeSpaceMiB=128`；`RequireOpenCv=true` | `AgentModels.cs:145-158` |

Agent 的 `--state`、`--workspace`、`--runtime-root` 相对路径都以仓库根为基准解析，不是当前工作目录（`AgentModels.cs:46-48`）。

#### 当前构建/发布验证

| 命令 | 结果 |
| --- | --- |
| `dotnet build MusicRecognition.slnx --artifacts-path output/validation/p0-baseline --nologo -v minimal` | 成功，0 警告 0 错误，12.82 秒（2026-12-08） |
| `pwsh -NoProfile -File scripts/release/verify-release-tools.ps1` | 15/15 通过，60 秒 |

发布自检使用合成的 0.1.0/0.2.0 bundle 与 `-SkipBuild`，覆盖清单/哈希校验、安装后 state/junction/快捷方式/HKCU、launcher 状态、幂等重装、未签名拒绝、篡改拒绝、镜像/离线更新、回滚、卸载保留数据与 runtime。它不发布当前 API/Worker/Web 二进制，也不等于真实安装验收。

未在本轮执行：`build-local-bundle.ps1` 的当前二进制打包、`dotnet test`（本机仍受 `Win32Exception(5)` 阻塞）、前端测试。P5 的 764 文件/55,869,601 B 等数字属于上一轮产物，不作为本轮基线。

#### 基线结论

当前有三套独立解析：AppHost 用仓库根和 `.tools`；`start-local.ps1` 用仓库根和 LocalAppData；安装版用 `<InstallRoot>/app/<version>` 和 `<InstallRoot>`。`Recognition__RepositoryRoot` 在开发版是仓库根，在安装版是版本根。P1–P3 的解析器必须保持这些默认输出不变，并让 `state.json` 字段与 `runtime.json` 结构保持兼容。

### 6.2 P1/P2 实现记录

- P0-2 范围已确认：只新增路径解析模块；`runtime.json` 结构、`Recognition__RepositoryRoot` 语义、`state.json` 字段均未改。
- P1：新增 `MusicRecognition.Infrastructure/Configuration/Layout/` 下 6 个纯函数类型；`LayoutPaths` 负责规范化、环境变量展开、相对/绝对路径、`EnsureUnderRoot` 与版本校验；`InstallationLayout`、`RepositoryLayout`、`RuntimeLayout` 为只读 record；`LayoutResolver` 不做 IO；`RecognitionPaths` 保留旧默认与相对路径语义。
- P2：`RecognitionOptions` 的 `PdftoppmPath`、`AudiverisPath`、`AdapterClassesPath`、`JavaPath`、`AdapterClassPath` 委托给 `RecognitionPaths`；`LocalHostOptions.ResolveRuntimeRoot()` 委托 `RuntimeLayout.ResolveRoot`，`ResolveSetupScript()` 委托 `RepositoryLayout.ResolveSetupScript`。公开属性名、默认值和相对路径基准不变。
- 测试：新增 3 个测试文件，覆盖默认根、自定义根、尾斜杠、相对路径、`..` 越界、非法版本、空 `RepositoryRoot` 兼容、`RuntimeRoot` 相对当前目录。
- 构建：`dotnet build MusicRecognition.slnx --artifacts-path output/validation/layout-p1p2 --nologo -v minimal` 成功，0 警告 0 错误，14.10 秒。
- 测试限制：本机 `dotnet test` 的 testhost 仍因打开父进程句柄报 `Win32Exception(5)` 中止。P1/P2 用同一测试程序集的临时反射 runner 执行 36 个布局/选项测试，36 passed / 0 failed；这不是 VSTest 全绿，也未覆盖其他测试。
- 未执行：P3 PowerShell 迁移、P4 跨语言 cases、P5 入口校验、P6 全量验证；`state.json`、`runtime.json` 和现有调用方均未改。

### 6.3 P3/P4/P5 实现记录

- P3：新增 `scripts/lib/layout.ps1`，提供默认安装根/数据根/runtime 根、安装/仓库/runtime 布局、路径规范化与越界校验、版本校验、data 可写检查和 runtime 清单检查。错误码为 `LAYOUT_STATE_MISSING`、`LAYOUT_STATE_INVALID`、`LAYOUT_STATE_SCHEMA_UNSUPPORTED`、`LAYOUT_VERSION_INVALID`、`LAYOUT_VERSION_MISMATCH`、`LAYOUT_VERSION_MISSING`、`LAYOUT_DATA_NOT_WRITABLE`、`LAYOUT_RUNTIME_MISSING`、`LAYOUT_RUNTIME_INVALID`、`LAYOUT_INSTALL_ROOT_INVALID`。
- P3 迁移：`release-common.ps1` 统一 dot-source 布局库并委托默认安装根；`install-local.ps1`、`update-local.ps1`、`uninstall-local.ps1` 改用布局；`launcher.ps1` 用布局校验 state/current/data/runtime，缺库时报 `LAYOUT_LIBRARY_MISSING`；两个启动脚本用布局默认 data/runtime；`build-local-bundle.ps1` 把 `scripts/lib/layout.ps1` 复制进发布包。
- P3 验证：10 个相关脚本 `Parser::ParseFile` 全部 `PARSE_OK`；`pwsh -NoProfile -File scripts/release/verify-release-tools.ps1` 15/15 通过，92 秒。
- P4：`tests/layout/layout-cases.json` 覆盖安装版 2 例、仓库 1 例、runtime 1 例、非法输入 5 例；C# `LayoutContractTests`（4 个 Fact）与 `tests/layout/verify-layout.ps1`（37 checks）读取同一份 cases，Windows 下大小写不敏感并统一分隔符。`InstallationLayout` 增加 `BinRoot`。
- P5：AppHost 用 `LayoutResolver.ResolveRepository` 得到仓库布局，`projectPython` 走 `ToolsRoot`；API/Worker 两处 `Recognition__RepositoryRoot` 仍注入 `repository.Root`，环境变量名和语义不变。`MusicRecognition.AppHost.csproj` 增加 Infrastructure 引用并设 `IsAspireProjectResource="false"`，避免 ASPIRE004/CS0246。
- P5 启动校验：`launcher.ps1` 删除重复的 state 存在性预检查，直接调用 `Assert-LayoutInstallation`；读取 `bundle-manifest.json` 后校验 version 非空，并与 state.current（含 `-Version` 覆盖）一致，不一致分别报 `LAYOUT_VERSION_INVALID` / `LAYOUT_VERSION_MISMATCH`。`state.json` 字段未改，`installRoot` 只用于诊断。
- P5 验证：`tests/layout/verify-launcher-errors.ps1` 12 项全过，覆盖缺 state、schemaVersion=2、current=1.0、缺版本目录、期望版本不匹配、data 不可写、runtime.json 缺失/非法、manifest 版本不一致，以及 `state.installRoot=C:\stale\MusicRecognition` 时仍按实际安装根启动。
- 最终构建：`dotnet build MusicRecognition.slnx --artifacts-path output/validation/layout-p5 --nologo -v minimal` 成功，0 警告 0 错误，31.38 秒。
- 测试（P5 时点）：`verify-layout.ps1` 37 checks、`verify-launcher-errors.ps1` 12 checks 全过；布局/选项测试用同一测试程序集的临时反射 runner 执行，40 passed / 0 failed。当时隔离 `--artifacts-path` 的 testhost 报 `Win32Exception(5)`；P6 复测见 6.4。
- AppHost 开发启动：`aspire start` 后 api、worker、web、recognition-postgres/recognitiondb 均 Healthy，web-installer exit code 0；开发版路径行为未变。验证后已 `aspire stop`，17006/3005/5432/62115/62116/62113/62114 无监听。
- 环境说明：完整构建曾因本机 NuGet 全局缓存中 10 个包目录缺 nuspec 而报 `NU5037`（其中 Aspire 包被其他项目的 MSBuild 锁定）。清理损坏目录、重新解压 `aspire.hosting.apphost/13.6.5`、执行 `dotnet build-server shutdown` 后，`dotnet restore MusicRecognition.slnx --no-cache --force` 成功。该修复属于本机缓存状态，不是仓库改动。
- P5 时点未执行：`tests/run.ps1` 全量、前端测试、用当前二进制重新打包的真实安装包验收；P6 文档/清理/全量验证已在 6.4 收口。

### 6.4 P6 收口记录（2026-12-08）

- P6-1：`docs/local/local-distribution.md` 增加共享布局文件、bundle/已安装布局和 `state.json` 字段说明；`scripts/README.md` 修正遥测说明并补充布局来源/契约/验证；`docs/local/local-audiveris-bootstrap.md` 补充 runtime 默认根、安装版 `<InstallRoot>/runtime` 和 `-RuntimeRoot`。
- P6-2：`stop-local.ps1`、`bootstrap-local-runtime.ps1`、`build-local-bundle.ps1` 的重复 `%LOCALAPPDATA%` 默认根改为 `Get-LayoutDefaultDataRoot` / `Get-LayoutDefaultRuntimeRoot`；`release-common.ps1` 保留无布局库时的兼容回退。`bootstrap-audiveris.ps1`、`resolve-engine-manifest.ps1` 的 LocalAppData 属于引擎/缓存路径，不在 RuntimeLayout 范围，未改。
- P6 发现并修复：`launcher.ps1` 在 P5 删除 state 预检查后漏设 `$statePath`，自动回滚切到 0.1.0 后报 `LAUNCHER_ERROR`（变量未设置）。现改为 `$statePath = $validated.Layout.StatePath`；`verify-release-tools.ps1` 第 7c 项恢复通过。
- P6-3 构建：`dotnet build MusicRecognition.slnx --artifacts-path output/validation/layout --nologo -v minimal` 成功，0 警告 0 错误，5.49 秒。
- P6-3 测试：普通输出路径的布局过滤 `dotnet test` 40 passed / 0 failed；`tests/run.ps1` 全过：125 Python、37 Domain、66 Infrastructure、19 前端单元，契约/API 快照/SDK 可复现/typecheck/lint 通过。隔离 `--artifacts-path` 的 testhost 仍复现 `Win32Exception(5)`；同一程序集的反射 runner 40/40，不能据此把隔离路径说成 VSTest 全绿。
- P6-3 布局与发布脚本：`verify-layout.ps1` 37 checks、`verify-launcher-errors.ps1` 12 checks、`verify-release-tools.ps1` 15/15（191 秒，合成 bundle，覆盖安装/幂等/签名拒绝/篡改拒绝/镜像更新/回滚/离线更新/自动回滚/卸载保留与清理）；`git diff --check` 通过。
- P6-4 未覆盖：真实当前二进制重新打包并安装、完整 GB 级 runtime、代码签名、Docker/真实识谱任务；`verify-release-tools.ps1` 使用 `-SkipBuild` 合成 staging。风险与回滚见第 11 节；本轮只改布局/脚本/文档，可逐文件回滚，`state.json`/`runtime.json` 未迁移。

## 7. 实施清单

### P0 基线与边界

- [x] **P0-1** 记录当前布局基线：开发版、安装版、Agent 各自的路径来源；`state.json` 现有字段；当前构建/发布验证结果。记录见 6.1 节。
- [x] **P0-2** 确认范围：只做路径解析模块；不改 `runtime.json` 结构；不改变 `Recognition__RepositoryRoot` 的对外语义。已确认：范围限定为纯路径解析，`state.json` / `runtime.json` 结构不变。

**完成标准**：基线可复现，后续每一步都能对照“行为未变”。

### P1 纯 C# 布局核心

- [x] **P1-1** `LayoutPaths`：规范化、环境变量展开、尾斜杠处理、相对路径拒绝、`EnsureUnderRoot` 越界校验。
- [x] **P1-2** `InstallationLayout`：`InstallRoot / AppRoot / VersionRoot / CurrentPointer / StatePath / DataRoot / LauncherPath`；P4 增加 `BinRoot`。
- [x] **P1-3** `RepositoryLayout`：`Root / ScriptsRoot / RuntimeScriptsRoot / ToolsRoot`。
- [x] **P1-4** `RuntimeLayout`：`RuntimeRoot / ManifestPath / EngineRoot / AdapterClasses / Python / Pdftoppm / Font`。
- [x] **P1-5** `LayoutResolver`：`ResolveInstallation`、`ResolveRepository`、`ResolveRuntime`，全部纯函数，不做 IO。
- [x] **P1-6** 单元测试：默认根、自定义根、尾斜杠、相对路径、`..` 越界、非法版本。P1 测试通过；P1/P2 合计 36 项，见 6.2。
- [x] **P1-7** 构建并确认没有调用方改动、没有行为变化。P1 阶段仅新增文件；P2 随后委托现有配置。

**完成标准**：`dotnet build` 0 警告 0 错误；布局测试全过；P1 阶段现有代码一行未改（P2 再委托现有配置）。

### P2 改造现有 C# 配置

- [x] **P2-1** 新增 `RecognitionPaths`，把 `PdftoppmPath`、`AudiverisPath`、`AdapterClassesPath`、`JavaPath`、`AdapterClassPath` 收进去。
- [x] **P2-2** `RecognitionOptions` 的计算属性改为委托给 `RecognitionPaths`，现有公开属性名和默认值保持不变。
- [x] **P2-3** `LocalHostOptions.ResolveRuntimeRoot()` 委托给 `RuntimeLayout`；`ResolveSetupScript()` 委托给 `RepositoryLayout`。
- [x] **P2-4** 添加 `RecognitionOptions` / `LocalHostOptions` 回归测试：默认值、自定义根、相对路径。已实现并通过。

**完成标准**：现有调用方不需要改；默认输入下输出路径与 P0 基线完全一致。

### P3 PowerShell 共享布局

- [x] **P3-1** 新建 `scripts/lib/layout.ps1`：默认安装根、安装布局、仓库布局、runtime 布局。
- [x] **P3-2** 迁移 `install-local.ps1`、`update-local.ps1`、`uninstall-local.ps1` 的默认根和路径拼接。
- [x] **P3-3** 迁移 `launcher.ps1` 的 `InstallRoot / state / current / data / runtime` 解析。
- [x] **P3-4** 迁移 `start-local.bundle.ps1` 和 `scripts/local/start-local.ps1` 的 bundle/data/runtime 解析。
- [x] **P3-5** 更新 `build-local-bundle.ps1`，把 `scripts/lib/layout.ps1` 复制进发布包。

**完成标准**：

- 源码目录和安装包两种相对位置都能 dot-source；
- 4 个脚本 `Parser::ParseFile` 全部 `PARSE_OK`；
- 默认安装、自定义 `-InstallRoot`、更新、卸载、`launcher -Status` 冒烟通过。

### P4 跨语言契约

- [x] **P4-1** 添加 `tests/layout/layout-cases.json`，覆盖安装版和开发版的关键输入输出。
- [x] **P4-2** C# 测试和 PowerShell 测试读同一份 cases，路径逐项比较；Windows 下大小写不敏感、分隔符统一。

**完成标准**：任何一边改错规则，两边测试都会失败；不存在“C# 对、PowerShell 不对”的静默漂移。

### P5 入口接入与校验

- [x] **P5-1** AppHost 使用 `RepositoryLayout`，仍然把 `Recognition__RepositoryRoot` 注入 API/Worker，环境变量契约不变。
- [x] **P5-2** 启动校验与错误码：安装根、版本格式、`state.json` 的 `schemaVersion/current`、数据目录可写、`runtime.json` 清单；`installRoot` 只作诊断。

**完成标准**：

- AppHost 开发启动行为不变；
- 安装版缺 state、版本不匹配、data 不可写时，启动即失败并给出明确错误码，而不是运行到一半才报错。

### P6 文档、清理与全量验证

- [x] **P6-1** 更新 `docs/local/local-distribution.md`、`scripts/README.md`、`docs/local/local-audiveris-bootstrap.md`。
- [x] **P6-2** 删除重复的默认根/路径拼接逻辑，保留必要的兼容包装。
- [x] **P6-3** 全量验证：
  - `dotnet build MusicRecognition.slnx --artifacts-path output/validation/layout`
  - 布局相关 `dotnet test`
  - `pwsh -File tests/run.ps1`
  - 安装/更新/卸载/launcher 冒烟
  - `git diff --check`
- [x] **P6-4** 记录风险、回滚方式和未覆盖项。

**完成标准**：

- 默认路径和自定义路径都与基线一致；
- `state.json` 字段未变；`installRoot` 保留兼容且不作为解析依据；不新增绝对路径字段；
- 不新增进程、端口、服务；
- 构建 0 警告 0 错误；
- 测试结果如实记录。本机历史上 `dotnet test` 有 `Win32Exception(5)`，若复现，用构建 + 可运行测试/隔离进程验证，并在报告中标注，不能声称全绿。

### P7 可选：抽独立项目

- [ ] **P7-1** 只有在出现第二个宿主、独立安装器 CLI，或需要脱离 Infrastructure 复用时，才把 `Layout/` 抽成 `MusicRecognition.Layout` 项目。

**触发条件**：现在不抽。先保持 `Infrastructure/Configuration/Layout/`，避免多一个项目和引用边。

## 8. 文件清单

### 新增

```text
MusicRecognition.Infrastructure/Configuration/Layout/LayoutPaths.cs
MusicRecognition.Infrastructure/Configuration/Layout/InstallationLayout.cs
MusicRecognition.Infrastructure/Configuration/Layout/RepositoryLayout.cs
MusicRecognition.Infrastructure/Configuration/Layout/RuntimeLayout.cs
MusicRecognition.Infrastructure/Configuration/Layout/LayoutResolver.cs
MusicRecognition.Infrastructure/Configuration/Layout/RecognitionPaths.cs
scripts/lib/layout.ps1
tests/MusicRecognition.Infrastructure.Tests/Configuration/Layout/LayoutResolverTests.cs
tests/MusicRecognition.Infrastructure.Tests/Configuration/Layout/InstallationLayoutTests.cs
tests/MusicRecognition.Infrastructure.Tests/Configuration/Layout/OptionsLayoutTests.cs
tests/MusicRecognition.Infrastructure.Tests/Configuration/Layout/LayoutContractTests.cs
tests/layout/layout-cases.json
tests/layout/verify-layout.ps1
tests/layout/verify-launcher-errors.ps1
```

### 修改

```text
MusicRecognition.Infrastructure/Configuration/RecognitionOptions.cs
MusicRecognition.Infrastructure/Configuration/LocalHostOptions.cs
MusicRecognition.AppHost/AppHost.cs
MusicRecognition.AppHost/MusicRecognition.AppHost.csproj
scripts/release/lib/release-common.ps1
scripts/release/install-local.ps1
scripts/release/update-local.ps1
scripts/release/uninstall-local.ps1
scripts/release/launcher.ps1
scripts/release/start-local.bundle.ps1
scripts/local/start-local.ps1
scripts/release/build-local-bundle.ps1
docs/local/local-distribution.md
docs/local/local-audiveris-bootstrap.md
scripts/README.md
```

### 不修改

```text
state.json 的现有字段（含 installRoot）
runtime.json 的现有结构
Recognition__RepositoryRoot 的环境变量名和语义
识谱、标注、导出业务代码
```

## 9. 验证命令

```powershell
# 构建
dotnet build MusicRecognition.slnx --artifacts-path output/validation/layout

# 布局单元测试（先跑目标测试）
dotnet test tests/MusicRecognition.Infrastructure.Tests/MusicRecognition.Infrastructure.Tests.csproj --filter FullyQualifiedName~Layout

# 完整测试
pwsh -File tests/run.ps1

# 空白检查
git diff --check
```

2026-12-08 P6 复测：普通输出路径的 `dotnet test` 已通过（Domain 37、Infrastructure 66；布局过滤 40），`tests/run.ps1` 全量通过。隔离 `--artifacts-path` 的 testhost 仍报 `Win32Exception(5)`；此时用同一程序集的反射 runner 40/40 作为补充证据，不能声称该隔离路径 VSTest 全绿。另跑 `pwsh -File tests/layout/verify-layout.ps1`（37 checks）和 `pwsh -File tests/layout/verify-launcher-errors.ps1`（12 checks）。

PowerShell 脚本额外检查：

```powershell
$files = @(
  'scripts/lib/layout.ps1',
  'scripts/release/install-local.ps1',
  'scripts/release/update-local.ps1',
  'scripts/release/uninstall-local.ps1',
  'scripts/release/launcher.ps1',
  'scripts/release/start-local.bundle.ps1',
  'scripts/local/start-local.ps1'
)
foreach ($file in $files) {
  $tokens = $null
  $errors = $null
  [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $file), [ref]$tokens, [ref]$errors) | Out-Null
  if ($errors.Count) { throw "$file: $($errors[0].Message)" }
  Write-Host "PARSE_OK $file"
}
```

发布冒烟建议：

1. 用现有本地 bundle 安装到 `output/validation/layout-install`。
2. 执行 `launcher.ps1 -InstallRoot ... -Status`。
3. 更新到另一个版本，确认 `current` 切换和回滚状态。
4. 卸载，确认 app/current/state、快捷方式、HKCU 项被清理。
5. 删除 `output/validation/layout-install`。

## 10. 提交节奏

| 提交 | 内容 | 风险 |
| --- | --- | --- |
| 第 1 个 | P1：纯类型 + 测试，不接调用方 | 最低 |
| 第 2 个 | P2：`RecognitionOptions` / `LocalHostOptions` 委托 | 低 |
| 第 3 个 | P3 + P4：PowerShell 迁移 + 契约测试 | 中 |
| 第 4 个 | P5 + P6：入口校验、文档、全量验证 | 中 |

每个阶段单独提交，出问题可以逐段回滚。

## 11. 风险与回滚

| 风险 | 处理 |
| --- | --- |
| C# / PowerShell 规则漂移 | `layout-cases.json` 双方共用；任何一边不一致就失败 |
| launcher 源码/安装包相对路径不同 | P3-3 同时验证 `scripts/release` 和 `bin` 两种位置 |
| 改变默认路径导致用户数据找不到 | P0 基线 + P2/P3 回归测试；默认值不变 |
| `state.json` 的 `installRoot` 与移动后的目录不一致 | launcher 以解析根为准，`installRoot` 只作诊断；本阶段不支持移动安装目录 |
| 本机 `dotnet test` 被 `Win32Exception(5)` 阻塞 | 用构建 + 目标测试/隔离进程验证，并在报告标注限制 |
| 过度设计 | 第一阶段不抽项目、不建服务；只有出现第二宿主才做 P7 |

回滚方式：每个阶段独立提交；P2/P3 保留旧 helper 作为兼容包装，确认新路径稳定后再删除。

## 12. 完成定义（DoD）

- [x] 默认安装根、自定义 `-InstallRoot`、开发版路径与 P0 基线一致。
- [x] C# 与 PowerShell 对 `layout-cases.json` 的所有用例输出一致。
- [x] `RecognitionOptions` / `LocalHostOptions` 现有公开 API 不变。
- [x] `state.json` 字段未变；`installRoot` 保留兼容且不作为解析依据；不新增绝对路径字段。
- [x] 安装、更新、卸载、`launcher -Status` 冒烟通过。
- [x] `dotnet build` 0 警告 0 错误；测试结果如实记录。
- [x] 文档更新，重复默认根逻辑删除。
- [x] 没有新增服务、端口、进程或数据库表。

## 13. 待确认

1. `RuntimeLayout` 是否现在就把 `LogsRoot` / `CacheRoot` 纳入？建议先不加，等清理/日志功能真正需要时再加。
2. `scripts/lib/layout.ps1` 是否允许 dev `start-local.ps1` 依赖？建议允许；它只包含纯路径函数，不依赖 release 安装逻辑。
3. 是否在后续版本移除 `state.json` 的 `installRoot`？本阶段保留以避免迁移；若移除，需要单独的兼容计划。
