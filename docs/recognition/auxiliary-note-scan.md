# 辅助漏音扫描（Copisteria → 高置信自动补录 / 低置信人工确认）

2026-12-25 初版，2026-12-26 起高置信候选自动补录。本功能用项目已有的可选第二引擎 Copisteria 1.3.4 对同一页再识别一次，找出 Audiveris 没有覆盖的音符候选：检测置信度（`confidence`，Copisteria 的 P(real)）与音位属性置信度（`staffPositionConfidence`，`attr_p.staff_position`）都 ≥ 0.90、且不是低于检测阈值的候选时，标为 `autoAdopted=true`，由 C# 识别解析阶段自动并入修订（作为 `Manual=true` 的手工补录音符、负数 InterId）并走统一自动排版；低于阈值的候选只留在候选清单，由用户对照原谱确认后补录。自动补录不修改 Audiveris 原始 `notes-1.json`，也不替换主流程。

## 为什么需要它

Kaibutsu 第 1 页（源 SHA `0fcb854262a8…`）第 4 行下谱表第 13、14 小节开头各有一个四音低音和弦，共 8 个符头。Audiveris 的 `HEADS` 阶段在这两处一个 head/chord 都没有产出（raw 仅 199 个音），不是标注被隐藏，也不是谱号或 8va 后处理能补回的；这类相邻二度符头左右错开重叠、又位于下加线区域时会被漏检。Copisteria 同页检出 206 个音，其中多出的 8 个正好是这两组和弦：

- m13：F♯3、A♯3、C♯4、D♯4；
- m14：F𝄪3、A♯3、C♯4、D♯4（最低音 `alter=2`）。

## 使用方式

1. 设置 →「识别与谱号复核」打开「辅助漏音扫描（Copisteria）」，保存设置。开关默认关闭，独立于谱号模型复核；不需要配置模型接口或密钥。
2. 打开该开关后，下一次 Audiveris 识别会在主流程末尾用本机 Copisteria 再读同一页。旧 raw 没有 `auxiliaryNoteScanVersion` 指纹时会自动刷新，不用手动清缓存。
3. 识别完成后，高置信候选已经自动补录进修订并完成排版；如果仍有低置信候选，**画布上方（谱表/声部筛选条右侧）**出现黄色入口「疑似漏音 N（待确认）」，首次到达该修订时还会弹出提示「仍有 N 个低置信漏音待确认」；点击「查看待确认」或黄色入口会打开检查器并直接滚到候选清单。没有低置信候选时不显示入口和提示。
4. 候选清单在检查器「校对摘要」里是一张独立的「疑似漏音」卡片：标题行有琥珀色扫描图标、待确认数量徽标、`Copisteria 辅助扫描 · 低置信待确认` 和自绘折叠箭头；说明下方是两列按小节筛选胶囊（如 Guren 第 2 页的「全部 13」「第 3 小节 10」「第 4 小节 2」「第 21 小节 1」，选中项为琥珀色）；候选行显示「第 N 小节 · 第 N 谱表 · 置信度 N%」和右侧音高徽标，操作按钮为「选中」「确认补录」「忽略」（短标签配合 `title` / `aria-label` 保留「选中这段」「确认并补录」「忽略」的完整说法）。清单放在固定最大高度的 `UScrollArea` 里（`min(21rem, 46dvh)`），标题、说明和筛选固定不动，只有候选卡片在浅槽内滚动；鼠标滚轮、触控板和聚焦后的键盘都可滚动，上下 14px 渐隐遮罩提示还有内容。
5. 「确认补录」（完整说法「确认并补录」）只把该低置信候选写进当前页草稿并选中，和其他手工补录一样需要点「保存修改」生成新修订；保存后候选自动从清单消失。已有手工音符覆盖同一位置时也不会再显示。自动补录的音符如果自动排版仍找不到不遮挡的位置，会像普通音符一样进入「待手动放置」，用户可在画布上拖到满意位置；删除某个自动补录的音符（草稿里删除并保存）后，对应候选警告会重新出现在待确认清单里，可重新判断。

## 数据流与产物

主引擎仍为 Audiveris，顺序为：Audiveris 导出 → 谱号/八度/音高校验 →（开启时）Copisteria 辅助扫描（按置信度标记 `autoAdopted`）→ 写 `notes-1.json` 与 `auxiliary-note-candidates.json` → `validate` → 原子发布 raw → C# 解析 notes 时把 `autoAdopted=true` 的候选作为手工音符并入快照 → 按修订统一排版。Python 辅助扫描仍不改 `notes`；自动补录发生在 C# 的 `ToolEngine.RecognizeAsync`（仅普通整页识别；区域重识别走独立合并，不自动补录）。

- 候选审计文件：`<raw>/auxiliary-note-candidates.json`，含 `status`、`engine`、`tolerance`、`audiverisNoteCount`、`copisteriaNoteCount`、`matchedCount`、字段偏移、`autoAdoptedCount`、`reviewCount`、`autoAdoptThresholds`、耗时与候选列表（坐标、小节、谱表、声部、音高、`confidence`、`staffPositionConfidence`、`detectorCandidate`、`autoAdopted`、`reviewReasons`）。`autoAdopted=true` 的候选由此文件驱动 C# 自动补录；`reviewReasons` 说明为什么留给人工（如 `low-confidence`、`low-pitch-confidence`、`missing-confidence`、`subthreshold-detection`）。
- 候选提示：在 `notes-1.json` 的 `warnings` 末尾追加 `auxiliary-note:id=…;x=…;y=…;w=…;h=…;staff=…;staffInPart=…;system=…;measure=…;part=…;voice=…;step=…;alter=…;octave=…;confidence=…;staffPositionConfidence=…;auto=0/1`（旧版 warning 可没有最后三段）。自动补录候选的 warning 也保留（`auto=1`），因此删除自动补录后能重新进入待确认；前端按手工音符位置覆盖过滤，所以已自动补录的默认不出现在清单。前端只解析这种结构化文本展示，不把候选直接写进 `notes`。
- 缓存指纹：`manifest.json` 新增 `auxiliaryNoteScanVersion`。当前算法版本开启时为 `3.copisteria-1.3.4`；关闭或本次扫描失败时为 `0`。复用缓存的判定同时比较该版本、主引擎版本和原有各项版本；旧 raw 的 `1.copisteria-1.3.4`、`2.copisteria-1.3.4` 或 `0` 会在下次重新识别时自动刷新。注意旧 raw 没有置信度字段，必须重新识别生成版本 3 才具备自动补录信息。
- 设置：`RecognitionSettings.AuxiliaryNoteScan`（默认 false）→ API `auxiliaryNoteScan` → Worker 以 `MUSICRECOGNITION_AUXILIARY_NOTE_SCAN=1/0` 传入 Python；设置文件存在时显式写 0/1，旧部署无设置文件时回退 Worker 环境变量。

## 对账规则与保守边界

- 空间对账容差：`max(16, 1.25 × interline)` 像素；本页 `interline=18`，容差 22.5 px。Copisteria 音符中心落在任一 Audiveris 音符容差内视为已覆盖，不产生候选；未覆盖的才进入候选。
- 两套引擎编号体系不同（Copisteria 的 `staff/system` 从 0 开始，Audiveris 从 1 开始）；偏移从已匹配音符对学习，不写死页面经验。**局部小节偏移**优先取同一 `(Copisteria system, staff)` 组的众数；样本不足时 `staff/system/measure/staffInPart` 按 system 组回退，最后才用全页众数。Guren 第 2 页实测前 3 组 `measure` 偏移为 0、后 3 组为 +1，全页众数会漏改后几组候选的小节，因此不能只取全页众数。
- 只输出合法音高（A–G、`alter` −2…2、八度 0…9）、合法编号且该谱表在 Audiveris 本页存在的候选；同一容差桶内重复候选去掉。
- 高置信候选会自动新增为 `Manual=true` 的补录音符并自动排版，不改写 Audiveris 原始音符音高；低置信候选不自动新增，仍由人工确认。忽略仅在当前检查器会话隐藏（`ignoredAuxiliary`），刷新后可重新判断，不写入服务端。自动补录的音符与手工补录一样可拖动、改音高、改样式、隐藏或删除。
- 不覆盖的缺口：只能补 **Copisteria 自己也检出了** 的漏音；Copisteria 同样漏掉或读错音高/重升号的，仍要靠候选位置对照原谱和人工校对。候选列表不是真值，重升号等尤其要对照原图确认。
- 失败降级：Copisteria 环境缺失、推理失败或临时文件异常时，主流程继续发布 Audiveris 结果，日志记 `auxiliary note scan skipped`，候选为空，`auxiliaryNoteScanVersion=0` 使下次可重试；不会把失败结果当作成功扫描缓存。
- 已知限制：只有本页重新识别后才会产生或刷新辅助候选。Kaibutsu 第 1 页已有 8 个候选可用；第 2–4 页若在开关保存前识别，raw 没有辅助指纹，需要逐页重新识别；第 7 页的 `copisteria-mapping-failed` 已由 2026-12-25 深夜的隐藏占位休止符修复（见下），重识别后可正常扫描。Guren 的 5 个曾失败页面同样已修复；但已有旧修订里的候选仍是旧算法产物（版本 1），需重新识别才按版本 2 刷新。

## 关键文件

- [auxiliary_notes.py](../../scripts/runtime/recognition/auxiliary_notes.py)：对账、候选结构化 warning、Copisteria 调用与临时目录清理。
- [recognize.py](../../scripts/runtime/operations/recognize.py)：挂接主流程、追加 warning、写审计文件、缓存指纹。
- [RecognitionSettings.cs](../../MusicRecognition.Application/Models/RecognitionSettings.cs)、[SettingsEndpoints.cs](../../MusicRecognition.Api/Endpoints/SettingsEndpoints.cs)、[ToolEngine.cs](../../MusicRecognition.Infrastructure/Recognition/ToolEngine.cs)：设置与 Worker → Python 环境变量。
- [auxiliaryCandidates.ts](../../MusicRecognition.Web/app/utils/auxiliaryCandidates.ts)、[ReviewSummary.vue](../../MusicRecognition.Web/app/components/ReviewSummary.vue)、[AppSettings.vue](../../MusicRecognition.Web/app/components/AppSettings.vue)：候选解析/筛选与确认补录界面、设置开关。
- [test_auxiliary_notes.py](../../tests/python/test_auxiliary_notes.py)、[tool-process-tests](../../tests/MusicRecognition.Infrastructure.Tests/ToolProcessTests.cs)、[auxiliary-candidates.test.ts](../../MusicRecognition.Web/tests/unit/auxiliary-candidates.test.ts)：对账、warning 往返、缓存指纹、设置透传与候选筛选回归。

## 2026-12-25 验收

- 独立环境全管线（开启辅助扫描 + 原模型复核）：页面 1 从旧 raw 刷新，日志 `Recognition pipeline changed (octaveRecoveryVersion, auxiliaryNoteScanVersion)`；`CLEF_MODEL_SCAN ... calls=5 confirmCalls=7`、`octave auto-recovered: staff=7 ALTA x=473-1950`、`auxiliary note scan: engine=Copisteria 1.3.4 candidates=8 matched=198 elapsed=7.04s`；199 个音、17 条警告（9 原有 + 8 候选）、候选 8 个；manifest `auxiliaryNoteScanVersion=1.copisteria-1.3.4`。
- 真实 Worker + API + 浏览器：启用开关上传页面 1，任务 `77f3449d…` 约 117 秒完成后检查器显示「疑似漏音 8 个（Copisteria 辅助扫描）」与 8 组「确认并补录」；逐条确认 8 个并点保存，生成修订 2（Ready）：207 个音符、8 个手工音符（interId −1…−8，音高/坐标与候选一致）、`annotations.json` 从 199 增至 207；刷新后显示 207 个音符且候选清单消失。关闭开关保存后 API 返回 `auxiliaryNoteScan=false`，其余设置与密钥保持不变。
- 回归：Python 345 passed / 25 subtests；前端单元测试 48 passed、类型检查、ESLint、契约测试、OpenAPI 快照一致性通过；后端构建 0 错误，相关设置/环境变量单测 7 passed。（当时算法版本为 1；当前版本为 2，新增的映射与对账测试见下。）

### 2026-12-25 晚间：候选已生成但入口不可见的修复

用户开启开关后仍反馈「没有识别出来」。核对真实数据：新上传的 7 页 Kaibutsu 第 1 页任务 `93f7fbb9…` 在 22:18 重新识别、22:20 完成，修订 2 的 `Snapshot.warnings` 已包含 8 条 `auxiliary-note:`（raw `auxiliary-note-candidates.json` 为 199 个 Audiveris 音、206 个 Copisteria 音、匹配 198、候选 8）；后端链路是通的。问题在前端可见性：

- 1600×1000 窗口实测，候选 `<details>` 位于视口外 y≈1910–3461；检查器不是内部滚动容器，整个页面才能向下滚，而顶部的图标/提示没有指出候选存在，所以看起来像「没有识别」。
- 修复：把待确认候选数提升到 workspace store；在画布上方筛选条增加始终可见的「疑似漏音 N（待确认）」黄色入口；识别完成/重识别到带候选的新修订时弹出提示并提供「查看待确认」（每个修订只提示一次，已用手工音符覆盖的候选不计入）；点击入口或提示会打开检查器并 `scrollIntoView` 滚到候选清单；候选行改为紧凑两行布局，高度从约 1551px 降到 599px。
- 浏览器复验（独立测试任务 `41580b9a…`，1600×1000）：加载后顶部黄色入口可见（y≈401–426）、提示含「查看待确认」；点击后页面只滚动 45px，候选清单位于 y≈371–970 完全进入视口；逐条确认 8 个后入口消失；保存后 207 个音符、8 个手工音符，API 修订 2 Ready，`annotations.json` 207 条；提示与候选清单不再出现。
- 对真实任务 `93f7fbb9…` 的修订 2 不需要重新识别：刷新页面会读取已有的 8 条候选 warning，顶部入口和提示即可把它们带到眼前；确认并保存后生成修订 3（207 个音符）。

### 2026-12-25 深夜：Guren no Yumiya D 段仍漏音（第 2 页映射失败 + 局部小节偏移）

用户开启开关后在 Guren no Yumiya 的 D 段仍看到大量未标注的旋律音。核对 23:52 上传的 10 页 Guren：D 段在**第 2 页**，任务 `fcba90d3…`，对应 system 4（第 4 行）、上谱表 staff 7、第 14–17 小节。

数据证据：

- Audiveris 在这页只输出 389 个音，D 段上谱表只有 10 个音被识别（x=356 的四音和弦、x=512、x=1362 的四音和弦、x=2294），而原谱这一行上谱表实际约有 25 个音；screenshot 中未标注的音头正好缺少 15 个。
- 该页辅助扫描当时返回 `failed: copisteria-mapping-failed`：`Copisteria writer emitted 485 MusicXML notes for 484 captured writer calls`，没有产生任何候选。Guren 第 2、3、7、9、10 页都因同类错误失败（差 1 个；Kaibutsu 第 7 页差 3 个）。

根因与修复：

1. **隐藏占位休止符被误计为音符。** Copisteria 的 writer 在声部提前结束小节时直接补写 `<note print-object="no"><rest/>…</note>`（不经过 `_note` 钩子）；`_musicxml_note_metadata` 把这个占位休止符也当成一个 MusicXML 音符，与 `captured` 的调用数对不上。现跳过 `print-object="no"` 且含 `<rest>` 的隐藏占位休止符，仍保留经过 `_note` 写出的可见休止符用于对账。
2. **小节编号偏移不是全页常量。** Guren 第 2 页前 3 组谱表 `measure` 偏移为 0，后 3 组为 +1；原先全页众数取 0，会把 D 段候选标成第 13–16 小节而不是第 14–17 小节。现对每个候选优先使用同一 `(Copisteria system, staff)` 组已匹配音符的局部偏移，并在样本不足时按 system、全页回退；`staff+1, system+1` 仍由分组众数学习。
3. **候选很多时的可达性。** 第 2 页共有 67 个未覆盖候选，D 段 15 个排在第 45–59 条；只滚到清单开头仍看不到 D 段。候选清单改为独立卡片：两列小节筛选胶囊（可见「全部 52」「第 14 小节 3」等，数量单独成徽标；`aria-pressed` + 完整 `aria-label`）、每条候选的统一行布局（小节/谱表 + 音高徽标 + 一行「选中 / 确认补录 / 忽略」按钮，不再换行或截断）、固定最大高度的 `UScrollArea` 候选槽（`min(21rem, 46dvh)`，`role="region"`、可聚焦）。点击某个小节只显示该小节候选并回到顶部，确认完自动回到全部。小视口（例如 1024×768）卡片比检查器可视区高时，「查看待确认」改为直接把候选清单滚进视口，避免列表被下沿截断。

验证：

- 全管线副本（开启辅助扫描 + 模型复核）：`Recognition pipeline changed (auxiliaryNoteScanVersion)`；`auxiliary note scan: engine=Copisteria 1.3.4 candidates=67 matched=386 elapsed=12.38s`；退出 0，用时 183.8 秒；manifest `auxiliaryNoteScanVersion=2.copisteria-1.3.4`；notes 389、warnings 69（2 原有 + 67 候选）；D 段 15 个候选映射到上谱表 staff 7、system 4、小节 14–17（第 14 小节 3 个、15 小节 3 个、16 小节 4 个、17 小节 5 个），坐标分别落在原谱未标注的符头位置（如 m14 B3 x≈452/753、A♯3 x≈633）。
- 真实 Worker 上传同页副本（任务 `25e324d8…`）：约 145 秒完成，修订 1 为 389 个音符、69 条警告、67 条 `auxiliary-note:`、D 段上谱表 15 条；真实验证「疑似漏音 67（待确认）」提示可见。
- 浏览器确认流程：按小节筛选后，D 段 15 个候选全部点击「确认并补录」并保存；API 修订 2 Ready：404 个音符、15 个手工音符（system 4 / staff 7：m14 3 个、m15 3 个、m16 4 个、m17 5 个），`annotations.json` 404 条；D 段上谱表标注由 10 个增至 25 个（m14 8、m15 3、m16 8、m17 6），下谱表 32 个不变；其余 52 个候选继续等待确认，入口显示「疑似漏音 52（待确认）」。
- 候选卡片改版浏览器复验（同一任务修订 2，剩余 52 条候选；Chrome/Playwright，1600×1000 默认深色）：
  - 卡片完整落在检查器可视区内：候选槽 210×338px（内部滚动区可视高 336px、内容高 3386px），首屏完整显示 5 张 196×61px 卡片（间距 4px）；标题显示「疑似漏音 52」+「Copisteria 辅助扫描 · 待确认」，两列筛选胶囊 13 个共 7 行，单个 103×24px，标签均无截断。
  - 第一行卡片「第 1 小节 · 第 1 谱表」/ 音高徽标 `E6`；三枚操作按钮同一行且都在卡片内：「选中」39px、「确认补录」92px、「忽略」39px，无省略号、无换行。
  - 真实滚轮在槽内向下 300px、5000px 只改变候选区 `scrollTop`（300、3050=最大值），检查器 `.inspector-content` 的 `scrollTop` 保持 1460、页面 `window.scrollY` 保持 45；渐隐遮罩随位置切换（顶部只淡出下沿 → 中段上下都淡出 → 底部只淡出上沿）；聚焦候选区后按 PageUp 从 2930 滚到 2636。
  - 点「第 1 小节 4」后只显示 4 张卡片，候选槽自动缩到 266px 且无渐隐遮罩，整块卡片缩到 588px；切回「全部 52」后回到顶部并恢复 336px。
  - 卡片内「忽略」后候选 52→51，标题/入口/`aria-label` 同步为 51；未保存刷新恢复 52。卡片内「确认补录」同样使候选 52→51（只进草稿，未保存、未改服务端修订）；折叠标题行后 `details.open=false` 且箭头旋转，再点恢复。
  - 浅色主题：卡片暖白渐变 `#fffdf8→#fff`、候选槽 `#f5f6fa`、白卡片、激活胶囊 `#fff3dd`/`#a8640c`、主按钮 `#eef0ff`/`#4b53c4`；深色：`#252219→#181b24`、半透明卡片 `#ffffff0d`、激活胶囊 `rgb(242,198,109)`、主按钮 `rgba(154,162,255,.17)`/`#ced3ff`、滚动条 `#4f5a73`。
  - 响应式与英文：900×1000 浮层检查器（宽 285px）下卡片 253×658.3px 完整可见，无横向溢出、无常驻截断；1024×768 卡片 675.6px 高于内容可视区 478px 时，打开即把候选槽滚到视口内（槽 y≈372–710，完整可见）；英文 locale 为标题 `Missed notes 52`、按钮 `Locate` / `Add note` / `Ignore`（49.1 / 71.7 / 49.2px），同样一行且无截断。
- 之前失败的 6 个页面全部重扫成功：Guren 第 2 页 67 候选（cop 453 / aud 389）、第 3 页 59（595/541）、第 7 页 49（624/574）、第 9 页 7（515/512）、第 10 页 28（567/543）；Kaibutsu 第 7 页 1（477/492）。这些是候选数，不是已确认的正确音符数。

仍未解决/需要人工的部分：

- （2026-12-25 初版记录）当时 67 个候选全部需要人工确认；2026-12-26 起按置信度自动补录高置信项、低置信项保留人工确认，详见下一节。
- 目前仍需逐页重新识别来生成新版本候选（算法版本从 1 升到 2，旧 raw 的 `1.copisteria-1.3.4` 或 `0` 会在重识别时自动刷新）；旧修订不会被自动改写。此前已成功产出候选的页面（如 Guren 第 4、5、8 页与 Kaibutsu 第 1 页）仍是旧版局部小节偏移的结果，重新识别后才按新版重算。
- 候选清单很长（本页 67 条）时，清单在检查器内固定最大高度滚动并按小节筛选；跨多页的同名小节仍需逐页处理。
## 明确不宣称的事项

本验收证明「能发现候选并人工确认补录 Kaibutsu 第 1 页的 8 个漏音、Guren 第 2 页 D 段的 15 个漏音」，以及失败/关闭时不影响主流程；**不**证明真实页面的全量准确率、recall 或 precision 已提升到某个百分比，也不证明 Copisteria 在其他谱面上的候选误报率。自动补录的阈值与验证见下一节；它降低人工量，但不把 Copisteria 候选变成人工真值。

## 2026-12-26：高置信漏音自动补录并排版

用户反馈「漏音能不能自动排版，实在不确定的再我来手动排版」。本次把 Copisteria 的检测置信度接进辅助扫描：不再让全部候选都等待逐条确认，而是高置信候选直接并入修订并交给既有自动排版；低置信候选继续留在检查器候选清单。

### 判定规则与数据流

- Copisteria 适配器从 `layout.syms[si]` 保留 `p`（P(real)）→ `confidence`，`attr_p.staff_position` → `staffPositionConfidence`，以及子阈值标记 `detectorCandidate`。这些字段只做诊断和门禁，不改变 Copisteria 主引擎的识别输出。
- `auxiliary_notes.build_candidates` 自动补录条件：`confidence >= 0.90` 且 `staffPositionConfidence >= 0.90` 且 `detectorCandidate=false`；任一项缺失或不达标就进入 `reviewReasons`，保持人工确认。阈值写在 `auxiliary_notes.AUTO_ADOPT_CONFIDENCE` / `AUTO_ADOPT_STAFF_POSITION_CONFIDENCE`，同时输出到 artifact 的 `autoAdoptThresholds`。
- 自动候选写入 `auxiliary-note-candidates.json`（`autoAdopted=true`），warning 保留并追加 `confidence`、`staffPositionConfidence`、`auto=1`。C# `AuxiliaryNoteAdoption.Apply` 在 `ToolEngine.RecognizeAsync` 解析普通整页识别结果时，把 `autoAdopted=true` 的候选作为 `Manual=true`、负数 `InterId` 的补录音符追加进快照，再由既有 `labels` → `annotate.py`/`layout.py` 自动找不遮挡位置。低置信候选不进入快照，仍由前端候选清单人工确认补录。
- 自动补录的音符与手工补录共用同一套逻辑：可拖动、改音高、改样式、隐藏或删除；自动排版仍放不下时状态为 `needs-manual-placement`，进入页头「待手动放置」；删除自动补录并保存后，原 warning 重新进入待确认候选清单。区域重识别不自动补录，避免临时页与旧修订手工编号冲突。
- `auxiliaryNoteScanVersion` 升到 `3.copisteria-1.3.4`，缓存指纹变化使旧 raw 在重试时自动重新识别；旧版本 raw 没有置信度字段，不能直接自动补录。

### 真实页面置信度分布（同一 Copisteria 模型重放旧 raw 的 `engine-input.png`）

| 页面（任务目录前 8 位） | 候选数 | 自动补录 | 留待人工 | 说明 |
| --- | ---: | ---: | ---: | --- |
| Guren 第 2 页 `25e324d8` | 67 | 54 | 13 | 13 个低置信；其中 7 个同时音位置信度不足，集中在 m3–m4 的误检/弱证据区 |
| Guren 第 3 页 `3cfa1f5e` | 59 | 57 | 2 | `aux-8` p=0.891、`aux-59` p=0.826 |
| Guren 第 7 页 `a60b7937` | 49 | 47 | 2 | p=0.767 / 0.807 |
| Guren 第 9 页 `3adc079c` | 7 | 7 | 0 | 全部高置信 |
| Guren 第 10 页 `eb98dbb0` | 28 | 26 | 2 | p=0.862 / 0.836 |
| Kaibutsu 第 1 页 `93f7fbb9` | 8 | 8 | 0 | 此前人工确认的 8 个和弦音全部高置信（p≥0.997） |
| Kaibutsu 第 7 页 `5e7635e4` | 1 | 1 | 0 | 全部高置信 |
| Moonlight 第 10 页 `d0fc4c5b` | 4 | 4 | 0 | p=0.981–0.997；都在 Audiveris 漏检的低音/加线附近 |

### 自动排版回放（真实 raw + 新的 autoAdopted 候选，`annotate.py`/`layout.py`）

- Guren 第 2 页：原始 389 个 Audiveris 音符 + 54 个自动补录 = **443 条 annotations，全部 `placed`**；`manualPlacementRequired=0`、`fallbackPlaced=0`、`manualNoteCount=54`、`annotatedHeadCount=443`；D 段 15 个高置信漏音全部在自动补录和自动放置之列，剩余 13 个低置信不自动写入。
- Moonlight 第 10 页：原始 345 个音符 + 4 个自动补录 = **349 条 annotations，全部 `placed`**；`manualPlacementRequired=0`、`fallbackPlaced=0`、`manualNoteCount=4`。4 个新增标注为 ♭3、♯1、♭3、♯1（分属 m3/m4 第 3 谱表）。
- 这两次回放使用真实 raw、真实 Copisteria 置信度与真实 `annotate.py` 布局/PDF 输出逻辑；C# 侧的候选解析、负数 InterId、边界换算、手工标记有 `AuxiliaryNoteAdoptionTests` 单测覆盖。
- **真实 Worker 端到端验证**（2026-12-26 15:00 重启 Worker 加载 `AuxiliaryNoteAdoption` 后，处理用户重新上传的 Moonlight 12 页文档）：
  - 第 7 页任务 `4b547784-1216-42ee-8310-5fc48f46965d`：manifest `auxiliaryNoteScanVersion=3.copisteria-1.3.4`、`pitchRuleVersion=2`；raw 371 个 Audiveris 音、1 个高置信候选（`aux-1`，p=0.968、sp=0.9973，m11 staff7 B♯3）；修订 1 `metrics.json`：`headCount=371`、`manualNoteCount=1`、`annotatedHeadCount=372`、`placed=372`、`manualPlacementRequired=0`；`annotations.json` 372 条（1 条负数自动补录 ♯7 已放置），`annotated.pdf` 生成。
  - 第 10 页任务 `51ea3ade-196c-47f9-b3dd-5c83366b859a`（即最初报错页面）：raw 345 个 Audiveris 音、4 个候选（p=0.981/0.997/0.991/0.997，sp=0.9949/0.9351/0.9783/0.9588），**4 个全部 `autoAdopted`**；修订 1 `annotations.json` 349 条全部 `placed`，`manualNoteCount=4`、`manualPlacementRequired=0`、`fallbackPlaced=0`；自动补录标注为 m3 staff3 的 ♭3、♯1 与 m4 staff3 的 ♭3、♯1，全部有 `labelBounds`，`annotated.pdf` 已生成。这直接验证了用户这一页的漏音会自动补录并自动排版，且不再触发之前的 `alter=3` 识别失败。
- 回归：Python `pytest tests/python -q` **357 passed + 25 subtests**；基础设施非集成测试 **130 passed**；前端单元测试 **49 passed**，`typecheck`、`lint` 通过。新增用例覆盖置信度字段导出、自动/人工判定边界（0.90/0.90、无置信度、子阈值检测）、warning 新字段与 C# 自动并入逻辑。

### 边界

- 0.90 阈值是根据已有人工核对结果（Kaibutsu 8 个、Guren D 段 15 个）和多页置信度分布确定的保守启发式，不是人工真值上的最优分类器；未做全量逐音真值评估。自动补录仍可能包含误检或音高/重升号读错，因此自动补录的音符保留 `Manual=true` 可删除/修改，候选 warning 也保留用于回溯。
- 自动排版优先保证不遮挡原谱和已有标注；密集页面若个别自动补录音符仍找不到安全位置，会进入既有「待手动放置」流程，用户可拖动；低置信候选仍走「确认补录 → 保存修订」流程。
