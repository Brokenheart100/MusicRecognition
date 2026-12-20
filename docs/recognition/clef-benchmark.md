# 谱号识别基准与选型

日期：2026-12-16（2026-12-18 明确 C2.4 范围并增补三页 reviewed 冒烟）
状态：框架与初版样本池已建立；C2.4 范围固定为现有 Audiveris 5.11.0（与 `font-detector`、`product` 对照），不等待升级版 Audiveris、其他 OMR 引擎或训练模型，外部候选只作为后续可选扩展；2026-12-18 完成三页 reviewed=true 冒烟（不是 C2.4 验收）；正式 20–30 页人工真值（尤其 `notes` 音高真值）尚未完成。
相关：[谱号识别新架构](clef-architecture.md) · [谱号补检](clef-review.md) · [实施待办](clef-architecture-todolist.md)

## 目标与指标

评估脚本为 `tools/evaluation/clef_benchmark.py`。它在同一份注解上支持 `engine`（只看 Audiveris 原始谱号）和 `product`（读取产品 `clefTimeline` 和 `clefReview`）两种模式，便于比较引擎基线与补检/时间轴后的结果。

输出指标：

- 谱号事件召回率 `recall`、精确率 `precision`、种类准确率 `kindAccuracy`，并按谱号形态分类。
- 有音符真值时的最终音高正确率 `pitchAccuracy`。
- 待确认页面比例 `needsReviewRate`。
- 静默错误率 `silentErrorRate`：页面存在漏认或认错谱号但 `clefReview.status` 仍为 `pass`。验收集目标为 0。
- 单页平均耗时 `meanPageElapsedMs`：预测加载与评估耗时，用于比较不同引擎/模型。

事件匹配按 `staff` 和横向容差 `0.8 × interline` 做贪心最近匹配；同一位置不同 `kind` 计为漏种类，不重复计召回。

## 注解格式

```json
{
  "schemaVersion": 1,
  "pages": [
    {
      "id": "3267a905a63c4771aefcee0403251e60",
      "taskDir": "output/backend/3267a905a63c4771aefcee0403251e60",
      "fontFamily": "Bravura",
      "interline": 18,
      "clefs": [
        {
          "system": 4, "staff": 8, "staffInPart": 1,
          "x": 1690.0, "kind": "treble", "size": "small",
          "courtesy": false, "role": "inline", "provenance": "manual"
        }
      ],
      "notes": [
        { "interId": 4405, "step": "E", "alter": 0, "octave": 4 }
      ]
    }
  ]
}
```

- `clefs` 必填；`notes` 为可选的最终音高真值，按 `interId` 核对。
- `staff` 是全局 staff id，`staffInPart` 供人工对照；`role` 可为 `system_start`、`inline`、`courtesy`，缺省按 `courtesy`、`size=small`、`inline` 推导。
- `taskDir` 指向本机任务目录；`clef_benchmark.py` 从该目录的 `raw/engine-notes-1.json` 或 `raw/notes-1.json` 读取预测。原始谱面与任务产物不提交到仓库。

运行示例：

```powershell
python tools/evaluation/clef_benchmark.py --annotations <annotations.json> --mode engine --output <engine.json>
python tools/evaluation/clef_benchmark.py --annotations <annotations.json> --mode product --output <product.json>
```

## 人工标注与对比工具

- `python tools/evaluation/clef_render/annotate.py --task-dir <任务目录> --output <annotation.json> --html <review.html>`：读取 `raw/notes-1.json` 的 `clefTimeline`（缺失时退回引擎 `clefs`），按系统/谱表预填 clef 位置、种类、大小、courtesy、角色和来源；`--html` 生成本地只读表格 + base64 裁剪图 + 可编辑 JSON 文本框，人工修改后下载 JSON。预填页 `reviewed=false`，必须人工复核，不能直接当作真值。
- `python tools/evaluation/clef_render/annotate.py --merge <a.json> <b.json> --output <merged.json>`：合并多页注解，保留每页 `reviewed` 和注解 `schemaVersion`，遇到重复页 ID 抛出 `ValueError`。
- 外部引擎/模型的预测可由调用方先写成页面 `externalPredictions`：`{"name": {"events": [{"staff": 1, "x": 115.0, "kind": "bass"}], "status": "pass", "meta": {"name": "name", "version": "..."}}}`，或提供按页面 ID 命名的 JSON 文件目录（`page["externalPredictions"]["name"]` 可为对象或路径）。
- `python tools/evaluation/clef_compare.py --annotations <annotation.json> --adapters audiveris,font-detector,product,external:name --output <report.json>`：在同一份人工注解上运行多个统一适配器，输出版本、耗时、召回、精确、种类、音高、NeedsReview、静默错误等报告。
- 两步流程：先完成 `reviewed=true` 的人工注解，再运行 `clef_compare.py` 或 `clef_benchmark.py`；两者的注解级入口会拒绝 `reviewed` 不是 `true` 的页并抛出 `ValueError`，未复核的预填结果不能作为验收数据。

## 初版样本池

初版候选池共 22 页，来自本机 `output/backend` 的真实任务；按字体与已观察到的困难形态分组，后续再补充人工谱号/音高真值。

- **Leland（12 页）**：`e2c55e…`、`97df25…`、`825783…`、`118b2948…`、`5ff067…`、`0cfb15…`、`48e621…`、`a0bbdc…`、`42ec1b…`、`93a56e…`、`3b94fc61…`、`95801135…`。
- **Bravura（10 页）**：`573796…`、`a00026…`、`27ba0e…`、`a03881…`、`a12d2d…`、`3267a905…`、`a9dd3969…`、`24b2ea52…`、`dfe3f1ba…`、`ede59bec…`。
- **覆盖目标**：行中换谱号（如 `93a56e…`、`3267a905…`）、行中小号谱号、courtesy clef、多谱表/多系统、Leland 与 Bravura 字形；`3267a905…` 是当前已确认的回归样本（measure 3 和 measure 8 各有一处漏认高音谱号）。
- **缺口**：尚无真实 Primus 谱面可加入；Opus/Sibelius 样本只在历史记录中出现，仍需纳入人工标注。

## 初始对比：Audiveris 与三字体字形检测器

在一次 3 页真实任务（`3267a905…`、`5737968…`、`93a56e98…`）的离线实验中，以引擎谱号加两处已确认漏认为 38 个参考谱号，再用 Audiveris 自带 Bravura/Leland/Primus 字体渲染 treble/bass 字形、去谱线多尺度匹配并按位置 NMS：

- **三字体合并、阈值 0.60**：参考谱号召回 38/38；另外检出 9 个不在引擎结果中、经放大裁剪核对确认为真实印刷谱号的额外谱号簇；未发现非谱号误报。
- **Audiveris 单引擎**：只包含 38 个参考谱号中的 36 个（漏掉 3267a9 的 x=603 与 x=1690 两个行中小号高音谱号），也不包含上述 9 个额外真实谱号；按完整 47 个真实谱号折算召回 36/47。
- **单字体在阈值 0.60**：Bravura 33/38，Leland 38/38，Primus 38/38；因此检测器必须三字体合并，不能只用当前页声明的字体或 Bravura。
- **尺度与阈值**：普通谱号最佳尺度约 0.93–1.01，小号谱号约 0.69–0.73；0.60 仍保持 38/38，0.50 在 93a56e98 出现非谱号误报，故采用 0.60。完整 99 个模板组合（3 字体×3 谱号类型×11 尺度）约 10–12 秒/页；当前实现只做 treble/bass 与 8 个尺度。
- **限制**：这只是 3 页初版对比，不是 20–30 页人工真值验收；额外谱号的人工核对依据是放大 ASCII 图，C 谱号、八度谱号和 Primus 真实谱面尚未在真实任务中验证。

## 2026-12-18 三页 reviewed=true 冒烟

输入为 `output/c24-smoke/merged-annotations-reviewed.json`（`schemaVersion=1`），由 `clef_render/annotate.py` 逐页预填后合并；三页均设为 `reviewed=true`，复核只确认预填谱号、没有增删改任何谱号，三页 `notes` 均为空（0 个音高真值），因此所有适配器的 `pitchAccuracy` 都是 `null`。JSON 核对实际共 **44 个谱号**（页面 `3267a905…` 14 个、`5737968f…` 20 个、`93a56e98…` 10 个；字体分别为 Bravura、Bravura、Leland）。报告见 `output/c24-smoke/report-reviewed.json`，汇总见 `output/c24-smoke/summary-reviewed.json`。

| 适配器 | recall | precision | kindAccuracy | needsReviewRate | silentErrorRate |
| --- | --- | --- | --- | --- | --- |
| audiveris 5.11.0 | 0.8182 (36/44) | 1.0000 | 1.0000 | 0.0000 | 0.6667 |
| font-detector v1 | 1.0000 (44/44) | 0.9362 (44/47) | 1.0000 | 0.0000 | 0.0000 |
| product | 1.0000 (44/44) | 1.0000 | 1.0000 | 0.6667 | 0.0000 |

- **audiveris**：漏 8 个行中谱号，`3267a905…` 匹配 12/14（漏 2，silentClefError=true）、`5737968f…` 匹配 14/20（漏 6，silentClefError=true）、`93a56e98…` 10/10；按形态 system_start 29/29、inline 6/14、courtesy 1/1。
- **font-detector**：44 个参考谱号全部匹配，但 `5737968f…` 多 2 个、`93a56e98…` 多 1 个误报，合计预测 47 个，precision 44/47=0.9362；三页 silentClefError 均为 false。
- **product**：三页全部匹配（inline 14/14）；`clefReview.status` 在 `3267a905…`、`5737968f…` 为 `needs_review`，在 `93a56e98…` 为 `pass`，所以 needsReviewRate=2/3=0.6667，silentErrorRate=0。
- 与预填版 `report.json` 对比，`merged-annotations-reviewed.json` 的谱号内容逐字段相同（added=0、removed=0、fieldChanges=0、identicalFieldForField=true），只有三页的 `reviewed` 从 false 改为 true、`notes` 仍全空；报告指标除 meanPageElapsedMs 外没有变化。

**证据边界**：人工复核只确认了预填谱号，未新增、删除或修改谱号，因此 product 的 recall/precision/kindAccuracy=1.0 只说明产品输出与这份预填确认一致，**不是独立纠错证据**，也不是完整真值准确率；audiveris/font-detector 的漏检与误报同样只相对于这份确认集。这只是 3 页 smoke，**不是 C2.4 验收**；C2.4 固定使用现有 Audiveris 5.11.0，不等待升级版 Audiveris、其他 OMR 引擎或训练模型，这些外部候选只作为后续可选扩展；保留未完成是因为正式 20–30 页人工真值（尤其 `notes` 音高真值）尚未完成。

## 初版选型结论

当前 C2.4 固定使用现有 Audiveris 5.11.0（与 `font-detector`、`product` 对照），不等待升级版 Audiveris、其他 OMR 引擎或训练模型；这些外部候选只作为后续可选扩展。在当前离线环境可实际运行的候选中，只有 Audiveris 5.11.0 和项目内 `clef/scan.py`（OpenCV 模板扫描）具备可复现输入；没有可直接验证的升级版 Audiveris、其他 OMR 引擎或已授权离线谱号模型。因此本轮采取以下路线：

1. **不引入新引擎依赖，不训练正式检测模型。** 先以 Audiveris + 独立视觉补检 + `ClefTimeline` + 唯一 `PitchResolver` + NeedsReview 门禁收敛本类静默错误。
2. **保留升级/替换评估入口。** 升级版 Audiveris、其他 OMR/符号检测器候选和自训轻量检测器只作为后续可选扩展，不阻塞当前 C2.4；若后续纳入，再在完整人工真值集上对比，并记录模型体积、CPU 耗时、离线运行方式和许可证。
3. **当前已知基线**：任务 `3267a905a63c4771aefcee0403251e60` 在 engine-only 下漏掉两处行中高音谱号（measure 3 与 measure 8）；当前扫描器恢复这两个候选，因分数 0.663/0.694 低于 0.70 且未配置模型确认，页面进入 NeedsReview 并跳过 18 个受影响音符，不再生成错简谱。该结果证明补检能改善召回和静默错误，不代表整页人工真值准确率。

没有完成的工作（不计入已通过）：

- 初版样本池 22 页（目标 20–30 页正式人工真值）的完整人工谱号事件和音高真值尚未填写，尤其缺少 `notes` 音高真值；因此还没有正式召回率、精确率和音高正确率。
- 升级版 Audiveris、其他 OMR 引擎和专用检测器仅作为后续可选扩展，不阻塞当前 C2.4；若后续采用，再补充离线对比、模型体积/耗时和许可证记录。
- Primus 真实样本和 Opus/Sibelius 人工标注尚缺。

## 数据与隐私计划

- 优先使用已有真实任务，每页独立填写注解；训练集、验收集和回归集按作品/页面隔离，不能对同页增强样本做随机拆分。
- 原始谱面、任务目录和真实用户上传只留在本地；未经授权不把扫描图或人工裁剪图提交仓库。
- 合成样本使用仓库已有字体和可再分发资源，记录字体来源与许可证；外部模型/数据集同样记录版本、许可证和离线依赖。
- 首版标注优先覆盖行中/小号/courtesy clef 和字体差异；每页记录标注者、日期、是否人工确认，未确认条目不得混入验收集。

## 局限

- 注解格式中的 `notes` 真值为可选；没有它时音高正确率返回 `null`，不能用谱号事件指标替代音高准确率。
- 评估脚本按谱号和位置匹配，不直接评价音高重算的一致性；需要结合 `PitchResolver` 单元测试和真实流水线验收。
- 初版样本池来自本机历史任务，页面可用性取决于本机 `output/backend` 和 `samples`；CI 不依赖这些真实样本。
