# 文档导航

本目录是项目文档的唯一入口。根 [README](../README.md) 保留产品概览和常用入口；设计、验证记录和操作说明在这里按主题归档。

> 最后整理：2026-12-16。docs 根目录只保留本索引和 6 个分类目录；开发用测试谱已移至 [samples/scores](../samples/scores/README.md)。

## 阅读顺序

1. 先看 [设计方案](architecture/design.md) 和 [分阶段实施](architecture/implementation-plan.md)，确认产品边界和阶段目标。
2. 做后端或工作台：读 [P1 后端](reports/p1-backend.md)、[P2 工作台](reports/p2-workbench.md)、[P3 多页](reports/p3-multipage.md) 和 [API/Query](reports/p3-api-query.md)。
3. 做本机安装或发布：读 [本地 Audiveris](local/local-audiveris-bootstrap.md)、[安装与更新](local/local-distribution.md) 和 [路径布局](architecture/layout-modularization.md)。
4. 做部署或运维：读 [P5 运维](operations/p5-operations.md)、[隐私](operations/privacy.md) 和 [代码签名](operations/release-signing.md)。
5. 查历史问题：从对应的修复记录或阶段报告进入，不要把历史结论当作当前实现状态。

## 状态说明

- **当前**：操作、规则或结论与当前代码一致，可作为入口文档。
- **设计/计划**：描述目标与边界，不直接代表实现状态。
- **阶段记录/修复记录**：当时样本与证据的记录；后续实现可能已变化，引用前先核对代码。
- **待执行/实验**：尚未完成真实验收，或只完成受控实验。

## 目录结构

| 目录 | 范围 |
| --- | --- |
| architecture/ | 产品设计、阶段计划、仓库与路径布局 |
| annotation/ | 五线谱标注规则、字号、颜色和工作台交互 |
| recognition/ | 识谱、导出、工具链和失败诊断 |
| local/ | 本机引擎、安装、更新、回滚和卸载 |
| operations/ | 部署、运维、安全、依赖和 CI |
| reports/ | 阶段报告、验收记录和修复证据 |

## 架构与设计

| 文档 | 内容 | 状态 |
| --- | --- | --- |
| [设计方案](architecture/design.md) | 产品目标、分层、音高与坐标规则、证据分级 | 设计基线，2026-10-21 |
| [分阶段实施](architecture/implementation-plan.md) | P0–P5 的目标、验收与阶段状态 | 计划，状态以阶段报告为准 |
| [脚本与测试目录](architecture/repository-layout.md) | scripts/、tests/ 的迁移关系与执行入口 | 当前，2026-10-23 |
| [路径布局模块化](architecture/layout-modularization.md) | C#/PowerShell 共享布局、P0–P6 实施记录 | P0–P6 已完成；P7 可选 |

## 标注与工作台

| 文档 | 内容 | 状态 |
| --- | --- | --- |
| [标注字号与颜色](annotation/annotation-style.md) | 字号、颜色、选区作用范围 | 当前，2026-10-24 |
| [自适应字号](annotation/adaptive-font-sizing.md) | adaptive-readability-v3、密集和弦和多轮真实样本 | 当前，2026-11-20/23 |
| [下方优先标注](annotation/below-first-layout.md) | below-first-v1 布局规则与真实谱验证 | 当前，2026-11-21 |
| [工作台快捷键](annotation/keyboard-shortcuts.md) | 键盘操作、边界和浏览器验证 | 当前，2026-10-24 |
| [MusicXML 预览](annotation/musicxml-preview.md) | opensheetmusicdisplay 的页面内预览 | 实验功能，2026-10-23 |

## 识别、质量与诊断

| 文档 | 内容 | 状态 |
| --- | --- | --- |
| [后端中文日志](recognition/backend-diagnostics.md) | 任务消息、结构化属性和进度日志 | 当前，2026-10-23 |
| [谱号补检](recognition/clef-review.md) | 模板/字体候选、可选模型复核、谱号门禁、工作台校对与验收记录 | 当前，C5/C6 已实现 |
| [辅助漏音扫描](recognition/auxiliary-note-scan.md) | Copisteria 漏音对账、高置信自动补录排版、低置信人工确认、缓存指纹与真实验收 | 已实现，2026-12-25（2026-12-26 自动补录） |
| [谱号识别新架构](recognition/clef-architecture.md) | 独立谱号时间轴、统一音高计算、fail-closed 与按谱号校对 | 已实现（C2 基准待补），2026-12-19 |
| [谱号识别架构待办](recognition/clef-architecture-todolist.md) | 止血、基准、时间轴、门禁、校对和验收清单 | C1/C3–C6 完成，C2 部分完成，2026-12-19 |
| [谱号识别基准与选型](recognition/clef-benchmark.md) | 注解格式、22 页初版样本池、评估脚本和当前选型 | 框架，标注待补，2026-12-16 |
| [谱面字体选择](recognition/music-font.md) | Bravura/Leland/Primus 自动判断、手动指定与全音符漏认修复 | 当前，2026-12-15 |
| [CliWrap 验证](recognition/cliwrap-validation.md) | 工具进程、超时、取消和 Windows 进程树 | 接入记录，2026-10-25 |
| [失败诊断](recognition/failure-diagnostics.md) | 上传/识谱失败的任务目录、日志和定位顺序 | 当前指南，2026-10-22/23 |
| [页眉八度修复](recognition/octave-header-fix.md) | Ninelie 页眉八度误识别与真实任务验证 | 修复记录，2026-10-23 |
| [OpenCV A/B 验证](recognition/opencv-validation.md) | Python 环境修复、可选光照预处理和对照结果 | 实验记录，未证明精度提升 |
| [PDF 输入校验](recognition/pdf-input-validation.md) | 六页 PDF 被单页管线拒绝的原因与提示修复 | 修复记录，2026-10-22 |
| [音高一致性修复](recognition/pitch-consistency-fix.md) | 渐强符号和调号导致的漏导出修复 | 修复记录，2026-10-22 |
| [Poppler 运行验证](recognition/poppler-runtime-validation.md) | pdftoppm 路径、启动依赖和两页样本 | 验证记录，2026-10-22/25 |

## 本地运行与分发

| 文档 | 内容 | 状态 |
| --- | --- | --- |
| [本地 Audiveris 方案](local/local-audiveris-bootstrap.md) | 本机引擎、Runner、安装分发的总方案和记录 | 进行中，阶段记录见文内 |
| [安装、更新与卸载](local/local-distribution.md) | 每用户安装、bundle、更新、回滚、卸载和安全边界 | 当前预览版，unsigned |

## 部署、安全与依赖

| 文档 | 内容 | 状态 |
| --- | --- | --- |
| [Aspire 代理支持](operations/aspire-agent-support.md) | Aspire 运行、日志、套接字和代理排障 | 当前，2026-11-18 |
| [GitHub Actions CI](operations/ci.md) | 触发条件、检查项、依赖和权限 | 当前，2026-10-25 |
| [依赖版本管理](operations/dependency-management.md) | NuGet、前端工具、SDK 和测试依赖的集中管理 | 当前，2026-10-22 |
| [P5 Docker Compose 运维](operations/p5-operations.md) | 部署、持久卷、备份还原、限流和可观测性 | 部分验收，2026-10-24 |
| [隐私说明](operations/privacy.md) | 本机/自托管的数据处理、令牌、日志和保留 | 当前，2026-12-06 |
| [代码签名评估](operations/release-signing.md) | Authenticode、SmartScreen、杀毒软件和发布门槛 | 评估完成，当前未签名 |
| [TickerQ / Hangfire 评估](operations/scheduler-evaluation.md) | 调度器对比与保留 Hangfire 的结论 | 评估记录，2026-10-22 |

## 阶段报告与验收

| 文档 | 内容 | 状态 |
| --- | --- | --- |
| [P0 可行性报告](reports/poc-report.md) | 一页真实钢琴谱的定位、加注和导出证据 | 历史 P0 记录，2026-10-21 |
| [P1 后端设计与复跑](reports/p1-backend.md) | 分层、音高/修订/HTTP 契约、本地复跑 | 阶段记录，2026-10-22 |
| [P1 验证报告](reports/p1-report.md) | 后端闭环、真实 PDF、持久化、导出和负例 | 历史 P1 记录，2026-10-22 |
| [P2 工作台](reports/p2-workbench.md) | 一页工作台的视觉、交互和本地验收 | 阶段记录，2026-10-22 |
| [P3 多页与导出](reports/p3-multipage.md) | 多页任务、整份合并、六页真实样本 | 阶段记录，含后续修复 |
| [P3 OpenAPI 与 Query](reports/p3-api-query.md) | API 契约、hey-api SDK、Zod、TanStack Query | 阶段记录，2026-10-22 |
| [P5 使用验收](reports/p5-user-acceptance.md) | 初学者与教师的真实使用记录模板 | 待执行，尚无真实参与者结果 |

## 目录外入口

- [样谱出处与许可](../samples/README.md)
- [开发用测试谱](../samples/scores/README.md)
- [环境准备与运行工具](../scripts/README.md)
- [测试与验收入口](../tests/README.md)
- [一键复跑说明](../tests/acceptance/README.md)
- [识谱质量评估](../tools/evaluation/README.md)
- [Docker Compose 部署](../deploy/README.md)
- [部署 CI/CD](../deploy/ci-cd.md)
- [备份、恢复与清理](../scripts/ops/README.md)

## 维护约定

- docs 根目录只保留本索引；正文按 architecture/、annotation/、recognition/、local/、operations/、reports/ 六类归档。
- 新文档用 主题.md；阶段报告用 reports/pN-主题.md，避免同一主题出现多个入口。
- 文档顶部写日期和状态；历史记录只追加新结论，不改写当时的证据。
- 新增或移动文档后，同步更新本索引、根 README 和脚本中的引用。
- 历史报告中的 `output/...` 链接指向本机验证产物；`output/` 不随仓库提交，链接可能不存在，结论以正文记录为准。
- 安装包内 docs 仍保持平铺；构建脚本从新分类目录取源文件，不要按安装包路径改源路径。