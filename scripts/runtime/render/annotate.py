"""Annotate an unchanged source page using same-object Audiveris anchors."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import sys
from typing import Any, cast
import zipfile

import numpy as np
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

_runtime_root = Path(__file__).resolve().parent.parent
if str(_runtime_root) not in sys.path:
    sys.path.insert(0, str(_runtime_root))

from job_progress import report as report_progress
from recognition.pdf_geometry import geometry_for
from recognition.pitch_validation import musicxml_pitches, validate_pitches
from recognition.recognition_validation import blocking_unsupported, drop_heads, record_unrecognized
from render.drawing import draw_pdf_labels, page_operations, save_json, svg_preview, web_glyphs
from render.labels import (
    label_geometry,
    label_sizes_from,
    merge_manual_notes,
    validate_style,
)
from render.layout import (
    chord_font_scale,
    layout,
    layout_candidates,
)

__all__ = [
    "layout",
    "label_sizes_from",
    "draw_pdf_labels",
    "merge_manual_notes",
    "validate_style",
    "label_geometry",
    "layout_candidates",
    "chord_font_scale",
    "web_glyphs",
    "svg_preview",
    "page_operations",
    "save_json",
    "main",
]

# 命令行入口：读取识别结果、C# 标注和原图，先校验，再布局、写 PDF、出预览。
# 所有路径都由 C# 侧传进来，这里不猜默认位置（字体除外）。
def main():
    # 参数全部由 C# 侧显式传入，脚本本身不读配置、不猜路径。
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, required=True)
    # --omr 与 --mask 二选一：都是提供“哪些地方有墨迹”的遮罩来源。
    masks = parser.add_mutually_exclusive_group(required=True)
    masks.add_argument("--omr", type=Path)
    masks.add_argument("--mask", type=Path)
    # --mxl 是引擎导出的 MusicXML，用来核对音高。
    parser.add_argument("--mxl", type=Path, required=True)
    # --notes 是识别结果 JSON：每个符头的音高、坐标和所属谱表。
    parser.add_argument("--notes", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    # 字体默认用 Windows 的 Segoe UI Symbol，里面含 ♯/♭ 等音乐符号。
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/seguisym.ttf"))
    # --pdf-source 是原始 PDF；不传就说明输入是单张图片。
    parser.add_argument("--pdf-source",type=Path)
    # --labels 是 C# 领域层算好的简谱标注，Python 不再自己算音高。
    parser.add_argument("--labels",type=Path, help="Authoritative labels from the C# domain; no Python pitch conversion")
    # --removed 是区域重识别替换掉的旧 raw 符头编号；渲染时跳过它们。
    parser.add_argument("--removed",type=Path, help="Raw head IDs replaced by region recognition")
    # --style 是修订级样式（颜色、字号），由用户在校对界面选择。
    parser.add_argument("--style", type=Path, help="Revision annotation color and font size in PDF points")
    parser.add_argument("--preprocessing", type=Path)
    # 300 是识别图默认 DPI，与 pdf_geometry 的默认值保持一致。
    parser.add_argument("--dpi", type=float, default=300)
    args = parser.parse_args()
    report_progress(5, "prepare")
    # 这个入口只接受单页 JPG/PNG；多页 PDF 由上层先拆页。
    if args.image.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        raise ValueError("P0 input is restricted to single-page JPG / PNG scans")
    args.output.mkdir(parents=True, exist_ok=True)
    image = Image.open(args.image).convert("RGB")
    # 读识别结果；后面所有坐标都以这张识别图为坐标系。
    data = json.loads(args.notes.read_text(encoding="utf-8"))
    # 未挂接/单线谱符头允许缺失并转成黄色警告；音高不确定的结构仍然拒绝。
    blocking = blocking_unsupported(data.get("unsupported"))
    if blocking:
        raise ValueError(f"Unsupported OMR structures: {blocking}")
    # 图片尺寸和页号必须与识别记录一致，否则所有坐标都会错位。
    if image.size != (data["width"], data["height"]) or data["sheet"] != 1:
        raise ValueError("This PoC only supports a single unscaled image and identical engine dimensions")
    # 有引擎导出的二值遮罩就直接用；没有就从 OMR 压缩包里取。
    if args.mask:
        binary = Image.open(args.mask).convert('L')
    else:
        with zipfile.ZipFile(args.omr) as archive:
            binary = Image.open(io.BytesIO(archive.read("sheet#1/BINARY.png"))).convert("L")
    # 遮罩尺寸必须和识别图一致，否则遮罩整体偏移。
    if binary.size != image.size:
        raise ValueError("Binary geometry does not match source")
    # 灰度小于 128 视为墨迹，得到“哪里不能放标注”的遮罩。
    mask = np.asarray(binary) < 128
    # 再把原图本身的深色笔迹也算进去，分割漏掉的符头同样不能被压住。
    # Include visible dark source ink too, rather than trusting segmentation alone.
    mask |= np.asarray(image.convert("L")) < 120
    # 注册字体给 reportlab，PDF 里写文字要用同一个字体名。
    pdfmetrics.registerFont(TTFont("PocFont", str(args.font)))
    notes: list[dict[str, Any]] = data["notes"]
    recognized_head_count = len(notes)
    # 部分识别允许少符头，但 id 必须唯一、数量不能超过符头总数。
    if len({n["interId"] for n in notes}) != len(notes) or len(notes) > data["headCount"]:
        raise ValueError("Duplicated note anchors or note count exceeds head count")
    record_unrecognized(data)
    assert all(0 <= n['bounds'][0] < image.width and 0 <= n['bounds'][1] < image.height for n in notes)
    # 统计识别出的音高，并与 MusicXML 对账，结果写进 metrics。
    pitches = Counter((n["step"], n["alter"], n["octave"], n["staffInPart"]) for n in notes)
    xml_pitches = musicxml_pitches(args.mxl)
    pitch_validation = validate_pitches(data, args.mxl, allow_missing_assigned=bool(data.get("unsupported")))
    missing_assigned = pitch_validation.get("missingAssignedHeadIds") or []
    if missing_assigned:
        drop_heads(data, missing_assigned)
        if not data["notes"]:
            raise ValueError("No notes remain after partial validation")
        notes = data["notes"]
        recognized_head_count = len(notes)
        record_unrecognized(data)
    # 读 C# 标注；没有 --labels 就走旧的固定 C 模式。
    labels = json.loads(args.labels.read_text(encoding="utf-8")) if args.labels else None
    # 区域重识别替换掉的旧符头编号；只有带 labels 时才允许出现。
    removed: set[int] = set()
    if args.removed:
        if labels is None:
            raise ValueError("--removed requires --labels")
        raw_removed = json.loads(args.removed.read_text(encoding="utf-8"))
        if not isinstance(raw_removed, list):
            raise ValueError("Removed head IDs must be a list")
        try:
            removed = {int(value) for value in raw_removed}
        except (TypeError, ValueError) as error:
            raise ValueError("Removed head IDs must be integers") from error
    # 标注必须覆盖每个保留的识别符头；额外条目只能是手工补录或区域重识别的负 id。
    manual_notes: list[dict[str, Any]] = []
    region_notes: list[dict[str, Any]] = []
    if labels is not None:
        notes, manual_notes, region_notes = merge_manual_notes(notes, labels, removed)
    # 合并后的手工/区域音符也必须落在图内。
    assert all(0 <= n['bounds'][0] < image.width and 0 <= n['bounds'][1] < image.height for n in notes)
    # PDF 输入时先算页面几何；图片输入没有 PDF 页，geometry 为 None。
    geometry = geometry_for(args.pdf_source,image.size,args.dpi) if args.pdf_source else None
    # factor 是“图片像素 → PDF 点”的比例；没有 PDF 时按 A4 宽 595.28 点。
    factor = geometry.sx if geometry else 595.2755905512 / image.width
    # 校验样式，传错直接把错误暴露给上层。
    style: dict[str, Any] = validate_style(json.loads(args.style.read_text(encoding="utf-8")) if args.style else {})
    # 指定了字号就换算成像素；没指定则用自适应字号。
    font_size = math.floor(style["fontSizePoints"] / factor + 0.5) if style["fontSizePoints"] is not None else None
    # 每个音单独的字号覆盖也要换算成像素。
    label_sizes = label_sizes_from(labels, factor)
    # 真正执行布局，得到每个音的位置、字号和状态。
    report_progress(25, "layout")
    annotations = cast(list[dict[str, Any]], layout(notes, mask, data["interline"], args.font, labels, font_size, label_sizes, style["color"], data.get('staves'), factor))
    report_progress(55, "layout-done")
    # PDF 输入还要算 PDF 坐标：符头锚点和文字基线，供导出后自检。
    if geometry:
        for note in annotations:
            x,y,w,h = note["bounds"]
            note["pdfAnchor"] = geometry.image_to_pdf(x+w/2,y+h/2)
            if note["status"] == "placed":
                lx,ly,_,_ = note["labelBounds"]
                bx,by = note["baselineOffset"]
                note["pdfTextBaseline"] = geometry.image_to_pdf(lx+bx,ly+by)
                # 坐标 JSON 是给前端和测试的权威结果，含布局方式、颜色和字体轮廓。
    save_json(args.output / "annotations.json", {"mode": "CSharp-domain" if labels is not None else "fixed-C", "reference": None if labels is not None else "C4", "color":style["color"], "coordinateSpace": "upright-CropBox-top-left-pixels" if geometry else "source-image-top-left-pixels", "width": image.width, "height": image.height, "pdfGeometry":geometry.as_dict() if geometry else None, "glyphs":web_glyphs(args.font,annotations), "annotations": annotations})
    report_progress(60, "draw")
    # PDF 输入：直接复制原 PDF 当底图，绝不重新栅格化。
    if geometry:
        # 可见宽高取裁剪框的物理尺寸。
        width,height = geometry.crop[2]-geometry.crop[0],geometry.crop[3]-geometry.crop[1]
        factor = geometry.sx
        shutil.copyfile(args.pdf_source,args.output / "original.pdf")
    else:
        # 595.2755905512 点 = A4 纸宽 210 毫米；高度按图片比例算。
        width = 595.2755905512  # 210 mm width; height follows image aspect ratio.
        factor = width / image.width
        height = image.height * factor
        # 用 reportlab 建一张空白 PDF，把原图铺满作为底图。
        original = canvas.Canvas(str(args.output / "original.pdf"), pagesize=(width, height), invariant=1)
        original.setTitle("Original scan - unchanged background")
        original.drawImage(str(args.image), 0, 0, width=width, height=height)
        original.showPage()
        original.save()
    # 新建一层透明的“贴纸”PDF，所有标注只画在这一层。
    overlay_bytes = io.BytesIO()
    overlay = canvas.Canvas(overlay_bytes, pagesize=(width, height), invariant=1)
    if geometry:
        # The raster's ceil-rounded height includes padding; use the physical CropBox height.
        draw_pdf_labels(overlay,annotations,geometry.sx,height,style["color"])
    else:
        draw_pdf_labels(overlay, annotations, factor, height,style["color"])
    overlay.showPage()
    overlay.save()
    # 把底图和贴纸合成：底图页在前，贴纸页按裁剪框偏移叠上去。
    report_progress(72, "compose")
    original_reader = PdfReader(args.output / "original.pdf")
    writer = PdfWriter()
    writer.add_page(original_reader.pages[0])
    # 记下原页的绘图指令，导出后要逐条比对。
    before_operations = list(page_operations(original_reader.pages[0]))
    overlay_page = PdfReader(io.BytesIO(overlay_bytes.getvalue())).pages[0]
    baseline_error = None
    # 从 PDF 里反读每个文字的实际基线，和预期坐标比对。
    if geometry:
        # PDF 的 Tm 指令里藏着文字位置；两边数量必须一致。
        written = [operands[4:6] for operands, operator in page_operations(overlay_page) if operator == b"Tm"]
        intended = [n["pdfTextBaseline"] for n in annotations if n["status"] == "placed"]
        assert len(written) == len(intended), "PDF text baseline count mismatch"
        # 误差要算上裁剪框偏移；0.001 点是肉眼看不出的精度。
        baseline_error = max(abs(float(actual[axis])+geometry.crop[axis]-expected[axis])
                             for actual,expected in zip(written,intended) for axis in (0,1))
        assert baseline_error < 0.001, "Actual PDF text baselines disagree with source coordinate mapping"
    if geometry:
        # 贴纸按裁剪框偏移平移后叠加，坐标才对得上。
        writer.pages[0].merge_transformed_page(overlay_page,(1,0,0,1,geometry.crop[0],geometry.crop[1]))
    else:
        writer.pages[0].merge_page(overlay_page)
    # 写出最终带标注的 PDF。
    with (args.output / "annotated.pdf").open("wb") as stream:
        writer.write(stream)
    exported = PdfReader(args.output / "annotated.pdf")
    # 导出后自检：原图二进制流必须原样保留，说明底图没被重画。
    source_images = [hashlib.sha256(o.get_object().get_data()).hexdigest() for o in cast(Any, original_reader.pages[0]["/Resources"]).get("/XObject", {}).values()]
    output_images = [hashlib.sha256(o.get_object().get_data()).hexdigest() for o in cast(Any, exported.pages[0]["/Resources"]).get("/XObject", {}).values()]
    assert source_images == output_images, "Source background changed during overlay"
    # 原谱绘图指令必须一条不少、顺序不变。
    after_operations = page_operations(exported.pages[0])
    assert after_operations[1:1+len(before_operations)] == before_operations, "Original PDF drawing operations changed"
    # 导出后的页面几何必须和原来完全一致。
    if geometry:
        assert geometry_for(args.output / "annotated.pdf",image.size,args.dpi) == geometry, "PDF page geometry changed"
    report_progress(88, "verify")
    # 生成浏览器预览 HTML。
    (args.output / "preview.html").write_text(svg_preview(args.image, args.font, annotations, image.width, image.height,style["color"]), encoding="utf-8")
    # Helpful local inspection of anchor registration; not an accuracy score.
    # 另外画一张带符头框的调试图 anchors.png，肉眼检查识别位置。
    debug = image.copy()
    draw = ImageDraw.Draw(debug)
    for item in annotations:
        x, y, w, h = item["bounds"]
        draw.rectangle((x, y, x+w, y+h), outline="#e56b12", width=1)
    debug.save(args.output / "anchors.png")
    # 识别阶段的 manifest 记录了引擎版本、适配器修订和耗时；原样带进 metrics，支持排查时能对上工具链。
    manifest_path = args.notes.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    # metrics.json 是这次标注的“体检报告”：源文件哈希、符头数、音高对账、
    # 放置成功/需人工/隐藏的数量，以及字号范围和坐标换算参数。
    # limitations 写清本次产物不能保证什么，避免被当成人工真值。
    metrics = {"sourceSha256": hashlib.sha256(args.image.read_bytes()).hexdigest(),
               "inputKind": "original-PDF" if geometry else "single-scan-image", "annotationColor":style["color"], "annotationStyle":style, "headCount": recognized_head_count,
               "manualNoteCount": len(manual_notes), "regionNoteCount": len(region_notes),
               "removedHeadCount": len(removed), "annotatedHeadCount": len(notes),
               "musicXmlPitchCount": sum(xml_pitches.values()), "pitchMultisetMatches": pitches == xml_pitches, "pitchAnchorMatches": True,
               "pitchValidation": pitch_validation, "octaveRepair": data.get("octaveRepair"),
               # placed/manual/hidden 三个计数让前端知道有多少音要人工校对。
               "placed": sum(n["status"] == "placed" for n in annotations),
               "manualPlacementRequired": sum(n["status"] == "needs-manual-placement" for n in annotations),
               "layoutPolicy": "below-first-v1",
               "fallbackPlaced": sum(n['placementDirection'] == 'fallback' for n in annotations),
               "placementDirections": dict(Counter(n['placementDirection'] for n in annotations)),
               "hidden":sum(n["status"] == "hidden" for n in annotations),
               # 自检结果也写进 metrics：底图未变、原谱指令保留、基线误差。
               "sameBackgroundStream": source_images == output_images,
               "originalDrawingOperationsPreserved":True,
               "originalDrawingOperationCount":len(before_operations),
               "maxPdfTextBaselineErrorPoints":baseline_error,
               "pdfSourceSha256":hashlib.sha256(args.pdf_source.read_bytes()).hexdigest() if geometry else None,
               "fontSizePixels": annotations[0]["fontSize"],
               "fontSizePoints": annotations[0]["fontSize"] * factor,
               "fontSizingPolicy": "adaptive-readability-v3" if style['fontSizePoints'] is None else "fixed",
               "fontSizeRangePoints": [min(n['fontSize'] for n in annotations)*factor, max(n['fontSize'] for n in annotations)*factor],
               "coordinateTransform": geometry.as_dict() if geometry else {"pdfPointsPerSourcePixel": factor, "pdfHeightPoints": height, "pdfRotation": 0, "crop": None},
               "unsupported": data["unsupported"], "engineWarnings":data.get("warnings",[]), "fullPageRecognitionAccuracy": None,
               "toolchain": {"engine": manifest.get("engine"), "adapterRevision": manifest.get("adapterRevision"), "preprocessing": manifest.get("preprocessing"), "musicFamily": manifest.get("musicFamily", "Bravura"), "musicFamilyRequested": manifest.get("musicFamilyRequested", "bravura"), "recognitionElapsedSeconds": manifest.get("elapsedSeconds")},
               "limitations": ["PDF supports single page, orthogonal metadata rotation, contained CropBox and UserUnit=1 only", "No human full-page ground truth", "OMR grade is not a correctness probability", "Octave recovery requires recognized numerals and dashed-line evidence", "Unresolved rhythm heads retain engine pitch and require human review"]}
    # 有预处理记录就原样附进 metrics，便于解释图片差异。
    metrics["preprocessing"] = json.loads(args.preprocessing.read_text(encoding="utf-8")) if args.preprocessing else {"mode": "none", "geometryChanged": False}
    report_progress(94, "metrics")
    save_json(args.output / "metrics.json", metrics)
    report_progress(95, "metrics-done")
    # 打到标准输出的 JSON 会被 C# 侧解析，用来更新任务状态。
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


# 只有直接运行脚本时才执行；被别的模块 import 时不会跑。
if __name__ == "__main__":
    main()
