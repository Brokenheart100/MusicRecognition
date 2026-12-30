"""渲染操作：调用 annotate.py 生成指定修订目录并原子发布。"""
import json
import sys
import uuid

from operations.common import PipelineError, prepare_request, run, validate
from job_progress import report as report_progress


def render(args):
    raw, source = prepare_request(args)
    # 渲染模式：必须有修订号（version）、C# 算好的简谱标注（label）和字体。
    # 缺任何一项都无法保证画出来的数字可信，直接报错。
    if not args.version or not args.labels or not args.font:
        raise PipelineError("invalid-render-request", "Version, labels and font are required")
    # 先确认原始识别结果仍完整，避免在坏数据上叠标注。
    validate(raw)
    report_progress(2, "validate")
    # 每个修订号一个目录；已存在说明渲染过，直接跳过。
    target = args.job / "revisions" / str(args.version)
    if target.exists():
        report_progress(99, "reuse")
        return
    else:
        target.parent.mkdir(exist_ok=True)
        # 先渲染到临时目录，成功后再改名为正式修订目录。
        attempt = args.job / ("render-" + uuid.uuid4().hex)
        # 调 annotate.py：输入原图、识别结果、标注和字体，输出到临时目录。
        command = [sys.executable,args.root / "scripts" / "runtime" / "render" / "annotate.py","--image",raw / "recognition.png",
                   "--mxl",raw / "score.mxl","--notes",raw / "notes-1.json","--output",attempt,"--labels",args.labels,"--font",args.font]
        # 优先用引擎导出的二值遮罩找留白；没有遮罩就从 OMR 包里取。
        command += ['--mask', raw / 'binary.png'] if (raw / 'binary.png').exists() else ['--omr', raw / 'score.omr']
        # 样式文件（颜色、字号）由 C# 传进来。
        if args.style: command += ["--style", args.style]
        # 区域重识别替换掉的旧符头编号，交给标注脚本跳过。
        if args.removed: command += ["--removed", args.removed]
        # 预处理记录用于在指标里说明图片是否处理过。
        if (raw / "preprocessing.json").exists(): command += ["--preprocessing", raw / "preprocessing.json"]
        # PDF 输入还要把原始 PDF 和栅格 DPI 传给标注脚本，坐标换算才准。
        if args.extension == ".pdf":
            geometry = json.loads((raw / "pdf-geometry.json").read_text())
            command += ["--pdf-source",source,"--dpi",str(geometry["rasterDpi"])]
        # 真正执行标注脚本；失败会抛异常并写 error.json。
        # annotate.py 会先输出 5%–95% 的细阶段进度，这里补上发布收尾。
        report_progress(4, "layout")
        run(command)
        report_progress(97, "publish")
        # P0 preview assumes fixed C. P1 exposes only neutral JSON/PDF artifacts via API.
        # P1 不把 P0 诊断预览当正式产物，删掉以免误导前端。
        (attempt / "preview.html").unlink(missing_ok=True)
        # 成功后才发布为 revisions/<修订号> 目录。
        attempt.rename(target)
        report_progress(99, "complete")
