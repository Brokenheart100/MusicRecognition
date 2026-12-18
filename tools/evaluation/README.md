# 质量评估工具

此目录保留需真实样本、真实任务和独立证据的评估工具，不在默认单元测试中运行。

| 工具 | 用途 |
| --- | --- |
| `validate-opencv.py` | 真实 PDF / 扫描图的 OpenCV A/B 上传、识谱和导出 |
| `analyze-opencv.py` | 分析 A/B 空间差异及拒绝结果 |
| `probe-p3.py` | 对真实 PDF 逐页执行隔离识谱，保留失败现场 |
| `p4-quality-matrix.py` | 多曲目逐页 XML 关联 / 渲染器覆盖矩阵 |
| `clef_benchmark.py` | 按人工谱号/音高注解比较 engine/product 谱号识别指标 |
| `clef_annotate.py` | 从谱号时间轴预填注解草稿、生成可编辑的本地 HTML 复核页，并可合并多页注解 |
| `clef_adapters.py`、`clef_compare.py` | 统一适配器接口和同一注解集上的多预测器对比 |
| `validate-layout.py` | 已保存真实任务的下方优先布局、独立 PDF 栅格验收与合并审阅文件 |

从仓库根目录用项目 Python 执行，各工具支持 `--help`。真实 API 评估先确认 Aspire 资源健康，使用专用任务及忽略目录中的访问凭据。部分评估依赖阶段验收生成的样本 / 记录，输入要求见对应 `docs/` 报告。结果不等同于经人工真值验证的准确率。

## 谱号基准的复核前提

- `clef_annotate.py --task-dir ...` 生成的预填页固定为 `reviewed=false`，只是草稿；人工核对（修改或确认）后才把该页改为 `reviewed=true`。
- `clef_benchmark.py`、`clef_compare.py` 的注解级入口（`evaluate_annotation`、`compare_pages` 及对应 CLI）遇到 `reviewed` 不是布尔 `true` 的页会抛出明确的 `ValueError` 并列出页面 ID，不会把未复核页算入报告。底层 `evaluate_page` 仍保留给单元测试和诊断使用。
- 注解 `schemaVersion` 必须为 1；`notes` 为空时 `pitchAccuracy` 为 `null`，不能用谱号指标代替音高真值。

## 多页合并与对比

```powershell
python tools/evaluation/clef_annotate.py --task-dir <任务目录> --output <annotation.json> --html <review.html>
python tools/evaluation/clef_annotate.py --merge <a.json> <b.json> --output <merged.json>
python tools/evaluation/clef_compare.py --annotations <merged-reviewed.json> --adapters audiveris,font-detector,product,external:name --output <report.json>
python tools/evaluation/clef_benchmark.py --annotations <merged-reviewed.json> --mode product --output <product.json>
```

`--merge` 保留每页原有的 `reviewed` 标记和注解 `schemaVersion`，按页 `id` 校验重复并拒绝重复页。合并后逐页完成人工复核并设置 `reviewed=true`，再运行对比或基准。外部预测可写在页面 `externalPredictions` 的对象中，也可提供 JSON 文件或按页面 ID 命名的目录路径，通过 `--adapters external:<name>` 引用。

## 测试

谱号基准相关 Python 测试从仓库根目录运行，例如：

```powershell
.tools/poc-python/Scripts/python.exe -m pytest tests/python/test_clef_adapters.py tests/python/test_clef_annotate.py tests/python/test_clef_benchmark.py tests/python/test_clef_font_detector.py tests/python/test_musicxml_timeline.py -q
```

完整测试和真实样本验收见 [测试说明](../../tests/README.md)。

依赖 Verovio npm 包的导入检查和最小 ID 探针放在 `MusicRecognition.Web/tools/evaluation/`，在前端目录运行，继续复用同一份 npm 依赖。
