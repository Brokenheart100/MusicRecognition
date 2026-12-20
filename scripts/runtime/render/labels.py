"""Label geometry, style validation and per-note sizing helpers."""
from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

from PIL import ImageFont
from reportlab.pdfbase import pdfmetrics

# 算一个简谱数字长什么样、占多大地方：数字、升降号前缀、八度点，
# 以及该字号下的像素宽高和基线偏移；布局时按这个矩形避让。
# label 是 C# 给的标注；为 None 时按音名临时换算（固定 C 的旧模式）。
def label_geometry(note: dict[str, Any], font_path: Path, size: int, label: dict[str, Any] | None = None) -> dict[str, Any]:
    # 有标注就用 C# 算好的 1~7；否则用音名序号（C=1、D=2…）临时顶替。
    degree = str(label["degree"]) if label else str("CDEFGAB".index(note["step"]) + 1)
    alter = label["alteration"] if label else note["alter"]
    # 升降超过 ±4 或数字不是单个 1~7，简谱没有这种写法，直接报错。
    if alter not in range(-4, 5) or degree not in "1234567" or len(degree) != 1:
        raise ValueError(f"Unsupported alteration: {alter}")
    # 把升降数换成前缀：-2→♭♭、-1→♭、0→空、1→♯、2→♯♯。
    prefix = "♭" * -alter if alter < 0 else "♯" * alter
    text = prefix + degree
    font = ImageFont.truetype(str(font_path), size)
    # 测量文字包围盒；anchor="ls" 表示以基线左端为原点。
    x0, y0, x1, y1 = font.getbbox(text, anchor="ls")
    # 文字前进宽度用 PDF 字体量一遍，保证 PDF 与图片排版一致。
    advance = pdfmetrics.stringWidth(text, "PocFont", size)
    # 八度点画在数字正上方/正下方，x 取前缀加数字宽度的一半。
    dot_x = (pdfmetrics.stringWidth(prefix, "PocFont", size)
             + pdfmetrics.stringWidth(degree, "PocFont", size) / 2)
    # C# 直接给点数；旧模式用“八度 - 4”，第 4 八度不加点。
    shift = label["octaveDots"] if label else note["octave"] - 4
    # 最多 10 个八度点；再多说明数据异常。
    if not -10 <= shift <= 10:
        raise ValueError("Unsupported octave dots")
    # 14 像素是设计基准字号；点的大小和间距都按字号等比缩放。
    dot_scale = size / 14
    radius, gap = 1.15 * dot_scale, 3.5 * dot_scale
    dots = []
    # 高八度点画在基线之上，低八度点画在字底之下，逐点拉开间距。
    for i in range(abs(shift)):
        y = y0 - 3*dot_scale - i * gap if shift > 0 else y1 + 3*dot_scale + i * gap
        dots.append((dot_x, y, radius))
    # 以文字和八度点合起来的范围作为标注外框。
    left, top, right, bottom = min(0, x0), y0, max(advance, x1), y1
    for x, y, r in dots:
        left, top = min(left, x-r), min(top, y-r)
        right, bottom = max(right, x+r), max(bottom, y+r)
    # 四周留 1.5 像素余量，防止抗锯齿把标注边缘擦掉。
    # Pixel hinting / PDF antialiasing allowance is part of every reserved rectangle.
    pad = 1.5
    # 返回文字、尺寸、基线偏移和每个点的相对坐标，供布局和绘制使用。
    return {"text": text, "degree": degree, "alteration": alter, "octaveDots": shift, "fontSize": size,
            "width": right-left+2*pad, "height": bottom-top+2*pad,
            "baselineOffset": [-left+pad, -top+pad],
            "dots": [[x-left+pad, y-top+pad, r] for x, y, r in dots]}


# 校验修订级样式（revision style）：字号 3~16 点、颜色必须是 6 位十六进制。
# 传错直接报错，不静默回退，避免前端看到的效果和预期不符。
def validate_style(style: dict[str, Any]) -> dict[str, Any]:
    size, color = style.get("fontSizePoints"), style.get("color", "#000000")
    # 3~16 点是能看清又不至于盖住谱面的经验范围。
    if size is not None and (isinstance(size, bool) or not isinstance(size, (int, float)) or not math.isfinite(size) or not 3 <= size <= 16):
        raise ValueError("Font size must be between 3 and 16 PDF points")
    # 只接受 #RRGGBB，避免颜色名导致 PDF 与预览不一致。
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Color must be a six-digit hex color")
    return {"fontSizePoints": size, "color": color.upper()}


# 手工补录的音符只存在于 labels 里；把它们合成为与识别结果同形的 note，
# 这样布局、简谱预览和 PDF 叠层都能按同一条路径处理。
def merge_manual_notes(notes: list[dict[str, Any]], labels: dict[str, Any],
                       removed: set[int] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return recognized notes (minus removed heads) plus manual and region notes."""
    removed_ids = set(removed or ())
    kept = [note for note in notes if note["interId"] not in removed_ids]
    recognized = {str(note["interId"]) for note in kept}
    missing = recognized - set(labels)
    if missing:
        raise ValueError("Labels must cover every recognized head")
    manual: list[dict[str, Any]] = []
    region: list[dict[str, Any]] = []
    for key, label in labels.items():
        if key in recognized:
            continue
        is_region = bool(label.get("region"))
        is_manual = bool(label.get("manual"))
        if not (is_manual or is_region):
            raise ValueError("Extra labels are only allowed for manual notes unless marked manual or region")
        try:
            inter_id = int(key)
        except (TypeError, ValueError) as error:
            raise ValueError("Manual and region note IDs must be negative integers") from error
        if inter_id >= 0:
            raise ValueError("Manual and region note IDs must be negative integers")
        bounds = label.get("bounds")
        if (not isinstance(bounds, list) or len(bounds) != 4
                or not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in bounds)
                or bounds[2] <= 0 or bounds[3] <= 0):
            raise ValueError("Extra note bounds must be four finite numbers with positive width and height")
        pitch = label.get("pitch") or {}
        try:
            step, alter, octave = pitch["step"], pitch["alter"], pitch["octave"]
        except (KeyError, TypeError) as error:
            raise ValueError("Extra note pitch is incomplete") from error
        if step not in "CDEFGAB" or isinstance(alter, bool) or not isinstance(alter, int) or not -2 <= alter <= 2 or isinstance(octave, bool) or not isinstance(octave, int) or not 0 <= octave <= 9:
            raise ValueError("Extra note pitch is invalid")
        note = {
            "interId": inter_id, "bounds": bounds,
            "chordId": label.get("chordId") if is_region else None,
            "staff": label.get("staff", 1), "system": label.get("system", 1),
            "measure": label.get("measure", 1), "part": label.get("part", 1),
            "voice": label.get("voice", 1), "step": step, "alter": alter,
            "octave": octave, "staffInPart": label.get("staffInPart", 0) if is_region else 0,
            "manual": is_manual, "region": is_region,
        }
        (region if is_region else manual).append(note)
    return kept + manual + region, manual, region

# 把 C# 给每个音的“字号（PDF 点）”换算成图片像素；
# 非法或缺失的值不采用，回退到页面默认样式。
def label_sizes_from(labels, factor):
    """Map per-note PDF point overrides to raster pixels; invalid values fall back to the page style."""
    sizes = {}
    for key, value in (labels or {}).items():
        style = (value or {}).get("style") or {}
        points = style.get("fontSizePoints")
        # 显式写了 fontSizePoints: null，表示这个音用自适应字号。
        if 'fontSizePoints' in style and points is None:
            sizes[int(key)] = None
        # 只接受 3~16 点的有限数字，其余忽略。
        if isinstance(points, (int, float)) and not isinstance(points, bool) and math.isfinite(points) and 3 <= points <= 16:
            sizes[int(key)] = math.floor(points / factor + 0.5)
    return sizes
