# 谱号抽查与漏认补检

识别阶段会先做一次本地的漏认谱号视觉补检；此外可以可选地让一个视觉模型复核「引擎把握低」或「位于行中」的谱号。补检能可靠修正时直接重算音高并写提示；证据不足时只跳过受影响段落的标注，其余音符照常生成；模型抽查只提示，不改音高。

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

成功时日志里会出现 `CLEF_REVIEW calls=... warnings=...`。改过 `scripts/runtime/ExportNotes.java` 后先跑 `pwsh -File scripts/setup/prepare.ps1` 重新编译适配器。

## 自动补检漏认谱号

Audiveris 还有一个更难发现的毛病：行中间的小号换谱号整个没被识别，MusicXML 里没有 clef 变更，后续音高就全按旧谱号算。识别阶段现在会先做一次视觉补检：

- 依赖 OpenCV；用 `scripts/setup/setup.ps1 -WithOpenCV` 准备环境。没装 OpenCV 时补检跳过，按原识别结果继续。
- 用本页把握度 ≥ 0.65 的高音/低音谱号做模板，在每条谱表带里做多尺度模板匹配；同种、同尺寸的谱号只保留最高分模板，尺度包含原尺寸 1.0，避免重复匹配和重采样损失。同种谱号若已有把握度高出 0.05 以上的模板，低分模板不再参与匹配：行中换谱号的低分模板在原生尺度容易把连续符头误匹配成谱号。置信度更低的谱号本身可能被遮挡或框错，不能拿来当模板，否则密集符杠会被误匹配成谱号。行尾的 courtesy clef 不参与，因为它不影响本行音高。
- 候选与引擎已识别的谱号对账：同位置已有谱号就交给上面的抽查；同位置没有谱号，才记为漏认。候选与同谱表符头按实际包围盒重叠判断：完整几何信息下，只有覆盖符头至少四分之一才按密集符杠/符头误报丢弃；高谱号只是轻微擦过符头边缘时不丢，换谱号前一个音在横向上贴近但纵向不重叠也不会被误杀。缺少候选或符头包围盒信息时才退回中心距离判断。候选高度按行距在 2.2–7.5 倍范围内接受（原生高音谱号约 7 倍行距）；候选中心还必须落在所属谱表垂直中心 ±0.6 个行距内；模板自带五条谱线，垂直平移一个行距后会重新对齐相邻谱线，装饰线/符杠会产生误匹配。
- 扫描器支持可选 `diagnostics` 列表，记录每个模板/尺度峰值的坐标、尺寸、分数和接受或拒绝原因；pipeline 在没有任何候选时输出一条最高分诊断日志，便于区分“没有疑似谱号”和“候选被过滤”。
- 模板分数 ≥ 0.70（或模型明确确认）时，自动按补认到的谱号重算这一段的音高。重算由 `ExportNotes` 用谱号覆盖表完成，和引擎走同一套音高规则，不是对已有音高做 ±12 移调。
- 分数不够且模型没有确认时，不拦整页：给候选之后、到下一个已知谱号之前的音符打 `skipLabel`，C# 不把它们放进校对快照，简谱也不会标注这些音；其余音符照常生成，并写一条带 `skipped=N` 的 `clef-missing` 警告。
- 成功时写一条 `clef-corrected:measure=...;staff=...;kind=...;score=...;confirmed=...` 警告，前端在校对摘要里列出，并提供「选中这段」方便人工核对。
- 自动补检仍然只是图像证据：谱号被遮挡、字体异常或模板匹配偏位时可能误判；警告不是「已确认正确」，仍需对照原谱。

## 边界

- 这是抽查，不是全量校验；只覆盖上面两类候选谱号。
- 模型可能看错；提示措辞是「请核对」，不能当成自动改音高的依据。
- 裁剪图会发送到配置的第三方接口；密钥和原谱按项目现有要求留在本地。

## 2026-12-16 C1 修复验收

- 修复候选过滤：存在完整候选与符头包围盒时只按重叠面积拒绝；缺少几何信息才退回中心距离。候选高度上限从 6.5 倍行距放宽到 7.5 倍，新增拒绝原因诊断。
- 真实任务 `3267a905a63c4771aefcee0403251e60` 只读复跑（读取 raw 任务数据并调用当前扫描器，未改动任务目录）：
  - `staff=8`、system 4 的候选恢复：measure=8、kind=treble、score=0.694、scale=0.75、x=1690.0、y=2627.0、36×94。
  - 同页还恢复了 measure=3、staff=4、x=603.0、score=0.663 的 treble 候选；说明该页原本至少有两处行中高音谱号被漏掉。
  - 两个候选都低于 `AUTO_FIX_SCORE=0.70` 且未配置模型确认，因此走现有 `skipLabel` 路径：measure 8 跳过 12 个音，measure 3 跳过 6 个音，共 18 个音；写出两条带 `skipped=` 的 `clef-missing` 警告，不把这 18 个音生成简谱。
- 完整流水线复跑：在 `tmp/` 下的新任务目录复制同一 `source.pdf`（SHA-256 `28729a6f...`），执行 `python -u scripts/runtime/pipeline.py recognize --root . --job <临时目录> --extension .pdf --engine audiveris`，退出码 0（约 29.5 秒）；日志为 `clef uncertain notes skipped: 18`，`raw/notes-1.json` 中两条 `clef-missing` 的 `skipped` 分别为 6 和 12，staff 8 的目标 12 个音全部 `skipLabel`、`clefOverride=0`，日志中没有 `clef override`。
- 测试：`python -m pytest tests/python/test_clef_scan.py -q` 为 42 passed；`python -m pytest tests/python -q` 为 156 passed、13 subtests passed。完整 `pwsh -File tests/run.ps1` 通过：Python 157 passed；.NET Domain 37、Infrastructure 68；前端 `test:contract`、`test:unit`、`api:check`、`typecheck`、`lint` 全部通过，退出码 0。

## 2026-12-16 C3/C4 实现与验收

- 新增 `scripts/runtime/clef_timeline.py`、`pitch_resolver.py`、`clef_gate.py`：统一谱号事件时间轴、按达标谱号重算音高、Pass/NeedsReview/Blocked 门禁；`notes-1.json` 增加 `clefTimeline` 和 `clefReview`，另写 `clef-diagnostics.json`。
- 独立字体检测器：新增 `scripts/runtime/clef_font_detector.py`，从 Audiveris 自带 Bravura/Leland/Primus 字体渲染 treble/bass 字形，去谱线后多尺度匹配（0.65–1.10 共 8 档，阈值 0.60），覆盖无音符谱表并输出 courtesy 过滤；3 个真实任务上检出全部 38 个参考谱号，另发现 9 个经放大核对的真实漏认谱号，阈值 0.60 下无假阳性；pipeline 将字体候选与 clef_scan 合并，并把冲突写入门禁。实现验证：3267a9、5737968、93a56e98 分别有 14/22/11 个字体检测，对账后 2/6/1 个漏认候选、0 个冲突；3267a9 pipeline 的 `fontDetections=14`、`fontConflicts=0`。
- pipeline 不再向 `ExportNotes` 传 `clefOverrides` 覆盖表；音高改由 Python `PitchResolver` 基于引擎写出的音高、引擎谱号时间轴和权威时间轴重算，`manifest.json` 增加 `clefTimelineVersion`、`pitchRuleVersion`、`clefScanVersion`、`fontDetectorVersion` 并阻止旧缓存复用。
- 真实任务 `3267a905a63c4771aefcee0403251e60` 的临时任务流水线复跑退出码 0：`clefReview.status=needs_review`，两条 `uncertain_clef_candidate`（measure 3 / staff 4 与 measure 8 / staff 8），共 18 个 `skipLabel`，`clefOverride=1` 为 0，`resolution` 为 300 resolved / 0 changed / 0 unresolved；`warnings` 中两条 `clef-*`。
- MusicXML 预览统一（C3.5）：新增 `scripts/runtime/musicxml_timeline.py`，重写 clefOverride 音符的 `<pitch>` 并在受影响音符前插入带正确 `number` 的 `<clef>`；真实任务 3267a9 用 confirmed active 候选复测，changedPitches=9、insertedClefs=1、目标为 `clef number=2`，`validate_pitches` 通过；`pitch_validation.py` 按 `musicxmlTimelineVersion` 标记使用最终音高对账。
- 测试：`test_musicxml_timeline.py`、`test_clef_annotate.py`、`test_clef_adapters.py` 共 13 passed；全量 `python -m pytest tests/python -q` 为 198 passed、13 subtests passed。
- 尚未完成：人工真值与完整引擎/模型对比（C2.1/C2.4）；人工按谱号校对界面留 C5。C2.1 的预填/复核工具和 C2.4 的适配器/对比入口已落地，仍需人工复核与外部候选模型。
