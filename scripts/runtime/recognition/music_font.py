"""按 PDF 内嵌字体或谱面图像选择 Audiveris 的音乐字体族。

Audiveris 用字体字形模板识别符头。Sincerely 等 MuseScore/Leland 谱面的全音符
会被 Bravura 模板漏掉，而 Opus/Sibelius 等谱面恰好相反，因此识别前先选字体。
支持 Bravura、Leland、Primus；图像分类先看整音符模板，证据不足时再用高音谱号
模板复核。仍不确定时保持 Bravura，人工可以通过选项显式指定。
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

try:
    import cv2 as _cv2
    import numpy as _np
except ImportError:  # 本机依赖未安装时仍允许走默认字体；预处理阶段会另行报错。
    _cv2 = None
    _np = None
cv2: Any = _cv2
np: Any = _np

from PIL import Image, ImageDraw, ImageFont


SUPPORTED_FAMILIES = ("Bravura", "Leland", "Primus")
FAMILY_SETTINGS = ("auto", "bravura", "leland", "primus")
AUDIVERIS_MUSIC_FAMILY_QNAME = "org.audiveris.omr.ui.symbol.MusicFont.defaultMusicFamily"
FONT_FILES = {"Bravura": "Bravura.otf", "Leland": "Leland.otf", "Primus": "Primus.ttf"}
# Bravura/Leland 使用 SMuFL 码位；Primus 沿用 Audiveris PrimusSymbols 里的旧码位。
WHOLE_NOTE_CODE = 0xE0A2
TREBLE_CLEF_CODE = 0xE050
WHOLE_NOTE_CODES = {"Bravura": WHOLE_NOTE_CODE, "Leland": WHOLE_NOTE_CODE, "Primus": 0xF0AF}
TREBLE_CLEF_CODES = {"Bravura": TREBLE_CLEF_CODE, "Leland": TREBLE_CLEF_CODE, "Primus": 0xF021}
# 每行谱线的间距约为一个 interline，字形模板按 4 个 interline 的字号渲染。
WHOLE_NOTE_TEMPLATE_EM = 4.0
WHOLE_NOTE_SCALES = (0.90, 0.95, 1.00, 1.05, 1.10)
WHOLE_NOTE_MIN_PEAKS = 10
WHOLE_NOTE_PEAK_THRESHOLD = 0.35
WHOLE_NOTE_MIN_CONFIDENCE = 0.62
WHOLE_NOTE_MIN_MARGIN = 0.03
# 高音谱号只在全音符证据不足时复核字体；单页通常只有少数几个谱号。
TREBLE_CLEF_SCALES = (0.90, 0.95, 1.00, 1.05, 1.10)
TREBLE_CLEF_MIN_PEAKS = 2
TREBLE_CLEF_TOP_PEAKS = 5
TREBLE_CLEF_PEAK_THRESHOLD = 0.35
TREBLE_CLEF_MIN_CONFIDENCE = 0.62
TREBLE_CLEF_MIN_MARGIN = 0.03
_INTERLINE_RANGE = (5.0, 40.0)


def normalize_setting(value):
    """把命令行或表单里的字体选择规范成 auto/bravura/leland/primus。"""
    setting = (value or "auto").strip().lower()
    if setting not in FAMILY_SETTINGS:
        raise ValueError(f"Unsupported music family setting: {value}")
    return setting


def family_for_setting(setting):
    """显式选择返回字号族名；auto 返回 None。"""
    setting = normalize_setting(setting)
    return {"bravura": "Bravura", "leland": "Leland", "primus": "Primus"}.get(setting)


def font_resource_path(audiveris_root, family):
    """Audiveris 发行包把字体放在 audiveris.jar 的 res/ 目录里。"""
    if family not in SUPPORTED_FAMILIES:
        raise ValueError(f"Unsupported music family: {family}")
    return Path(audiveris_root) / "app" / "audiveris.jar"


def _renderable_font_bytes(font_bytes):
    """Primus 只有 (3,0) symbol cmap；补一个 Unicode cmap，Pillow 才能渲染字形。"""
    try:
        from fontTools.ttLib import TTFont
        from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
        font = TTFont(io.BytesIO(font_bytes))
        if any(table.platformID == 3 and table.platEncID in (1, 10) for table in font["cmap"].tables):
            return font_bytes
        symbol = next((table for table in font["cmap"].tables
                       if table.platformID == 3 and table.platEncID == 0), None)
        if symbol is None:
            return font_bytes
        unicode_table = CmapSubtable.newSubtable(4)
        unicode_table.platformID = 3
        unicode_table.platEncID = 1
        unicode_table.language = 0
        unicode_table.cmap = dict(symbol.cmap)
        font["cmap"].tables.append(unicode_table)
        output = io.BytesIO()
        font.save(output)
        return output.getvalue()
    except Exception:
        return font_bytes


def load_font_bytes(audiveris_root):
    """读取支持字体族的字节内容；缺少某个资源时直接报错交给调用方回落。"""
    jar = font_resource_path(audiveris_root, SUPPORTED_FAMILIES[0])
    fonts = {}
    with zipfile.ZipFile(jar) as archive:
        names = set(archive.namelist())
        for family in SUPPORTED_FAMILIES:
            member = f"res/{FONT_FILES[family]}"
            if member not in names:
                raise FileNotFoundError(f"Audiveris font resource not found: {member}")
            data = archive.read(member)
            fonts[family] = _renderable_font_bytes(data) if family == "Primus" else data
    return fonts


def _render_glyph(font_bytes, codepoint, pixel_size):
    font = ImageFont.truetype(io.BytesIO(font_bytes), int(pixel_size))
    box = font.getbbox(chr(codepoint))
    width = int(box[2] - box[0])
    height = int(box[3] - box[1])
    if width <= 0 or height <= 0:
        raise ValueError(f"Font glyph U+{codepoint:04X} has no outline")
    image = Image.new("L", (width + 4, height + 4), 255)
    ImageDraw.Draw(image).text((2 - box[0], 2 - box[1]), chr(codepoint), font=font, fill=0)
    return np.asarray(image)


def _detect_interline(gray):
    """用贯穿页面的长横线找谱线，返回相邻谱线的中位间距。"""
    ink = (gray < 160).astype(np.uint8)
    height, width = gray.shape
    horizontal = cv2.morphologyEx(
        ink,
        cv2.MORPH_OPEN,
        np.ones((1, max(20, int(width * 0.15))), np.uint8),
    )
    rows = np.where(horizontal.sum(axis=1) > width * 0.1)[0]
    groups = []
    for y in rows:
        if groups and y - groups[-1][-1] <= 1:
            groups[-1].append(int(y))
        else:
            groups.append([int(y)])
    centers = [sum(group) / len(group) for group in groups]
    differences = np.diff(centers)
    candidates = [float(d) for d in differences if _INTERLINE_RANGE[0] <= d <= _INTERLINE_RANGE[1]]
    return float(np.median(candidates)) if candidates else 0.0


def _remove_staff_lines(gray, interline):
    ink = (gray < 160).astype(np.uint8)
    kernel = max(3 * int(round(interline)), 21)
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, kernel), np.uint8))
    horizontal = cv2.dilate(horizontal, np.ones((3, 1), np.uint8))
    cleaned = ink & (1 - horizontal)
    return (255 - cleaned * 255).astype(np.uint8)


def _top_peaks(result, shape, limit, threshold):
    ys, xs = np.where(result >= threshold)
    values = result[ys, xs]
    order = np.argsort(-values)
    height, width = shape
    peaks = []
    for index in order:
        x = int(xs[index])
        y = int(ys[index])
        value = float(values[index])
        center_x = x + width / 2
        center_y = y + height / 2
        if any(abs(center_x - px) < width * 0.6 and abs(center_y - py) < height * 0.6 for px, py, _ in peaks):
            continue
        peaks.append((center_x, center_y, value))
        if len(peaks) >= limit:
            break
    return peaks


def _prepared_page(gray):
    interline = _detect_interline(gray)
    if interline <= 0:
        raise ValueError("No staff lines detected for music font classification")
    return interline, _remove_staff_lines(gray, interline)


def _template_scores(cleaned, interline, fonts, codes, scales, min_peaks, top_peaks, threshold):
    """对某种字形模板做多尺度匹配，返回每种字体峰值平均相似度。"""
    scores = {}
    for family in SUPPORTED_FAMILIES:
        best = 0.0
        for scale in scales:
            pixel_size = int(round(WHOLE_NOTE_TEMPLATE_EM * interline * scale))
            try:
                template = _render_glyph(fonts[family], codes[family], pixel_size)
            except Exception:
                continue
            result = cv2.matchTemplate(cleaned, template, cv2.TM_CCOEFF_NORMED)
            peaks = _top_peaks(result, template.shape, top_peaks, threshold)
            if len(peaks) >= min_peaks:
                best = max(best, float(np.mean([value for _, _, value in peaks])))
        scores[family] = round(best, 4)
    return scores


def _font_scores(gray, fonts):
    """整音符模板分数：每族取多尺度中前 10 个峰值的平均相似度。"""
    interline, cleaned = _prepared_page(gray)
    return _template_scores(
        cleaned, interline, fonts, WHOLE_NOTE_CODES, WHOLE_NOTE_SCALES,
        WHOLE_NOTE_MIN_PEAKS, WHOLE_NOTE_MIN_PEAKS, WHOLE_NOTE_PEAK_THRESHOLD,
    )


def _treble_clef_scores(gray, fonts):
    """高音谱号模板分数：全音符证据不足时用于复核字体族。"""
    interline, cleaned = _prepared_page(gray)
    return _template_scores(
        cleaned, interline, fonts, TREBLE_CLEF_CODES, TREBLE_CLEF_SCALES,
        TREBLE_CLEF_MIN_PEAKS, TREBLE_CLEF_TOP_PEAKS, TREBLE_CLEF_PEAK_THRESHOLD,
    )


def choose_family(scores, minimum=WHOLE_NOTE_MIN_CONFIDENCE, margin=WHOLE_NOTE_MIN_MARGIN):
    """只有绝对分够高且明显领先第二名时才自动采用，否则返回 None。"""
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    family, score = ranked[0]
    if score < minimum:
        return None
    if len(ranked) > 1 and score - ranked[1][1] < margin:
        return None
    return family


def choose_detected_family(scores, minimum=WHOLE_NOTE_MIN_CONFIDENCE, margin=WHOLE_NOTE_MIN_MARGIN):
    """Primus 必须明显胜出才自动采用，否则保持既有 Bravura/Leland 的分类。"""
    if not scores:
        return None
    others = {family: score for family, score in scores.items() if family != "Primus"}
    if "Primus" in scores and others:
        if scores["Primus"] >= minimum and scores["Primus"] - max(others.values()) >= margin:
            return "Primus"
    return choose_family(others or scores, minimum=minimum, margin=margin)


def _pdf_font_names(resources, seen, depth=0):
    if resources is None or depth > 2:
        return
    try:
        resources = resources.get_object()
        fonts = resources.get("/Font")
        if fonts is not None:
            for reference in fonts.values():
                font = reference.get_object()
                for key in ("/BaseFont", "/FontName", "/Name"):
                    value = font.get(key)
                    if value:
                        yield str(value)
                descendants = font.get("/DescendantFonts")
                if descendants:
                    for descendant in descendants:
                        descendant = descendant.get_object()
                        for key in ("/BaseFont", "/FontName"):
                            value = descendant.get(key)
                            if value:
                                yield str(value)
        xobjects = resources.get("/XObject")
        if xobjects is not None:
            for reference in xobjects.values():
                xobject = reference.get_object()
                if str(xobject.get("/Subtype")) == "/Form":
                    _pdf_font_names(xobject.get("/Resources"), seen, depth + 1)
    except Exception:
        return


def pdf_family_hint(source):
    """PDF 内嵌音乐字体名只作高置信提示，多个候选或读不到时返回 None。"""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    try:
        reader = PdfReader(str(source))
        found = set()
        for page in reader.pages[:3]:
            resources = page.get_inherited("/Resources", None)
            for name in _pdf_font_names(resources, set()):
                lowered = name.split("+")[-1].lower()
                for family in SUPPORTED_FAMILIES:
                    if family.lower() in lowered:
                        found.add(family)
        return next(iter(found)) if len(found) == 1 else None
    except Exception:
        return None


def resolve_font(source, image, audiveris_root, setting="auto"):
    """返回 {family, requested, source, reason?}；自动检测失败一律回落 Bravura。"""
    requested = normalize_setting(setting)
    explicit = family_for_setting(requested)
    if explicit:
        return {"family": explicit, "requested": requested, "source": "explicit"}
    source = Path(source)
    if source.suffix.lower() == ".pdf":
        hint = pdf_family_hint(source)
        if hint:
            return {"family": hint, "requested": requested, "source": "pdf"}
    if cv2 is None or np is None:
        return {"family": "Bravura", "requested": requested, "source": "default", "reason": "image tools unavailable"}
    try:
        image_path = Path(image)
        if not image_path.exists():
            raise FileNotFoundError(f"Recognition image not found: {image_path}")
        gray = np.asarray(Image.open(image_path).convert("L"))
        fonts = load_font_bytes(audiveris_root)
        scores = _font_scores(gray, fonts)
        selected = choose_detected_family(scores)
        if selected:
            return {"family": selected, "requested": requested, "source": "image", "basis": "whole-note", "scores": scores}
        clef_scores = _treble_clef_scores(gray, fonts)
        selected = choose_detected_family(clef_scores, minimum=TREBLE_CLEF_MIN_CONFIDENCE, margin=TREBLE_CLEF_MIN_MARGIN)
        if selected:
            return {"family": selected, "requested": requested, "source": "image", "basis": "treble-clef", "scores": clef_scores}
        return {"family": "Bravura", "requested": requested, "source": "default", "basis": "default", "scores": scores, "clefScores": clef_scores, "reason": "low confidence"}
    except Exception as error:
        return {"family": "Bravura", "requested": requested, "source": "default", "reason": f"{type(error).__name__}: {error}"}
