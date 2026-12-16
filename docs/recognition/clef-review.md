# 谱号抽查与漏认补检

识别阶段会先做一次本地的漏认谱号视觉补检；此外可以可选地让一个视觉模型复核「引擎把握低」或「位于行中」的谱号。补检能可靠修正时直接重算音高并写提示，证据不足时整页拦下；模型抽查只提示，不改音高。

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
- 候选与引擎已识别的谱号对账：同位置已有谱号就交给上面的抽查；同位置没有谱号，才记为漏认。候选中心靠近同谱表符头，或其包围盒覆盖某个符头至少四分之一，按密集符杠/符头误报丢弃；高谱号只是轻微擦过符头边缘时不丢。
- 模板分数 ≥ 0.70（或模型明确确认）时，自动按补认到的谱号重算这一段的音高。重算由 `ExportNotes` 用谱号覆盖表完成，和引擎走同一套音高规则，不是对已有音高做 ±12 移调。
- 分数不够且模型没有确认时，整页报 `clef-missing` 失败，不生成可能整段错的简谱。
- 成功时写一条 `clef-corrected:measure=...;staff=...;kind=...;score=...;confirmed=...` 警告，前端在校对摘要里列出，并提供「选中这段」方便人工核对。
- 自动补检仍然只是图像证据：谱号被遮挡、字体异常或模板匹配偏位时可能误判；警告不是「已确认正确」，仍需对照原谱。

## 边界

- 这是抽查，不是全量校验；只覆盖上面两类候选谱号。
- 模型可能看错；提示措辞是「请核对」，不能当成自动改音高的依据。
- 裁剪图会发送到配置的第三方接口；密钥和原谱按项目现有要求留在本地。
