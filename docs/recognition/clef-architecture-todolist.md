# 谱号识别新架构实施待办

日期：2026-12-16
状态（2026-12-19）：C1、C3、C4、C5、C6 已完成；C2 部分完成（C2.1 待人工标注；C2.4 固定使用现有 Audiveris 5.11.0，已有 3 页 reviewed 冒烟，仍待 20–30 页正式人工真值及 `notes` 音高真值）。C5/C6 的自动化检查、真实样本重算和浏览器工作台验收记录见 [谱号补检](clef-review.md)。与 [谱号识别新架构](clef-architecture.md) 配套。
说明：本清单只覆盖谱号识别新架构的落地，不替换或重复根目录 `todolist.md` 中的其他阶段待办。每项完成后再勾选。

## 已完成

- [x] C0.1 复现并定位任务 `3267a905a63c4771aefcee0403251e60`：Audiveris 漏认 system 4 / staff 8 的行中高音谱号，后续音高沿用低音谱号；补检候选 x≈1690、0.75 尺度、分数 0.694，被 `_near_notehead` 以前音 D4（chordX=1675）距离 15.0≤16.2 丢弃。
- [x] C0.2 形成目标架构文档 [谱号识别新架构](clef-architecture.md)。
- [x] C0.3 接入文档索引和根 README 的设计入口。

## 约束

- 保持现有分层：音高与编号规则由领域层持有；Python/Java 工具只产证据和坐标，不成为第二个事实源。
- 默认离线运行；可选模型复核不能成为安全网或唯一判定。
- 任何不能可靠确定的谱号都不得静默按旧谱号画简谱。
- 先做止血和基准，再决定训练专用检测器还是替换/升级引擎。

## C1 止血与回归（优先做）

- [x] **C1.1 建立本任务回归**：在 `tests/python/test_clef_scan.py` 增加任务 `3267a905a63c4771aefcee0403251e60` 的真实几何回归（staff 8 / system 4，候选 x=1690.0、y=2627.0、36×94、score=0.694），断言候选被保留并写入 accepted 诊断；真实只读复跑确认 0.75 尺度候选已恢复。
- [x] **C1.2 修正 `_near_notehead` 误杀**：完整候选与符头包围盒同时存在时改按实际重叠面积判断，覆盖符头至少 25% 才拒绝；缺少几何信息时才退回中心距离。补充了“前一个高音 D4 与谱号纵向不重叠不误杀”的正样本和“候选压在符头上仍拒绝”的负样本。
- [x] **C1.3 调整候选尺寸上限**：候选高度范围改为 2.2–7.5×interline（原生高音谱号约 7×行距），补充全尺寸保留和超大候选拒绝测试。
- [x] **C1.4 记录候选拒绝原因**：`_append_candidate` / `_match` / `scan_file` 增加可选 `diagnostics`，记录模板、尺度、分数、坐标、尺寸和接受/拒绝原因；pipeline 在无候选时打印最高分诊断。新增拒绝原因测试。
- [x] **C1.5 低置信候选门禁**：沿用现有 `skipLabel` 路径：被扫描到但无法自动确认的候选，其影响区段不生成简谱并写 `clef-missing` 警告；真实任务中 measure 8 的 12 个受影响音符已全部 skipLabel。
- [x] **C1.5b 无候选判断**：独立字体检测器已接入；引擎缺失或冲突的字体谱号证据会转为候选或 NeedsReview，不再只依赖旧模板的空结果；无任何证据时正常页不拦，阈值以下仍有理论漏检。
- [x] **C1.6 真实任务验收**：真实 raw 任务复跑中，目标候选已恢复并按 0.694<0.70 进入现有待确认路径：x=1722..2175 共 12 个音全部 skipLabel 且不生成简谱；同页 measure 3 还恢复一个 0.663 候选、跳过 6 个音，需要人工或模型确认。未配置模型时不会自动改音高，因此本次验收覆盖“未自动修正”分支。
- [x] **C1.7 回归与记录**：已运行 `python -m pytest tests/python/test_clef_scan.py -q`（42 passed）和 `python -m pytest tests/python -q`（156 passed、13 subtests passed），真实任务与完整流水线重跑结果写入 [谱号补检验收记录](clef-review.md#2026-12-16-c1-修复验收)；`pwsh -File tests/run.ps1` 已通过（Python 157 passed；.NET Domain 37、Infrastructure 68；前端契约、单元、api:check、typecheck、lint 全部通过，退出码 0）。

## C2 基准与选型

- [ ] **C2.1 确定基准样本**：22 页候选池已写入 `docs/recognition/clef-benchmark.md`（Bravura 10 页、Leland 12 页），并新增 `tools/evaluation/clef_render/annotate.py` 生成带裁剪图的预填草稿和可编辑 JSON 复核页；真实人工复核、Primus 真实页和 Opus 逐页覆盖仍缺，保留未完成。
- [x] **C2.2 定义标注格式**：在 `docs/recognition/clef-benchmark.md` 定义注解 schema、事件字段、生效区间和人工修改规则；可选 `notes` 真值按 `interId` 核对。
- [x] **C2.3 建立评估脚本**：新增 `tools/evaluation/clef_benchmark.py` 和单测，支持 engine/product 对比，计算召回、精确、种类、音高、NeedsReview、静默错误、单页平均耗时并按形态分组；注解级入口 `evaluate_annotation` / `compare_pages` 强制要求 `reviewed=true`，底层 `evaluate_page` 保留给单测。
- [ ] **C2.4 引擎/模型对比**：本项范围固定为现有 Audiveris 5.11.0 与 `font-detector`、`product` 的对照，不等待升级版 Audiveris、其他 OMR 引擎或训练模型；这些外部候选只作为后续可选扩展。已新增 `clef_adapters.py` / `clef_compare.py` 统一对比入口，并完成 Audiveris 5.11.0 与自研字体检测器、product 的 3 页对比；2026-12-18 使用 `output/c24-smoke/merged-annotations-reviewed.json`（3 页、44 个谱号、`reviewed=true`、`notes` 全空）完成 reviewed 冒烟：audiveris recall 0.8182 / silentErrorRate 0.6667，font-detector recall 1 / precision 0.9362，product recall 1 / precision 1 / needsReviewRate 0.6667，pitchAccuracy 均 null。人工复核只确认预填谱号、未增删改，product 100% 不是独立纠错证据；这只是 3 页 smoke，不是 C2.4 验收。保留未勾选，因为正式 20–30 页人工真值（尤其 `notes` 音高真值）尚未完成。
- [x] **C2.5 形成选型结论**：当前选择 Audiveris + 独立视觉补检 + ClefTimeline + 唯一 PitchResolver + NeedsReview 门禁；暂不引入新引擎或训练正式模型，选型依据和缺口写入 `clef-benchmark.md`。
- [x] **C2.6 数据计划**：在 `clef-benchmark.md` 记录真实页标注、字体合成样本、按作品/页面隔离划分、隐私和许可证约束。

## C3 谱号时间轴与统一音高

- [x] **C3.1 定义 `ClefTimeline` / `ClefEvent` 契约**：新增 `scripts/runtime/clef/timeline.py`，事件包含 schema 版本、system、staff、staffInPart、x、kind、size、courtesy、active、source、confidence、bbox；非 courtesy 活动事件从自身 x 生效到下一个事件前。
- [x] **C3.2 决定落盘位置与兼容策略**：写入 `raw/notes-1.json` 的 `clefTimeline`，同时保留引擎原始 `clefs` 证据；`manifest.json` 增加 `clefTimelineVersion`、`pitchRuleVersion`、`clefScanVersion`，旧缓存缺字段时不被复用。
- [x] **C3.3 增加专用谱号识别适配器**：新增 clef/font_detector.py，三字体渲染 treble/bass 字形、多尺度扫描、包含无音符谱表、courtesy 过滤，并与引擎证据对账（缺失候选、冲突/强制复核候选）；clef_scan 保留为补充证据。
- [x] **C3.4 泛化谱号种类**：`clef/pitch_resolver.py` 支持 treble/bass/alto/tenor 的谱表相对位置重算；baritone、未知和八度谱号变体显式进入 NeedsReview 并跳过音高；当前视觉候选仍只产生 treble/bass。
- [x] **C3.5 统一 `PitchResolver`**：`raw/notes-1.json` 和简谱标注已统一由 `clef/pitch_resolver.py` 重算；新增 `render/musicxml_timeline.py`，重写 clefOverride 音符的 `<pitch>` 并在受影响音符前插入带正确 staff number 的 `<clef>`，校验按 patched MusicXML 对账；真实任务强制 active 候选复测通过（changedPitches=9、insertedClefs=1、clef number=2、validate_pitches 通过）。
- [x] **C3.6 收敛旧实现**：pipeline 不再向 `ExportNotes` 传 `clefOverrides` 覆盖表，改由 Python `PitchResolver` 统一重算 notes；`ExportNotes` 旧覆盖代码保留待 C6 清理，MusicXML 差异边界记录在 C3.5。
- [x] **C3.7 版本与缓存**：`clefScanVersion=2`、`clefTimelineVersion=1`、`pitchRuleVersion=1`、`fontDetectorVersion=1`、`musicxmlTimelineVersion=1` 写入 manifest 并参与 `raw` 复用检查；当前尚无外部模型哈希。

## C4 证据融合与门禁

- [x] **C4.1 定义三态结果**：新增 `scripts/runtime/clef/gate.py`，状态为 `pass`、`needs_review`、`blocked`；NeedsReview 的原因写入 `clefReview.reasons`，受影响音符 `skipLabel`，Blocked 保留给执行期硬失败。
- [x] **C4.2 实现双证据与冲突规则**：时间轴合并引擎与视觉补检证据；`validate_timeline` 检查行首缺失、不支持的谱号和同位置冲突，低置信候选与冲突进入 NeedsReview；独立检测器缺口见 C3.3。
- [x] **C4.3 高召回候选扫描**：独立字体检测器使用阈值 0.60（3 页验证：38/38 参考谱号，另有 9 个经放大核对为真实谱号的额外候选；0.50 出现非谱号误报），缺失/冲突都与引擎对账；仍不保证低于阈值的所有漏报。
- [x] **C4.4 结构化诊断与 API 契约**：`notes-1.json` 写入 `clefTimeline`、`clefReview`（状态、原因、pendingCandidates、resolution），并另存 `clef-diagnostics.json`；当时现有 warning 契约未变；人工修改接口与 OpenAPI/SDK 已在 C5 补齐。
- [x] **C4.5 门禁测试**：新增 `tests/python/test_clef_timeline.py`、`test_clef_font_detector.py`，覆盖缺失音高跳过、低置信候选、冲突、不支持谱号、行首缺谱号、字体候选对账、merge 和 forced review；`python -m pytest tests/python -q` 为 198 passed、13 subtests passed。

## C5 校对工作台

- [x] **C5.1 谱号事件可视化**：在原谱上显示自动识别、待确认和 courtesy 谱号位置；低置信位置默认突出显示。
- [x] **C5.2 按谱号编辑**：支持选择位置、修改种类/大小/courtesy、新增或删除事件，并校验相邻事件的区间关系。
- [x] **C5.3 即时重算**：修改谱号事件后，立即重算该事件到下一个生效事件之间的全部音符，并刷新简谱、警告和预览。
- [x] **C5.4 修订持久化**：把人工谱号修改写入不可变修订，保留修改前后的事件和操作者；旧修订保持只读。
- [x] **C5.5 端到端验收**：用任务 `3267a905…` 的 C4 raw 副本验证统一重算恢复 staff 8 的 12 个音；同源重新识别任务 `e9857136…` 在浏览器工作台确认 staff 4 待确认谱号并保存重算后，音符 294→300、刷新和 PDF/MusicXML 导出仍保持。详见 [谱号补检](clef-review.md#2026-12-19-c5c6-实现与验收)。

## C6 清理旧逻辑与文档

- [x] **C6.1 调整 `clef/scan.py`、`clef/review.py` 职责**：保留候选/复核证据；接受、待确认、受影响音符跳过和警告策略集中到 `clef/gate.py`，`clef/timeline.py` 只读取显式 `active`，不再由扫描/抽查直接决定音高或放行。
- [x] **C6.2 文档更新**：已更新 [谱号补检](clef-review.md)、[谱面字体选择](music-font.md)、[谱号识别新架构](clef-architecture.md)、[文档索引](../README.md) 和根 README；记录当前实现、限制及与目标架构的差异。
- [x] **C6.3 验收记录**：2026-12-19 在 [谱号补检](clef-review.md#2026-12-19-c5c6-实现与验收) 记录真实样本、规则版本、测试结果、浏览器验收和已知边界；C2.1/C2.4 的人工基准仍未完成。

## 需要先决定的问题

- [ ] **D1 谱号范围**：首版是否只做钢琴常用的高音/低音，还是同时支持 C 谱号和八度谱号？不支持的种类如何提示？
- [ ] **D2 主识别路线**：升级/替换 OMR 引擎，还是训练专用本地检测器？模型推理运行时的体积、CPU 耗时和许可证上限是什么？
- [ ] **D3 时间轴契约**：独立文件还是扩展现有 `notes-1.json`？schema 版本、缓存失效和旧任务兼容如何处理？
- [ ] **D4 人机边界**：NeedsReview 是禁止整页导出，还是允许导出但显著标记？人工确认后的重算由服务端还是本地完成？
- [ ] **D5 验收线**：行中/小号谱号召回率、种类准确率、音高正确率和 NeedsReview 比例的目标值；谁提供第一版人工真值？
- [ ] **D6 数据与隐私**：真实页能否用于训练？合成字体样本和外部模型/数据集的许可证如何记录？

## 验收标准

- 真实回归集中不存在“谱号漏认或认错但页面仍自动输出音高”的静默错误；目标静默错误率为 0。
- 每个生效谱号都有自动证据或人工确认；缺少行首谱号、冲突和未知谱号不会继承旧谱号继续。
- 同一个谱号时间轴驱动简谱、MusicXML 和一致性校验；不存在两套互相竞争的权威音高计算。
- 用户能按谱号事件修改，修改后受影响区段重算正确，并保存为可复现修订。
- 任务 `3267a905a63c4771aefcee0403251e60` 的回归通过；相关测试、构建和真实样本验收有实际结果记录。
- 旧路径、兼容缓存和文档已标清状态，不把设计文档或旧实现描述成已经完成的新能力。

## 建议顺序

1. 先做 C1.1–C1.4、C1.6：修掉本次误杀并建立回归，避免下一次真实页再静默错音。
2. 并行做 C2.1–C2.3：先有真实基准，再决定 C2.4/C2.5 的选型。
3. 选型确定后做 C3 的时间轴、识别适配器和统一音高计算；用影子对照控制切换风险。
4. 再接 C4 门禁和 C5 工作台；最后做 C6 清理与文档收口。
