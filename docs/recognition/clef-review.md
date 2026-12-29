# 谱号抽查与漏认补检

识别阶段会产生四类谱号证据：引擎谱号、独立字体检测候选、模板补检候选，以及默认关闭的大模型漏认扫描候选；统一写入每谱表的 `ClefTimeline`，再由 `clef_gate` 决定接受、待确认或阻断。达到接受线（模板分数 ≥ 0.70 或模型明确确认）的候选成为生效事件并参与 `PitchResolver` 重算；证据不足、冲突、缺失行首或不支持的谱号进入 NeedsReview，受影响音符跳过标注。工作台可以按谱号事件确认或修改并保存为新修订。可选的视觉模型抽查只补充警告/确认证据；大模型漏认扫描负责找引擎完全漏掉的谱号，单独发现默认只进入待确认，不直接修改音高。

## 开关与参数

默认关闭。推荐在网页右上角的齿轮按钮里填写；也可以在启动 AppHost 前用环境变量配置。两种方式二选一：设置文件存在时以文件为准，环境变量只作为旧部署方式的兜底。

设置保存在 `<DataRoot>/settings/recognition.json`，API 和 Worker 共用。网页里的开关只允许本机回环地址修改，读取接口只返回「有没有密钥」，不回显密钥明文；留空保存会保留旧密钥，勾选「清除」才会删除。

网页「识别与谱号复核」里有「启用模型复核」和子开关「同时扫描漏认谱号」：只有模型复核开启、接口配置完整且子开关打开时，Worker 才在识别时传入 `MUSICRECOGNITION_CLEF_VLM_SCAN=1`；保存设置后下一次识别立即生效，不需要重启 Worker。子开关在复核关闭时呈禁用状态；设置文件中对应字段是 `scanMissedClefs`，旧版本保存的文件缺少该字段时按关闭处理。

环境变量如下，缺任一项就静默跳过：

| 变量 | 说明 |
| --- | --- |
| `MUSICRECOGNITION_CLEF_REVIEW` | 设为 `1`（或 `true` / `on`）才启用 |
| `MUSICRECOGNITION_CLEF_REVIEW_BASE_URL` | OpenAI 兼容接口根地址，例如 `https://opencode.ai/inference/go/v1` |
| `MUSICRECOGNITION_CLEF_REVIEW_API_KEY` | 接口密钥，只放在本机环境变量里，不要提交 |
| `MUSICRECOGNITION_CLEF_REVIEW_MODEL` | 模型名，默认 `deepseek-v4.1-flash` |
| `MUSICRECOGNITION_CLEF_REVIEW_SESSION` | 可选；网关要求稳定会话头时填写，不填则每次识别随机生成 |
| `MUSICRECOGNITION_CLEF_VLM_SCAN` | 旧部署方式（没有设置文件）下的漏认扫描子开关，设为 `1` 才启用；复用上面的接口地址、密钥、模型和会话，且仍要求 `MUSICRECOGNITION_CLEF_REVIEW=1`。设置文件存在时以网页设置里的「同时扫描漏认谱号」/`scanMissedClefs` 为准，环境变量不覆盖 |

启用后，原抽查每页最多抽 6 个谱号，每次请求超时 20 秒；官方 `openai` SDK 最多重试 2 次，整页抽查预算 60 秒。为支持推理模型（`deepseek-v4.1-flash` 会先把 token 用在 `reasoning_content` 上），请求输出预算为 4096 token；若输出预算太小会被长度截断、`content` 为空而静默不产出警告。网络失败只记一行日志，识别继续。`openai` 已固定在 `scripts/setup/requirements.txt`；未安装时该功能跳过，不影响识别。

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
# 仅旧部署（没有 settings/recognition.json）需要：同时让大模型扫描漏认谱号（默认关闭）
# 已有设置文件时请在网页设置「识别与谱号复核」里打开「同时扫描漏认谱号」
$env:MUSICRECOGNITION_CLEF_VLM_SCAN = '1'
aspire start --apphost MusicRecognition.AppHost/MusicRecognition.AppHost.csproj --non-interactive
```

也可以直接跑单页流水线验证（需要项目 Python 和 Poppler）：

```powershell
$env:MUSICRECOGNITION_PDFTOPPM = (Resolve-Path .tools/poppler/bin/pdftoppm.exe).Path
python -u scripts/runtime/pipeline.py recognize --root . --job <任务目录> --extension .pdf --engine audiveris
```

成功时日志里会出现 `CLEF_REVIEW calls=... warnings=...`；开启漏认扫描后还会出现 `CLEF_MODEL_SCAN model=... calls=... confirmCalls=... candidates=...`。注意模型扫描会比较慢：railgun 单页实测新增约 60–110 秒（取决于模型推理耗时），默认关闭。改过 `scripts/runtime/recognition/ExportNotes.java` 后先跑 `pwsh -File scripts/setup/prepare.ps1` 重新编译适配器。

人工谱号重算（只读 canonical raw，不修改原始识别产物）：

```powershell
python -u scripts/runtime/pipeline.py recompute --root . --job <任务目录> --extension .pdf --version <修订号> --timeline <timeline.json> --output <notes.json>
```

## 自动补检漏认谱号

Audiveris 还有一个更难发现的毛病：行中间的小号换谱号整个没被识别，MusicXML 里没有 clef 变更，后续音高就全按旧谱号算。识别阶段现在会先做一次视觉补检：

- 依赖 OpenCV；用 `scripts/setup/setup.ps1 -WithOpenCV` 准备环境。没装 OpenCV 时补检跳过，按原识别结果继续。
- 优先用本页把握度 ≥ 0.65 的高音/低音谱号做模板，在每条谱表带里做多尺度模板匹配；同种、同尺寸的谱号只保留最高分模板，尺度包含原尺寸 1.0，避免重复匹配和重采样损失。同种谱号若已有把握度高出 0.05 以上的模板，低分模板不再参与匹配：行中换谱号的低分模板在原生尺度容易把连续符头误匹配成谱号。若整页一个 ≥0.65 的谱号都没有（某些字体页的引擎谱号 grade 整体偏低，如任务 7d9708 整页最高仅 0.623），回退到把握度 ≥0.50 的引擎谱号做模板；只要存在任意高把握模板就不回退，保持原有的保守行为。行尾的 courtesy clef 不参与，因为它不影响本行音高。
- 候选与引擎已识别的谱号对账：同位置已有谱号就交给上面的抽查；同位置没有谱号，才记为漏认。候选与同谱表符头按实际包围盒重叠判断：完整几何信息下，只有覆盖符头至少四分之一才按密集符杠/符头误报丢弃；高谱号只是轻微擦过符头边缘时不丢，换谱号前一个音在横向上贴近但纵向不重叠也不会被误杀。缺少候选或符头包围盒信息时才退回中心距离判断。候选高度按行距在 2.2–7.5 倍范围内接受（原生高音谱号约 7 倍行距），候选宽高比按 0.25–1.2 倍高度接受：窄体高音谱号模板（例如 45×135 的原生谱号缩到 34×101，宽高比 0.337）低于旧的 0.35 下限会被整类误杀，0.25 仍能挡住符干、小节线一类的细长误匹配；候选中心还必须落在所属谱表垂直中心 ±0.6 个行距内；模板自带五条谱线，垂直平移一个行距后会重新对齐相邻谱线，装饰线/符杠会产生误匹配。
- 扫描器支持可选 `diagnostics` 列表，记录每个模板/尺度峰值的坐标、尺寸、分数和接受或拒绝原因；pipeline 在没有任何候选时输出一条最高分诊断日志，便于区分“没有疑似谱号”和“候选被过滤”。
- 模板分数 ≥ 0.70（或模型明确确认）时，候选由 `clef_gate` 标记为生效事件并写入统一时间轴；`pitch_resolver` 对整页音符按新时间轴重新计算音高。`ExportNotes` 不再接收谱号覆盖表，换谱号不是对已有音高做 ±12 移调。
- 分数不够且模型没有确认时，不拦整页：保留候选和 `clefReview`，给候选之后、到下一个已知谱号之前的音符打 `skipLabel`，C# 不把它们放进校对快照，简谱也不会标注这些音；其余音符照常生成，并写一条带 `skipped=N` 的 `clef-missing` 警告。
- 成功时写一条 `clef-corrected:measure=...;staff=...;kind=...;score=...;confirmed=...` 警告，前端在校对摘要里列出；工作台同时展示 `clefReview` 的原因与待确认候选，并可点击「选中这段」或直接选中谱号事件核对。
- 自动补检仍然只是图像证据：谱号被遮挡、字体异常或模板匹配偏位时可能误判；警告不是「已确认正确」，仍需对照原谱。
- 换谱号时，谱面上的临时/小节升降号按绝对变化值保留（Audiveris `getAlteration` 的语义：双升 F 的 alter 恒为 2，不是调号升 F 再叠 2）；还原号为 0，只有没有临时升降号时才套用目标音名的调号。`ExportNotes` 在 `notes-1.json` 增加 `engineAccidental` 导出该值，`pitchRuleVersion` 升到 2，旧 raw 会在重试时刷新重识别。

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

## 2026-12-25 大模型漏认扫描（可选）与 railgun 验收

现有 `clef/review.py` 只抽查引擎已识别谱号；模板/字体补检遇到字形被拆成低分符头、或模板分数低于阈值时会完全找不到候选。新增 `clef/model_scan.py` 作为独立的模型候选源，默认关闭；现在可在网页设置「启用模型复核」下打开子开关「同时扫描漏认谱号」（保存为 `scanMissedClefs`），也可在旧部署环境变量模式设置 `MUSICRECOGNITION_CLEF_VLM_SCAN=1`，两者都要求现有复核开关和 base URL/key/model 完整。复用抽查的接口、密钥、模型和会话；`ToolEngine` 在设置文件存在时以文件为准，只有复核启用、配置完整且 `scanMissedClefs=true` 时才向 Python 传 `MUSICRECOGNITION_CLEF_VLM_SCAN=1`，设置文件不存在时才回退到 Worker 环境变量。

流程与门禁：
- 每个系统裁一条横向条带（常规页面一条系统一张瓦片，宽页横向重叠切分；最多 12 张），用独立提示词让模型列出所有印刷谱号、归一化 bbox 和模型自报置信度；模型自报置信度不写入 `score`。
- 模板补检诊断中分数 ≥0.50、且被拒（`accepted`、`near_known_clef`、`right_edge_or_courtesy` 之外）的强峰（例如被 `near_notehead` 拒绝的 x≈1884 小号高音谱号）会作为局部疑点排在全行提案前，先做紧图确认；已达自动接受线的模板候选不再重复送确认，局部峰与全行检测在同一位置去重，避免同一谱号重复确认。紧图确认返回紧包围框；只有确认种类一致、confidence ≥0.85 且通过几何/已知谱号/符头重叠检查的提案才进入候选。
- 紧图确认的回映坐标会再次和 `existing` 对账：瓦片初检位置有偏差、但紧图落回已有模板/字体候选时，只补充 `confirmed/confidence`，不再追加一条 VLM 候选；否则 `merge_candidates` 会把 `force_review` 带回已经自动接受的本地强候选，使其变成待确认并跳过整段音符。
- 模型单独发现的候选固定 `force_review=True`、`score=0`、`source="vlm"`，由 `clef_gate` 保持待确认：不写 active、不自动改音高；`skipLabel` 跳过候选之后的音符并写 `clef-missing` 警告，页面进入 NeedsReview。工作台出现已定位的待确认谱号事件，点「确认此谱号」后走现有 `manual.py` 重算。与模板/字体候选位置种类一致时仍只补充 `confirmed/confidence`；种类冲突只把本地候选置为强制复核，不覆盖本地候选。
- 经模型紧图确认且几何紧凑的候选可额外压住一个 grade <0.5、完全落在谱号框内的孤立伪符头（例如小号谱号顶部被误拆成的单个符头）；默认模板/字体路径仍要求低分整和弦（≥2 枚符头），不放宽 grade，不删除高分真实音符。命中时写 `supersedes`，待确认阶段只隐藏；接受或人工确认时由 `remove_accepted_glyph_artifacts` 原子清理并记入 `glyphArtifacts`。
- `model_scan` 使用 4096 输出 token、单次 45 秒超时、0 重试，全页扫描 150 秒 + 紧图确认 45 秒预算；模型回答为空、超时或 JSON 异常只记日志并回退现有流程。每页模型扫描最多 12 次条带调用 + 8 次紧图确认，原抽查仍为 6 次/60 秒。
- `clef-diagnostics.json` 增加 `modelScan`（stats、候选、逐条接受/拒绝诊断）；`manifest.json` 增加 `clefModelScanVersion`（例如 `2.1.deepseek-v4.1-flash`，关闭为 0；旧 `1.x` 缓存会自动刷新）。关闭时旧 raw 缺该字段仍复用；开启或换模型时旧缓存触发 refresh；扫描失败或预算耗尽时不把半成品写成可复用版本。`clefReview.pendingCandidates` 保留 `source/model/modelConfidence/supersedes`，`clefTimeline` 中模型候选 source 为 `vlm`。

真实样本验收（2026-12-25，使用 railgun 原始 `source.pdf` 的临时副本 `tmp/acceptance-railgun-vlm-20261225105920`，未改原任务；外部模型实际调用）：
- 诊断纠正：railgun 第 1 页第 8 小节真正漏认的是 x≈1865–1905、y≈1340–1440 的**小号高音谱号**（模板补检峰值 x=1884,y=1392,w=36,h=94, score=0.724，被 `near_notehead` 拒绝；Audiveris 把谱号顶部拆成单个低分符头 `InterId=4142`，grade=0.174）。此前误认为「x≈2141–2194 的高音谱号」的图形实际是 x≈2146/2202/2268 的连杠真实和弦（含 7 个 `unresolved-rhythm` 的 voice=0 音符），不是谱号，不能按谱号清理或重算。
- 新流水线识别退出码 0，总耗时约 149 秒；`CLEF_MODEL_SCAN model=deepseek-v4.1-flash calls=5 confirmCalls=2 candidates=1`，`clef uncertain notes skipped: 20`，`CLEF_REVIEW calls=6 warnings=0`。
- 待确认候选：`measure=8, staff=3, kind=treble, x=1878.4, y=1386.9, w=34.5, h=122.1, source=vlm, confirmed=0, skipped=20`，`supersedes` 为单个低分符头 `4142`；`clefReview.status=needs_review`，`clef-missing:measure=8;staff=0;kind=treble;score=0.000;confirmed=0;skipped=20`。
- 在工作台等价的确认重算（`apply_manual_timeline` 与 `pipeline.py recompute --version 3`）后：`clefReview=pass`、pending=0、notes/headCount 542→541、`glyphArtifacts` 记录 `chordId=9741, interIds=[4142]`、无 clef 警告；m8 真实音符改按高音谱号重算（如 x≈1922 的 3711/3837/3935 → G♯5/D♯5/G4），m7 音符保持原低音谱号音高；`recompute` 退出码 0，日志 `changedPitches=12 insertedClefs=1`；MusicXML 报告 `skippedEvents=[]`、`removedArtifactPitches=1`、`insertedArtifactRests=1`，原来 7 个 `unresolved-rhythm` 提示仍在（它们属于这些真实音符的节奏问题，不是谱号伪音）。
- 测试：`test_clef_model_scan.py` 19 passed；`test_recognition_reuse.py` 增加 VLM 版本/换模型刷新用例；全量 Python `329 passed, 25 subtests passed`；`dotnet build MusicRecognition.slnx` 0 errors（仅既有 NU1903 YamlDotNet）；Domain 43 passed、Infrastructure（`Category!=Integration`）121 passed。未运行前端/远程 CI，也未统计其他页面的模型误报率；该功能默认关闭，真实模型验收只覆盖 railgun 一页。

## 2026-12-25 漏音修复（任务 7d9708，My Dearest 第 3 页）

任务 `7d9708e8860e45fba66c25200c690b8b`（Animenz《My Dearest》第 3 页）修复前最新修订只标注 443/535 个音符：4 个待确认谱号候选让后续 92 个左手音符带 `skipLabel`，简谱与校验快照里都不出现；手动确认后重算发现该页实际有 **8 处**行中换谱号被 Audiveris 整段漏掉（staff 2：x≈373 treble、x≈1245 bass、x≈1385 treble；staff 4：x≈1356 treble；staff 6：x≈372 treble、x≈1250 bass、x≈1382 treble；staff 10：x≈338 treble）。

根因与修复（`clefScanVersion` 3→4，旧 raw 自动刷新）：
- 整页引擎谱号 grade 最高只有 0.623，低于自模板下限 0.65，模板补检一个模板都没取到；已识别的 8 处中只有 4 处由 VLM 扫描看到，另外 4 处完全漏掉。现在整页没有任何高把握模板时回退到 grade≥0.50 的引擎谱号做模板；只要存在任意高把握模板就不回退。
- 窄体高音谱号模板匹配分数 0.726–0.790，却因 34×101 的宽高比 0.337 低于旧下限 0.35 被拒；宽高比下限改为 0.25，8 处全部达到自动接受线（0.726–0.806），不再依赖模型单独发现。
- 紧图确认有时比瓦片初检更准：VLM 对 staff 6 的 x≈372 treble、x≈1250 bass 已经识别并确认了本地候选，但另一次带偏差的瓦片提案在紧图回映后落到同一位置，却未再和 `existing` 对账，于是又追加两条 `force_review` 的 VLM 候选；`merge_candidates` 把 `force_review` 合并回本地强候选，导致 46 个音符被误跳过。现在紧图回映后再次匹配 `existing`，命中就只补充确认证据；同时 `_local_proposals` 不再把已 `accepted` 的模板峰当局部疑点重复送确认。
- 默认门禁未放宽：模型单独发现仍固定待确认；这次 8 处全部由本地模板分数 ≥0.70 自动接受，VLM 只补充确认证据。

真实样本验收（源 PDF 临时副本 `tmp/acceptance-7d97-clef-fix-20261225130734`，未改原任务；VLM 漏认扫描开启，外部模型实际调用）：
- 识别退出码 0，耗时约 264 秒；`CLEF_MODEL_SCAN model=deepseek-v4.1-flash calls=6 confirmCalls=8 candidates=0 confirmedExisting=5`，无 `clef uncertain notes skipped` 日志。
- `clefReview.status=pass`、pending=0；notes/headCount 535/535，`skipLabel=0`、`manual=0`；时间轴含 8 个 active 的 visual 谱号事件；警告为 8 条 `clef-corrected` + 3 条 `unattached-octave-shift`，无 `clef-missing`。
- MusicXML 时间线报告 `changedPitches=143, insertedClefs=8, skippedEvents=[]`；按谱表改动数为 staff 2:44、staff 6:44、staff 10:34、staff 4:21。92 个此前被隐藏的音符全部回到标注；143 个改算音高的音符中，44 个来自 x≈373/372 两处高音谱号（各影响 22 个音），99 个来自另外 4 处高音谱号（staff 2 x≈1385:22、staff 6 x≈1382:22、staff 4 x≈1356:21、staff 10 x≈338:34）。
- 回归抽样：对 30 个不同源文件的现代任务页面离线重跑新模板扫描，其中 26 页自动接受候选与旧输出一致；4 页（含 7d9708）新增了来自低分字体模板的真实行中谱号候选，抽查 5a5fa… 与 bdc097… 的新增高音/低音谱号字形均为真实谱号。未把所有 142 个较新源页面都纳入本轮对照，也未重新统计整库误报率。

## 2026-12-25 模型复核确认链路修复（Kaibutsu 第 1 页）

任务 `f0fde93fb9ba46d1b3be182f8a9b35a3`（Animenz《Kaibutsu 怪物》第 1 页）修订 4 只标注 187/199 个音：system 3 下谱表（staff 6）第 10–11 小节的 4 个三音和弦（12 个音）因换高音谱号候选 x≈1399 未确认而带 `skipLabel`。这个谱号是真实印刷的小号行中换谱号：模板补检 0.654、字体检测（Leland 0.7 倍）0.684，均落在灰区（0.60–0.70）。

实际排查结果：
- **模型能认出来，是流水线把确认结果丢了。** 用复核提示和紧图确认提示各请求模型两次，4 次都返回 `present=true, clef=treble`，confidence 0.98–0.99。灰区 `clef_scan.confirm` 对模板候选的确认本应使其成为 accepted；但随后字体候选 0.684 高于模板候选 0.654，`merge_candidates` 用字体候选替换模板候选时没有继承 `confirmed/confidence/model`，最终候选变成 `confirmed=false, source=font`，重新掉回 pending。
- 全行 VLM 扫描对该小谱号的召回不稳定：一次扫描列出了 `staff 6 treble x≈1463.6, y≈2081, confidence 0.96`，却因 `confirm_budget_exhausted` 未进入紧图确认；同期 6 个低分局部误峰（bass，0.55–0.586）先被确认且全部返回 no clef，另有行首宽框谱号提案消耗确认次数。重跑时全行扫描未列出该谱号，但灰区紧图复核仍稳定确认。
- 8va 八度线不在模型复核的提示范围内；它属于八度恢复阶段，另见下一节。

修复：
- `font_detector.merge_candidates`：高分字体候选接管同一位置时，若种类相同且模板候选已有 `confirmed`，继承 `confirmed/confidence/model`，不再丢失模型确认证据。
- `model_scan._near_known_loose`：x 容差由 4.0 个行距放宽到 5.5 个行距，匹配模型给行首谱号的偏宽包围框中心，避免把已识别的行首谱号再送确认。
- `model_scan.scan`：全行提案与局部疑点按置信度统一排序；高置信全行提案先确认，低分局部误峰不再先耗尽 8 次紧图确认预算。
- 未放宽门禁：模型单独发现仍固定待确认；这里接受的是“模板/字体候选 + 灰区模型明确确认”的本地候选。
- 同步提升缓存指纹：`clefModelScanVersion` 由 `1.1` 升到 `2.1`（`model_scan.VERSION=2`）、`fontDetectorVersion` 由 2 升到 3、`clefScanVersion=4`；旧 raw 重试时会自动 refresh，不会继续复用旧的 187 音结果。

真实样本验收（均使用临时副本、未改原任务；VLM 漏认扫描开启。A：`tmp/acceptance-kaibutsu-clef-fix-20261225141423`，逻辑验证时 manifest 仍是旧版本号；B：见下方刷新验证）：
- 识别退出码 0，耗时约 154 秒；`CLEF_MODEL_SCAN model=deepseek-v4.1-flash calls=5 confirmCalls=6 candidates=0 confirmedExisting=0`（这次全行扫描没有列出小谱号，确认来自灰区复核 + merge 保留）。
- `clefReview=pass`、pending=0；notes/headCount 199/199、`skipLabel=0`；警告包含 `clef-corrected:measure=10;staff=1;kind=treble;score=0.684;confirmed=1`。原被跳过的 12 个音全部恢复，并按高音谱号重算音高。
- 新增回归测试：合并保留确认证据、高置信全行提案不被低分局部峰饿死预算、已有行首谱号宽框不触发紧图确认；全量 Python 见本轮验证结果。
- 刷新路径验收 B（`tmp/acceptance-kaibutsu-refresh-20261225141857`，把修复前任务的 raw 一起复制后以相同源文件重跑）：日志输出 `Recognition pipeline changed (fontDetectorVersion, clefModelScanVersion); re-running instead of reusing cached raw`；旧 raw 是 199 音 / 12 个 `skipLabel` / 1 个 pending，新 raw manifest 为 `clefScanVersion=4, fontDetectorVersion=3, clefModelScanVersion=2.1.deepseek-v4.1-flash`；退出码 0、耗时约 159 秒；`CLEF_MODEL_SCAN model=deepseek-v4.1-flash calls=5 confirmCalls=7 candidates=0 confirmedExisting=0`；结果 `clefReview=pass`、pending=0、notes 199/199、skipLabel=0，警告含 `clef-corrected:measure=10;staff=1;kind=treble;score=0.684;confirmed=1`。这条路径证明旧任务点重识会自动刷新并恢复 12 个音。

## 2026-12-25 无引擎候选时的 8va 自动发现（Kaibutsu 第 1 页）

用户再次重试/重新上传后，第 1 页已是 199/199 个音、`clefReview=pass`（12 个音因换谱号确认恢复），但截图里的 8va 仍未生效：raw 的 `octaveShifts=[]`、`octaveRepair.repairs=[]`，上声部 x≈487–1895 的 23 个音 `octaveShift=0`。引擎日志仍是 `OctaveShiftInter#5021 (grade 0.734, staff 7, OTTAVA ALTA)` + `No chord linked`：未挂接的八度记号被引擎丢弃，没有进入导出的 `octaveShifts`；而旧 `recover()` 只在有引擎候选时验证虚线，所以整页没有任何八度修复。这不是模型复核能力问题——复核提示只覆盖谱号，不要求识别八度线。

修复（`octaves.py` + `operations/recognize.py`，`OCTAVE_RECOVERY_VERSION=3`，`algorithm=opencv-dashed-octaves-v3`）：
- `recover()` 在 `octaveShifts` 为空时启用保守兜底发现：在每条谱表上方或下方 2.0–5.0 个行距内找水平短划链，要求至少 24 段、跨度 ≥30 个行距，且左端有带 ≥2 个空心孔、尺寸符合数字 8 的字形；虚线还必须唯一归属到一条谱表并覆盖至少一个音符。条件不满足就不自动应用；已有引擎候选的页面继续走原路径。
- 自动发现的 span 以 `detectedBy="dashed-line-numeral"` 写入 `octaveRepair.repairs`（附 y、dashCount、inkDensity、staffDistance、numeralBounds、numeralHoles），仍由 `apply_to_notes`、`pitch_validation`、MusicXML 时间线和标注导出统一消费/校验。
- `manifest.json` 增加 `octaveRecoveryVersion`，缓存命中判定包含它；已带 12 音修复但缺该字段的 raw 再次重试时自动 refresh。

验收（`tmp/acceptance-kaibutsu-8va-20261225144338`，复制重新上传后的第 1 页 raw + 源 PDF，未改原任务；VLM 漏认扫描开启）：
- 日志先输出 `Recognition pipeline changed (octaveRecoveryVersion); re-running instead of reusing cached raw`，随后 `octave auto-recovered: staff=7 ALTA x=473-1950`；退出码 0，耗时约 158 秒。
- 新 manifest：`octaveRecoveryVersion=3`、`clefScanVersion=4`、`fontDetectorVersion=3`、`clefModelScanVersion=2.1.deepseek-v4.1-flash`；notes/headCount 199/199、`skipLabel=0`、`clefReview=pass`、pending=0。
- `octaveRepair.repairs` 1 条：`staff=7, kind=ALTA, value=8, x1=473, x2=1950, y=2333, dashCount=82, inkDensity=0.5031, staffDistance=67.0, numeralBounds=[477,2328,22,31], numeralHoles=2`；`octaveShift` 非零音符 23 个，全部在 staff 7、x=487–1895；例如 chordX=487 的 D♯5 → `octaveShift=1, octave=6`。x=354 的第一个和弦与 x≥1993 的 8 个音不在范围内，保持原八度。
- 回归：对 142 个较新源页面离线运行发现器；其中 `octaveShifts` 为空的 46 页逐一检查，仅目标页命中（其余 96 页已有引擎候选，不进入兜底路径）。新增单测覆盖长虚线+数字 8、实线/缺数字不应用、过远虚线不应用。
