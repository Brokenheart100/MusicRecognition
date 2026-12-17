# 谱号识别基准与选型

日期：2026-12-16
状态：框架与初版样本池已建立；完整人工真值标注、升级版/其他引擎对比和专用检测器训练尚未执行。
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

- `python tools/evaluation/clef_annotate.py --task-dir <任务目录> --output <annotation.json> --html <review.html>`：读取 `raw/notes-1.json` 的 `clefTimeline`（缺失时退回引擎 `clefs`），按系统/谱表预填 clef 位置、种类、大小、courtesy、角色和来源；`--html` 生成本地只读表格 + base64 裁剪图 + 可编辑 JSON 文本框，人工修改后下载 JSON。预填页 `reviewed=false`，必须人工复核，不能直接当作真值。
- 外部引擎/模型的预测可由调用方先写成页面 `externalPredictions`：`{"name": {"events": [{"staff": 1, "x": 115.0, "kind": "bass"}], "status": "pass", "meta": {"name": "name", "version": "..."}}}`，或提供按页面 ID 命名的 JSON 文件目录（`page["externalPredictions"]["name"]` 可为对象或路径）。
- `python tools/evaluation/clef_compare.py --annotations <annotation.json> --adapters audiveris,font-detector,product,external:name --output <report.json>`：在同一份人工注解上运行多个统一适配器，输出版本、耗时、召回、精确、种类、音高、NeedsReview、静默错误等报告。
- 两步流程：先完成 `reviewed=true` 的人工注解，再运行 `clef_compare.py`；未复核的预填结果不能作为验收数据。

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

## 初版选型结论

在当前离线环境可实际运行的候选中，只有 Audiveris 5.11.0 和项目内 `clef_scan.py`（OpenCV 模板扫描）具备可复现输入；没有可直接验证的升级版 Audiveris、其他 OMR 引擎或已授权离线谱号模型。因此本轮采取以下路线：

1. **不引入新引擎依赖，不训练正式检测模型。** 先以 Audiveris + 独立视觉补检 + `ClefTimeline` + 唯一 `PitchResolver` + NeedsReview 门禁收敛本类静默错误。
2. **保留升级/替换评估入口。** 后续在完整人工真值集上对比升级 Audiveris、其他 OMR/符号检测器候选和自训轻量检测器；实验还需记录模型体积、CPU 耗时、离线运行方式和许可证。
3. **当前已知基线**：任务 `3267a905a63c4771aefcee0403251e60` 在 engine-only 下漏掉两处行中高音谱号（measure 3 与 measure 8）；当前扫描器恢复这两个候选，因分数 0.663/0.694 低于 0.70 且未配置模型确认，页面进入 NeedsReview 并跳过 18 个受影响音符，不再生成错简谱。该结果证明补检能改善召回和静默错误，不代表整页人工真值准确率。

没有完成的工作（不计入已通过）：

- 22 页的完整人工谱号事件和音高真值尚未填写，因此还没有 22 页正式召回率、精确率和音高正确率。
- 升级版/其他引擎和专用检测器的离线对比尚未执行；在获得可运行候选和许可证确认后再补。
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
