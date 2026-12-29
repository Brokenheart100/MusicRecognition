# Copisteria 可选识别引擎

Copisteria 是项目新增的第二个 OMR 引擎，默认仍为 Audiveris 5.11.0。它只在请求显式传入 `engine=copisteria` 时使用，输出仍然是项目统一的 `raw/notes-1.json`、`raw/score.mxl`、`raw/recognition.png` 和 `raw/manifest.json`。

上游：<https://github.com/kobimusic/copisteria>，固定版本 1.3.4，源码 commit `9d7583ff83e365b189eca52ba8d162a53f3ed848`，代码 Apache-2.0。模型权重来自 Hugging Face `kobimusic/copista-28m`（默认 28m 检测器）或 `kobimusic/copista-2m`（2m 检测器）；权重也按 Apache-2.0 发布，仍需按模型卡核对实际使用义务。

## 当前阶段已实现

- `RecognitionEngineKind.Copisteria`（值 1），HTTP 上传接口接受 `engine=Copisteria` 或 `engine=copisteria`，空值仍默认 `Audiveris`；OpenAPI 及前端生成类型同步。
- `pipeline.py --engine copisteria`：复用源文件准备、PDF 几何、`recognition.png`、预处理和原子 `raw` 目录语义，替换识别与导出步骤。
- `scripts/runtime/recognition/copisteria_adapter.py`：调用 Copisteria 的检测/编辑流水线并捕获 writer 的最终音符事件；音符框取自 `Event.si -> rd.layout.syms[si].box`，音高取自已写出的 MusicXML，并读取 part/measure/staff/voice/staffInPart。`interline` 取 Copisteria `layout.sp`。
- 写出 MXL（`META-INF/container.xml` + `score.musicxml`）、`notes-1.json`、用于渲染防压字的 `binary.png`；`notes-1.json` 的 `engine` 为 `Copisteria 1.3.4`。
- `validate_copisteria`：不套用 Audiveris 的 `xmlX`/谱号假设，检查维度、边界、ID、坐标与 `recognition.png`、预处理只改颜色、以及 notes 与 MusicXML 的音高多重集一致性。
- Agent manifest 末尾增加可选 `engineKind`（缺省为 `Audiveris`），Agent 端点按它选择引擎；旧 Agent 客户端缺少该字段时默认 Audiveris，服务端不会把 Copisteria 产物误当 Audiveris 接受。
- 独立准备脚本 `scripts/setup/bootstrap-copisteria.ps1`；未接入默认 `setup.ps1`，也不会在 Worker 运行时自动下载。

## 使用

1. 准备 Copisteria 运行环境（需要联网、Python 3.12+、能够安装 PyTorch 的 Python 解释器和 uv 0.14.0+）。本机（2026-12-21）已在 `.tools/poc-python`（Python 3.14.7）安装 torch 2.13.0+cu130、torchvision 0.28.0+cu130、scipy 1.18.1，已通过 `torch.cuda.is_available()` 并跑通 GPU 推理，并把上游源码与权重放到 `.tools/copisteria`；本机用户环境变量已设置 `COPISTERIA_DEVICE=cuda`。在其它机器上需先安装 uv，再运行：

   ```powershell
   pwsh -File scripts/setup/bootstrap-copisteria.ps1 -Python C:/path/to/python3.12/python.exe
   ```

   默认安装到 `.tools/copisteria`（`src/`、`models/`、`models/yolo_v7_taxonomy.json`）。也可以传入 `-Root` 指定位置。
2. 运行时查找顺序：环境变量 `COPISTERIA_ROOT`，否则 `<repositoryRoot>/.tools/copisteria`。检测器用 `COPISTERIA_DETECTOR=28m|2m`（默认 `28m`），设备用 `COPISTERIA_DEVICE`（未设置时默认 `cpu`；本机已设为 `cuda`；使用 GPU 需安装匹配的 CUDA 版 torch/torchvision）。
3. 在网页右上角齿轮按钮打开的识别设置里，把「识别引擎」切换为 Copisteria 并保存；之后上传的新乐谱会随 multipart 表单传 `engine=copisteria`（选择保存在当前浏览器）。也可以直接调用 `/api/scores` 传该字段。

缺源码、依赖、权重或 taxonomy 时返回稳定错误码 `copisteria-unavailable`；推理失败为 `copisteria-inference-failed`，无法安全映射框/事件为 `copisteria-mapping-failed`，结构不合法为 `copisteria-invalid-output`。任务日志中只记录错误码和脱敏后的原因。

## 第一阶段限制（未完成）

- 不生成 `clefTimeline` / `clefReview`，因此不包含 Audiveris 链路的行中谱号视觉补检、字体字形谱号对账、八度虚线恢复和谱号门禁。人工谱号重算 `recompute` 对 Copisteria 产物尚不可用；修改前请重新识别或继续使用 Audiveris。
- `preflight.py` 和 Worker 启动自检仍要求 Audiveris 工具链存在；因此第一版不是“没有 Audiveris 的纯 Copisteria 运行时”。
- Web 端引擎选择目前放在右上角齿轮打开的设置页中，保存于当前浏览器并作用于之后上传的新乐谱；欢迎页上传区还没有单独的引擎下拉框。
- Copisteria 检测框是 detector 的符号框，不等同于 Audiveris `HeadInter.getBounds()` 的精确符头框；真实钢琴谱上的放置质量、跨谱表/和弦、极坐标映射仍需用样本验收。
- 2026-12-21 已在本机用公开样本 `MusicRecognition.Web/public/samples/minuet.pdf` 通过 `scripts/runtime/pipeline.py --engine copisteria` 实际跑通 28m 检测器 + CPU 推理（约 20 秒）以及 CUDA 推理（torch 2.13.0+cu130，约 12.4 秒），均输出 200 个音符，engine 为 `Copisteria 1.3.4`；尚未建立人工真值，不据此宣称识别准确率，密集钢琴谱的放置质量、跨谱表/和弦与 `binary.png` 渲染效果仍需真实样本验收。

## 验证

- `tests/python/test_copisteria_adapter.py`：参数解析、伪 Copisteria 端到端、事件框映射、MusicXML 元数据、MXL、复用/跨引擎隔离。
- `tests/python/test_copisteria_validation.py`：Copisteria 专用校验。
- `tests/MusicRecognition.Infrastructure.Tests/RecognitionEngineTests.cs`、`AgentManifestCompatibilityTests.cs`：枚举、幂等冲突、Agent manifest 兼容。
- 已执行（2026-12-21）：`.tools/poc-python/Scripts/python.exe -m pytest tests/python -q` → 271 passed（含 Copisteria 端到端伪包测试，验证 `validate_pitches` 兼容路径）；筛选的 .NET 引擎/Agent 测试 16 passed；Api/Worker/Agent 与测试项目的 `dotnet build --no-restore` 通过；Web `npm run api:check`（18 files match）与 `npm run typecheck` 通过；真实 Copisteria 28m/CPU 在公开样本 `minuet.pdf` 上经 runtime 直接识别成功（约 20 秒，200 个音符），切换为 CUDA 版 torch/torchvision 后 GPU 推理成功（约 12.4 秒，200 个音符，`torch.cuda.is_available()` 为真）；`aspire start` 启动后 api/worker/web/PostgreSQL 均 Running/Healthy。尚未验收：人工真值准确率、真实页面渲染后标注质量、以及浏览器端到端上传 Copisteria 任务。

## 2026-12-25 映射修复：隐藏占位休止符

Copisteria writer 在声部提前结束小节时会直接写 `<note print-object="no"><rest/>…</note>` 占位，这个 `<note>` 不经过 `_note` 钩子，不属于 captured 调用。`reconcile_pitches_from_musicxml` 原先把它计入 MusicXML 音符数，导致 `copisteria-mapping-failed`（如 485 vs 484、503 vs 500），使辅助漏音扫描在 Guren 第 2/3/7/9/10 页与 Kaibutsu 第 7 页失败。现 `_musicxml_note_metadata` 跳过 `print-object="no"` 且含 `<rest>` 的隐藏占位休止符；可见休止符仍参与对账。真实重扫 Guren p2/p3/p7/p9/p10 与 Kaibutsu p7 均通过（候选数分别 67/59/49/7/28/1）。回归见 `tests/python/test_copisteria_adapter.py`。
