# 谱面音乐字体选择与自动判断

日期：2026-12-15。范围：让 Audiveris 按谱面实际使用的音乐字体族（Bravura / Leland / Primus）识别符头，避免全音符、行中谱号等字形因模板族不匹配被整类漏掉。

## 问题

Audiveris 用字体字形模板识别谱面符号，默认使用 Bravura 模板族。不同制谱软件使用的音乐字体不同：

- MuseScore 4 等谱面使用 Leland。真实样本《Sincerely》（Animenz）第 1 页在 Bravura 下只得到 238 个符头，没有任何 `WHOLE_NOTE`；第 18 小节第 2 谱表的三个全音符被去谱线拆成左右两半，没有进入 `HeadInter`，因此 `ExportNotes` 和所有音高校验都看不到它们。这不是导出过滤，也不是 `recognition/ExportNotes.java` 算法问题。
- 同一页在 Audiveris 的 `MusicFont.defaultMusicFamily=Leland` 下得到 309 个符头，其中 74 个是全音符，缺失的三音和弦恢复为 B3 / E3 / A2；原有 238 个符头中 235 个保留。
- 反向样本 `a9dd3969e40b4f71baa5ca8caf67fc2e`（Sibelius/Opus 谱面）在 Bravura 下有 674 个符头、57 个全音符；切到 Leland 后只剩 618 个符头、0 个全音符。所以不能全局切换字体。
- 把 Sincerely 第 1 页提高到 450 DPI 仍无法恢复目标和弦，只在别处多出 2 个低分全音符，因此提高 DPI 不是该问题的解决方向。

## 运行时行为

`scripts/runtime/pipeline.py recognize` 新增参数：

```text
--music-family auto|bravura|leland|primus   # 默认 auto
```

`scripts/runtime/recognition/music_font.py` 按以下顺序解析字体：

1. **显式指定**：`bravura` / `leland` / `primus` 直接使用对应字体族，不读取 PDF 或图像，`musicFamilySource=explicit`。
2. **PDF 内嵌字体提示**：仅 PDF，读取前 3 页页面资源中的字体名（含 DescendantFonts 和 Form XObject 嵌套资源）。当且仅当只命中 Bravura、Leland 或 Primus 其中一种时采用，`musicFamilySource=pdf`；同时命中多种或读不到时继续下一步。
3. **图像分类**：对 `recognition.png` 去谱线后，先用三种字体的全音符模板（Bravura/Leland 用 `U+E0A2`，Primus 用 Audiveris 旧编码 `U+F0AF`；字号 4 个 interline，尺度 0.90–1.10）做 `TM_CCOEFF_NORMED` 匹配，取每族前 10 个峰值（阈值 0.35）的平均分。自动判定时 Primus 必须至少 0.62 且比 Bravura/Leland 的较高者领先至少 0.03 才采用；否则仍按原有 Bravura/Leland 规则判定，避免新增字体改变既有页面。整音符证据不足（如全音符很少、分数接近）时再用高音谱号模板（Bravura/Leland `U+E050`，Primus `U+F021`；同字号和尺度，取前 5 个峰值且至少 2 个，阈值 0.35）按同样的最低分 0.62 和 margin 0.03 复核。任一阶段确认即采用，`musicFamilySource=image`。Primus.ttf 只有 Microsoft Symbol cmap，运行时用 fontTools 补一个 Unicode cmap 后再交给 Pillow 渲染模板；Primus 字形无法渲染时该族记 0 分，不参与自动判断。
4. **回落**：两个阶段都低置信、缺少 OpenCV/NumPy、缺图或读取失败时都回落 Bravura，`musicFamilySource=default`，不阻断识别。已生成的 raw 缓存不会重新判断字体；已有任务需重新导入。

识别命令把解析结果作为 Audiveris 完整限定参数传入：

```text
-constant org.audiveris.omr.ui.symbol.MusicFont.defaultMusicFamily=Leland
```

只看完整限定名，简写 `defaultMusicFamily=Leland` 会被 Audiveris 忽略。该参数只传给 OMR 识别，不传给 `ExportNotes`。

候选谱表的模板匹配和独立字体检测只提供候选证据；接受、待确认与跳过策略由 `clef/gate.py` 统一决定，字体选择不绕过谱号门禁。

## 任务选项与契约

- **Application / 持久化**：新增枚举 `MusicFontFamily { Auto, Bravura, Leland, Primus }`。`ScoreJob.MusicFamily` 默认 `Auto`；EF 迁移 `20261215063128_AddMusicFontFamily` 增加整数列（Primus 追加在末尾，无需新迁移）。未指定字体的旧任务按 `Auto` 读取。
- **上传 API**：`POST /api/scores` multipart 增加可选字段 `musicFamily`，接受 `Auto/Bravura/Leland/Primus` 及小写写法，空值按 Auto；其他值返回 400 `invalid-music-family`。`JobView.MusicFamily` 返回任务保存的请求值。
- **幂等**：字体选择进入导入幂等比较和浏览器上传身份。同一 `Idempotency-Key` 换字体返回 409 `idempotency-conflict`；同一任务的识别重试沿用原字体设置。改变字体需要重新导入。
- **Worker / ToolEngine**：`RecognizeAsync` 增加 `musicFamily` 参数，并传 `--music-family <auto|bravura|leland|primus>` 给 runtime。
- **Agent 协议**：任务摘要和任务 manifest 增加 `musicFamily`（小写 `auto/bravura/leland/primus`）。Agent 按 manifest 调用本地 runtime。
- **产物字段**：`raw/manifest.json` 记录解析后的 `musicFamily`（`Bravura`/`Leland`/`Primus`）、请求值 `musicFamilyRequested`（`auto/bravura/leland/primus`）和来源 `musicFamilySource`（`explicit/pdf/image/default`）；`metrics.json.toolchain` 记录 `musicFamily` 和 `musicFamilyRequested`。
- **服务端校验**：Agent 上传的 metrics 若带 `musicFamilyRequested`，必须与任务请求一致；若带 `musicFamily`，显式任务必须匹配指定字体，Auto 任务只接受 Bravura、Leland 或 Primus。
- **复用缓存**：识别前复用已有 `raw` 时，除 engine、preprocessing、源文件哈希外还比较 `musicFamilyRequested`。旧 manifest 没有该字段时按 `bravura` 处理，因此默认 Auto 不会复用旧缓存，显式 Bravura 仍可复用。不匹配返回 `recognition-settings-mismatch`。
- **工作台**：欢迎页上传选项增加「谱面字体」下拉框，默认「自动识别」，可选 Bravura/Leland/Primus；上传中断重试时字体选择进入浏览器幂等身份。已打开任务只展示保存的请求选项，解析后的实际字体记录在 Worker 日志（`music family: ...`）、manifest 和 metrics 中。

## 验证记录

- 真实页自动检测（同页在 300 DPI 下）：
  - Sincerely 第 1 页：Bravura 0.8062 / Leland 0.8496 / Primus 0.7476 → Leland。
  - Sincerely 第 7 页：Bravura 0.8006 / Leland 0.8563 / Primus 0.7537 → Leland。
  - Sibelius/Opus 样本 `a9dd3969…`：Bravura 0.8025 / Leland 0.6537 / Primus 0.5843 → Bravura。
  - 多页样本 `24b2ea52…`：Bravura 0.8096 / Leland 0.7020 / Primus 0.6357 → Bravura。
  - 这四份 `source.pdf` 都是已栅格化 PDF，`pdf_family_hint` 均为空，实际走图像分类。
- 运行真实 pipeline 自动识别 Sincerely 第 1 页：日志 `music family: Leland (image)`，manifest 为 `musicFamily=Leland, musicFamilyRequested=auto, musicFamilySource=image`；`notes-1.json` 为 309 notes / 309 heads，第 18 小节第 2 谱表恢复 B3、E3、A2。
- 同一页显式 `--music-family bravura` 能复用已有 Bravura 缓存，说明缓存键按请求值而非解析值比较。
- 行中换谱号误判修复（任务 `93a56e98db0a42188206902b55e7264e`）：原自动检测全音符分数 Bravura 0.7225 / Leland 0.7166，低置信回落 Bravura，导致第 6 小节行中高音谱号被识别为低分 D3，后面的 G4/B4 按低音谱号读成 B2/D3。加入高音谱号复核后该页高音谱号分数 Bravura 0.5858 / Leland 0.6651 / Primus 0.6137 → Leland；用 `--music-family auto` 重新运行完整 pipeline 后 manifest 为 `musicFamily=Leland, musicFamilyRequested=auto, musicFamilySource=image`，谱号表恢复 m6 treble `TREBLE G_CLEF`（x=1394.5，y=1748.5，43×111，grade 0.778），鬼音 D3 消失，两音恢复为 G4/B4，notes 266。
- 复核既有样本：`dfe3f1ba…` 与 `ede59bec…` 的全音符仍选 Bravura（Bravura/Leland/Primus 分数分别为 0.6495/0.6150/0.6036 和 0.6208/0.5882/0.6012），Primus 未改变原有选择；Sincerely 第 1/7 页仍为 Leland，Sibelius/Opus 与 `24b2ea52…` 仍为 Bravura。
- Primus 支持：使用 Audiveris 内置 `res/Primus.ttf`，全音符码位 `U+F0AF`、高音谱号码位 `U+F021`；该字体只有 (3,0) Microsoft Symbol cmap，运行时用 fontTools 补 Unicode cmap 后渲染。自动判定要求 Primus 至少 0.62 且领先 Bravura/Leland 较高者至少 0.03，否则仍走既有 Bravura/Leland 规则；合成三族谱面（全音符与高音谱号）全部正确分类。暂无真实 Primus 谱面样本验证。
- 测试：`tests/python/test_music_font.py` 覆盖设置规范化、阈值/margin、PDF 字体提示、合成三族谱面图分类（全音符和高音谱号）、全音符低置信时的高音谱号复核、Primus 必须明确胜出和缺图回落；`RecognitionEngineTests` 覆盖默认值、持久化、幂等冲突、非法值拒绝和 Primus 持久化。

## 边界

- 自动判断覆盖 Bravura、Leland、Primus；Audiveris 自带的其他字体族（FinaleJazz、JazzPerc、MusicalSymbols）尚未暴露为选项。
- 图像分类先看全音符模板，证据不足时用高音谱号复核；没有全音符且没有足够清晰高音谱号的页（如只有低音谱表）仍可能低置信回落 Bravura，需要手动指定字体后重新导入。
- PDF 字体提示只读取前 3 页且要求单一候选；混合字体 PDF 会交给图像分类或手动指定，图像分类仍可能因页眉或排版差异选错。
- 字体选择只修复「模板族不匹配导致漏认」这一类问题；谱面本身缺墨、遮挡、扫描模糊、Audiveris 其他识别限制仍然存在。自动选择后仍可能有未挂接符头、节奏待定、谱号和八度警告，需要人工校对。
- 当前工作台只在欢迎页设置请求字体，不显示解析后的实际字体；排查时以 Worker 日志、`manifest.json` 或 `metrics.json` 为准。
- 已生成 `raw` 的任务重试会优先复用缓存，不会自动重新做字体图像判断；误判页需要重新导入为新任务（或显式指定字体后重新导入）才会按新判断运行。
