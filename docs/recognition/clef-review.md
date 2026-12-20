# 谱号抽查与漏认补检

识别阶段会产生三类谱号证据：引擎谱号、独立字体检测候选和模板补检候选；统一写入每谱表的 `ClefTimeline`，再由 `clef_gate` 决定接受、待确认或阻断。达到接受线（模板分数 ≥ 0.70 或模型明确确认）的候选成为生效事件并参与 `PitchResolver` 重算；证据不足、冲突、缺失行首或不支持的谱号进入 NeedsReview，受影响音符跳过标注。工作台可以按谱号事件确认或修改并保存为新修订。可选的视觉模型抽查只补充警告/确认证据，不直接修改音高。

## 开关与参数

默认关闭。推荐在网页右上角的齿轮按钮里填写；也可以在启动 AppHost 前用环境变量配置。两种方式二选一：设置文件存在时以文件为准，环境变量只作为旧部署方式的兜底。

设置保存在 `<DataRoot>/settings/recognition.json`，API 和 Worker 共用。网页里的开关只允许本机回环地址修改，读取接口只返回「有没有密钥」，不回显密钥明文；留空保存会保留旧密钥，勾选「清除」才会删除。

环境变量如下，缺任一项就静默跳过：

| 变量 | 说明 |
| --- | --- |
| `MUSICRECOGNITION_CLEF_REVIEW` | 设为 `1`（或 `true` / `on`）才启用 |
| `MUSICRECOGNITION_CLEF_REVIEW_BASE_URL` | OpenAI 兼容接口根地址，例如 `https://opencode.ai/inference/go/v1` |
| `MUSICRECOGNITION_CLEF_REVIEW_API_KEY` | 接口密钥，只放在本机环境变量里，不要提交 |
| `MUSICRECOGNITION_CLEF_REVIEW_MODEL` | 模型名，默认 `deepseek-v4.1-flash` |
| `MUSICRECOGNITION_CLEF_REVIEW_SESSION` | 可选；网关要求稳定会话头时填写，不填则每次识别随机生成 |

启用后，每页最多抽 6 个谱号，每次请求超时 20 秒；官方 `openai` SDK 最多重试 2 次，整页抽查预算 60 秒。网络失败只记一行日志，识别继续。`openai` 已固定在 `scripts/setup/requirements.txt`；未安装时该功能跳过，不影响识别。

网页设置的接口是 `GET /api/settings/recognition` 和 `PUT /api/settings/recognition`。它们没有 `X-Score-Token`，改用本机回环地址限制；非本机请求返回 403。

## 判定规则

- 候选：引擎把握度低于 0.6 的谱号，或横向位置超过页面宽度 18% 的谱号（行中换谱号）。
- 从识别图按当前行距裁出谱号周围的小图（水平 ±5 行距，垂直 ±6 行距），问模型「有没有谱号、是哪一种」。
- 模型说「没有谱号」且把握 ≥ 0.75，或说的种类与引擎不同且把握 ≥ 0.75，才写一条警告。
- 警告格式为 `clef-review:measure=...;staff=...;engine=...;verdict=...;grade=...;confidence=...`，前端在「校对摘要」里翻成可读文字，并提供「选中这段」。
- 上低音谱号（BARITONE）不报「种类不同」，避免模型把 F 谱号统一说成低音谱号。

## 怎么试

在启动 AppHost 的同一个终端里设置变量，再启动：

```powershell
$env:MUSICRECOGNITION_CLEF_REVIEW = '1'
$env:MUSICRECOGNITION_CLEF_REVIEW_BASE_URL = 'https://opencode.ai/inference/go/v1'
$env:MUSICRECOGNITION_CLEF_REVIEW_API_KEY = '<key>'
$env:MUSICRECOGNITION_CLEF_REVIEW_MODEL = 'deepseek-v4.1-flash'
aspire start --apphost MusicRecognition.AppHost/MusicRecognition.AppHost.csproj --non-interactive
```

也可以直接跑单页流水线验证（需要项目 Python 和 Poppler）：

```powershell
$env:MUSICRECOGNITION_PDFTOPPM = (Resolve-Path .tools/poppler/bin/pdftoppm.exe).Path
python -u scripts/runtime/pipeline.py recognize --root . --job <任务目录> --extension .pdf --engine audiveris
```

成功时日志里会出现 `CLEF_REVIEW calls=... warnings=...`。改过 `scripts/runtime/recognition/ExportNotes.java` 后先跑 `pwsh -File scripts/setup/prepare.ps1` 重新编译适配器。

人工谱号重算（只读 canonical raw，不修改原始识别产物）：

```powershell
python -u scripts/runtime/pipeline.py recompute --root . --job <任务目录> --extension .pdf --version <修订号> --timeline <timeline.json> --output <notes.json>
```

## 自动补检漏认谱号

Audiveris 还有一个更难发现的毛病：行中间的小号换谱号整个没被识别，MusicXML 里没有 clef 变更，后续音高就全按旧谱号算。识别阶段现在会先做一次视觉补检：

- 依赖 OpenCV；用 `scripts/setup/setup.ps1 -WithOpenCV` 准备环境。没装 OpenCV 时补检跳过，按原识别结果继续。
- 用本页把握度 ≥ 0.65 的高音/低音谱号做模板，在每条谱表带里做多尺度模板匹配；同种、同尺寸的谱号只保留最高分模板，尺度包含原尺寸 1.0，避免重复匹配和重采样损失。同种谱号若已有把握度高出 0.05 以上的模板，低分模板不再参与匹配：行中换谱号的低分模板在原生尺度容易把连续符头误匹配成谱号。置信度更低的谱号本身可能被遮挡或框错，不能拿来当模板，否则密集符杠会被误匹配成谱号。行尾的 courtesy clef 不参与，因为它不影响本行音高。
- 候选与引擎已识别的谱号对账：同位置已有谱号就交给上面的抽查；同位置没有谱号，才记为漏认。候选与同谱表符头按实际包围盒重叠判断：完整几何信息下，只有覆盖符头至少四分之一才按密集符杠/符头误报丢弃；高谱号只是轻微擦过符头边缘时不丢，换谱号前一个音在横向上贴近但纵向不重叠也不会被误杀。缺少候选或符头包围盒信息时才退回中心距离判断。候选高度按行距在 2.2–7.5 倍范围内接受（原生高音谱号约 7 倍行距）；候选中心还必须落在所属谱表垂直中心 ±0.6 个行距内；模板自带五条谱线，垂直平移一个行距后会重新对齐相邻谱线，装饰线/符杠会产生误匹配。
- 扫描器支持可选 `diagnostics` 列表，记录每个模板/尺度峰值的坐标、尺寸、分数和接受或拒绝原因；pipeline 在没有任何候选时输出一条最高分诊断日志，便于区分“没有疑似谱号”和“候选被过滤”。
- 模板分数 ≥ 0.70（或模型明确确认）时，候选由 `clef_gate` 标记为生效事件并写入统一时间轴；`pitch_resolver` 对整页音符按新时间轴重新计算音高。`ExportNotes` 不再接收谱号覆盖表，换谱号不是对已有音高做 ±12 移调。
- 分数不够且模型没有确认时，不拦整页：保留候选和 `clefReview`，给候选之后、到下一个已知谱号之前的音符打 `skipLabel`，C# 不把它们放进校对快照，简谱也不会标注这些音；其余音符照常生成，并写一条带 `skipped=N` 的 `clef-missing` 警告。
- 成功时写一条 `clef-corrected:measure=...;staff=...;kind=...;score=...;confirmed=...` 警告，前端在校对摘要里列出；工作台同时展示 `clefReview` 的原因与待确认候选，并可点击「选中这段」或直接选中谱号事件核对。
- 自动补检仍然只是图像证据：谱号被遮挡、字体异常或模板匹配偏位时可能误判；警告不是「已确认正确」，仍需对照原谱。

## 边界

- 这是抽查，不是全量校验；模型复核只覆盖引擎把握低或行中的谱号，漏认补检覆盖高音/低音模板和独立字体检测候选。
- 模型可能看错；提示措辞是「请核对」，不能把提示当成自动改音高的依据。模型确认的候选仍由门禁统一写入时间轴。
- 裁剪图会发送到配置的第三方接口；密钥和原谱按项目现有要求留在本地。
- 当前人工编辑支持 treble/bass/alto/tenor 和 normal/small；baritone、八度谱号变体或未知种类必须修改或删除后才能保存，不会静默降级。旧修订缺少 `clefTimeline` 时保持只读，旧 raw 需要重新识别生成时间轴。

## 2026-12-16 C1 修复验收

- 修复候选过滤：存在完整候选与符头包围盒时只按重叠面积拒绝；缺少几何信息才退回中心距离。候选高度上限从 6.5 倍行距放宽到 7.5 倍，新增拒绝原因诊断。
- 真实任务 `3267a905a63c4771aefcee0403251e60` 只读复跑（读取 raw 任务数据并调用当前扫描器，未改动任务目录）：
  - `staff=8`、system 4 的候选恢复：measure=8、kind=treble、score=0.694、scale=0.75、x=1690.0、y=2627.0、36×94。
  - 同页还恢复了 measure=3、staff=4、x=603.0、score=0.663 的 treble 候选；说明该页原本至少有两处行中高音谱号被漏掉。
  - 两个候选都低于 `AUTO_FIX_SCORE=0.70` 且未配置模型确认，因此走现有 `skipLabel` 路径：measure 8 跳过 12 个音，measure 3 跳过 6 个音，共 18 个音；写出两条带 `skipped=` 的 `clef-missing` 警告，不把这 18 个音生成简谱。
- 完整流水线复跑：在 `tmp/` 下的新任务目录复制同一 `source.pdf`（SHA-256 `28729a6f...`），执行 `python -u scripts/runtime/pipeline.py recognize --root . --job <临时目录> --extension .pdf --engine audiveris`，退出码 0（约 29.5 秒）；日志为 `clef uncertain notes skipped: 18`，`raw/notes-1.json` 中两条 `clef-missing` 的 `skipped` 分别为 6 和 12，staff 8 的目标 12 个音全部 `skipLabel`、`clefOverride=0`，日志中没有 `clef override`。
- 测试：`python -m pytest tests/python/test_clef_scan.py -q` 为 42 passed；`python -m pytest tests/python -q` 为 156 passed、13 subtests passed。完整 `pwsh -File tests/run.ps1` 通过：Python 157 passed；.NET Domain 37、Infrastructure 68；前端 `test:contract`、`test:unit`、`api:check`、`typecheck`、`lint` 全部通过，退出码 0。

## 2026-12-16 C3/C4 实现与验收

- 新增 `scripts/runtime/clef/timeline.py`、`clef/pitch_resolver.py`、`clef/gate.py`：统一谱号事件时间轴、按达标谱号重算音高、Pass/NeedsReview/Blocked 门禁；`notes-1.json` 增加 `clefTimeline` 和 `clefReview`，另写 `clef-diagnostics.json`。
- 独立字体检测器：新增 `scripts/runtime/clef/font_detector.py`，从 Audiveris 自带 Bravura/Leland/Primus 字体渲染 treble/bass 字形，去谱线后多尺度匹配（0.65–1.10 共 8 档，阈值 0.60），覆盖无音符谱表并输出 courtesy 过滤；3 个真实任务上检出全部 38 个参考谱号，另发现 9 个经放大核对的真实漏认谱号，阈值 0.60 下无假阳性；pipeline 将字体候选与 clef_scan 合并，并把冲突写入门禁。实现验证：3267a9、5737968、93a56e98 分别有 14/22/11 个字体检测，对账后 2/6/1 个漏认候选、0 个冲突；3267a9 pipeline 的 `fontDetections=14`、`fontConflicts=0`。
- pipeline 不再向 `ExportNotes` 传 `clefOverrides` 覆盖表；音高改由 Python `PitchResolver` 基于引擎写出的音高、引擎谱号时间轴和权威时间轴重算，`manifest.json` 增加 `clefTimelineVersion`、`pitchRuleVersion`、`clefScanVersion`、`fontDetectorVersion` 并阻止旧缓存复用。
- 真实任务 `3267a905a63c4771aefcee0403251e60` 的临时任务流水线复跑退出码 0：`clefReview.status=needs_review`，两条 `uncertain_clef_candidate`（measure 3 / staff 4 与 measure 8 / staff 8），共 18 个 `skipLabel`，`clefOverride=1` 为 0，`resolution` 为 300 resolved / 0 changed / 0 unresolved；`warnings` 中两条 `clef-*`。
- MusicXML 预览统一（C3.5）：新增 `scripts/runtime/render/musicxml_timeline.py`，重写 clefOverride 音符的 `<pitch>` 并在受影响音符前插入带正确 `number` 的 `<clef>`；真实任务 3267a9 用 confirmed active 候选复测，changedPitches=9、insertedClefs=1、目标为 `clef number=2`，`validate_pitches` 通过；`recognition/pitch_validation.py` 按 `musicxmlTimelineVersion` 标记使用最终音高对账。
- 测试：`test_musicxml_timeline.py`、`test_clef_annotate.py`、`test_clef_adapters.py` 共 13 passed；全量 `python -m pytest tests/python -q` 为 198 passed、13 subtests passed。
- 当时尚未完成：人工真值与完整引擎/模型对比（C2.1/C2.4）；人工按谱号校对界面已在 2026-12-19 的 C5 实现与验收中补齐（见下）。C2.1 的预填/复核工具和 C2.4 的适配器/对比入口已落地，仍需人工复核与外部候选模型。

## 2026-12-19 C5/C6 实现与验收

- C5 校对工作台：`ScoreSnapshot` 增加 `clefTimeline`、`clefReview`、`clefChange`；`RevisionRequest` 支持 `clefTimeline` 与 `operator`。工作台在原谱上叠加自动/待确认/低置信/courtesy/人工谱号事件的谱号框；框内文字和状态标注默认关闭，由底部“谱号标注”开关控制显示，谱号框和点选始终保留；检查器可确认、修改种类/大小/courtesy/x、按画布位置新增、删除并校验同谱表事件关系；保存时由服务端 `pipeline.py recompute` 通过统一 `PitchResolver` 重算全部音符，写回新修订并刷新简谱、警告和预览。
- 修订与历史：人工谱号修改写入新的不可变 `ScoreRevision`，快照中保留修改前后时间轴、`operator` 和 UTC 时间；旧修订仍只读。工作台按 `InterId` 继承旧音符 Id、位置、样式和人工/区域标记；`skipLabel` 音符在确认谱号后返回快照。
- C6 清理：`clef/scan.py` 只负责模板扫描/候选和可选模型确认证据；`clef/review.py` 只负责已识别谱号的模型复核提示；接受线、待确认、受影响音符跳过和警告集中到 `clef/gate.py`（`AUTO_ACCEPT_SCORE=0.70` 或 `confirmed`）；`clef/timeline.py` 只读取候选显式 `active`，不再自行决定接受。
- raw 与 MusicXML：识别时在套用时间轴前保存 `raw/timeline-base-score.mxl`；重算只读 canonical raw，不写回 raw；旧任务缺少该基线时用 `raw/export-work.omr` 在临时目录重建兼容性修复后的引擎 MusicXML，再生成 `score-{version}.mxl`；`/api/scores/{id}/musicxml` 返回最近一份生成的谱号重算 MusicXML。
- 真实样本验收（Audiveris 5.11.0；clefTimelineVersion=1、pitchRuleVersion=1、clefScanVersion=2、fontDetectorVersion=1、musicxmlTimelineVersion=1）：
  - 任务 `3267a905…` 的 C4 raw 副本（`tmp/clef-verify-3267a9-pipeline-20261217071057`）只读重算：确认 staff 4 x=602 与 staff 8 x=1690 两个候选，`pipeline.py recompute` 退出码 0，`clefReview=pass`、pending=0；staff 8 在 x≥1690 的 12 个音符从全部 `skipLabel` 恢复，x=1722/1758/1795 分别为 E4/G4/A4；`changedPitches=15`、`insertedClefs=2`，raw 的 notes/score SHA-256 未变。原任务 `output/backend/3267…` 是 C4 前旧 raw，未改写；其旧 raw 无 `clefTimeline`，需重新识别。
  - 界面端到端：用同一 `source.pdf`（SHA-256 `28729a6f…`）重新识别得到任务 `e9857136-7680-4194-bb50-92bf77d9aaf3`；识别结果为 294 个音符、staff 4 x=602 待确认、staff 8 x=1690 已由模型确认（`confirmed=1`）。在浏览器工作台点击该待确认事件并“确认此谱号”，保存并重算后 300 个音符、`clefReview=pass`、无谱号警告、`clefChange.operator=web-workbench`；刷新页面后仍为 300 个音符且修订状态 Ready；`annotated-pdf` 与 `musicxml` 均返回 200。另一次 API 验收（任务 `4588bfc7…`）确认同一事件后旧修订哈希不变、受影响谱表的标注恢复、刷新后持久化。
- 测试：Python `pytest tests/python -q` = 231 passed, 13 subtests passed；`dotnet build MusicRecognition.slnx` 0 warnings, 0 errors；Domain 43 passed；Infrastructure（`Category!=Integration`）77 passed；前端 `test:unit` 25 passed、`test:contract`、`api:check`、`typecheck`、`lint` 全部通过。本机未安装 PowerShell 7，`tests/run.ps1` 未直接执行；上述检查按其顺序分别运行。未运行需要外部环境变量的基础设施集成测试和 C2.1/C2.4 人工基准。
