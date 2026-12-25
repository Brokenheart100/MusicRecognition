"""独立的字体字形谱号检测器。

和 clef_scan 不同，本模块不裁剪本页已识别的谱号做模板，而是从 Audiveris 自带
音乐字体渲染标准谱号字形，再在去谱线的识别图上做多尺度模板匹配。
"""
from pathlib import Path
from typing import Any
from PIL import Image

from clef.artifacts import classify_glyph_artifact_overlap
from clef.gate import AUTO_ACCEPT_SCORE
from clef.scan import _has_notes_after, _measure_at
from clef.timeline_evidence import build_engine_clef_timeline
from recognition.music_font import load_font_bytes, _render_glyph, _remove_staff_lines

try:
    import cv2 as _cv2
    import numpy as _np
except ImportError:  # pragma: no cover
    _cv2 = None
    _np = None
cv2: Any = _cv2
np: Any = _np

CLEF_FONT_DETECTOR_VERSION = 3
SCORE_THRESHOLD = 0.60
CLEF_CODES = {
    "Bravura": {"treble": 0xE050, "bass": 0xE062},
    "Leland": {"treble": 0xE050, "bass": 0xE062},
    "Primus": {"treble": 0xF021, "bass": 0xF022},
}
SCALES = (0.65, 0.70, 0.75, 0.90, 0.95, 1.00, 1.05, 1.10)
_FONT_CACHE = {}


def available():
    return cv2 is not None and np is not None


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _top_peaks(result, shape, limit, threshold):
    ys, xs = np.where(result >= threshold)
    if len(ys) == 0:
        return []
    values = result[ys, xs]
    order = np.argsort(-values)
    height, width = shape
    peaks = []
    for index in order:
        x = int(xs[index])
        y = int(ys[index])
        value = float(values[index])
        center_x = x + width / 2.0
        center_y = y + height / 2.0
        if any(abs(center_x - px) < width * 0.6 and abs(center_y - py) < height * 0.6 for px, py, _ in peaks):
            continue
        peaks.append((center_x, center_y, value))
        if len(peaks) >= limit:
            break
    return peaks


def _all_bands(data, width, height):
    """包括没有音符但印有谱号的谱表；无音符谱表按同系统垂直顺序补 staffInPart。"""
    interline = _number(data.get("interline"), 20.0) or 20.0
    mapping = {}
    for note in data.get("notes") or []:
        staff = note.get("staff")
        part = note.get("staffInPart")
        if staff is not None and part is not None:
            mapping.setdefault(int(staff), int(part))
    groups = {}
    for staff in data.get("staves") or []:
        sid = staff.get("id")
        if sid is None:
            continue
        top = staff.get("top") or []
        bottom = staff.get("bottom") or []
        if not top or not bottom:
            continue
        top_y = sum(_number(value) for value in top) / len(top)
        bottom_y = sum(_number(value) for value in bottom) / len(bottom)
        groups.setdefault(staff.get("system"), []).append((top_y, int(sid), bottom_y, staff))
    result = []
    for system, rows in groups.items():
        rows.sort(key=lambda item: item[0])
        known_parts = {mapping[sid] for _, sid, _, _ in rows if sid in mapping}
        next_part = 0
        for top_y, sid, bottom_y, staff in rows:
            if sid not in mapping:
                while next_part in known_parts:
                    next_part += 1
                mapping[sid] = next_part
                known_parts.add(next_part)
                next_part += 1
            left = _number(staff.get("left"), 0.0)
            right = _number(staff.get("right"), width)
            x0 = max(0, int(left - 2.0 * interline))
            x1 = min(int(width), int(right + 2.0 * interline))
            y0 = max(0, int(round(top_y - 3.0 * interline)))
            y1 = min(int(height), int(round(bottom_y + 3.0 * interline)))
            if x1 - x0 < 20 or y1 - y0 < 20:
                continue
            result.append({"system": system, "staff": sid, "staffInPart": mapping[sid],
                           "left": left, "right": right, "top": top_y, "bottom": bottom_y,
                           "x0": x0, "x1": x1, "y0": y0, "y1": y1})
    return result


def _fonts(audiveris_root):
    key = str(Path(audiveris_root).resolve())
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = load_font_bytes(Path(audiveris_root))
    return _FONT_CACHE[key]


def detect_clefs(data, image_path, audiveris_root, family="Bravura", threshold=SCORE_THRESHOLD):
    """返回全页三字体多尺度谱号检测结果，不修改 data。"""
    if not available():
        return []
    with Image.open(image_path) as image:
        gray = np.asarray(image.convert("L"))
    interline = _number(data.get("interline"), 20.0) or 20.0
    fonts = _fonts(audiveris_root)
    if not fonts:
        return []
    cleaned = _remove_staff_lines(gray, interline)
    height, width = gray.shape[:2]
    system_by_staff = {int(staff["id"]): staff.get("system") for staff in data.get("staves") or [] if staff.get("id") is not None}
    detections = []
    for band in _all_bands(data, width, height):
        region = cleaned[band["y0"]:band["y1"], band["x0"]:band["x1"]]
        if region.size == 0:
            continue
        center_y = (band["top"] + band["bottom"]) / 2.0
        for font_family, codes in CLEF_CODES.items():
            font = fonts.get(font_family)
            if font is None:
                continue
            for kind, code in codes.items():
                for scale in SCALES:
                    pixel_size = int(round(4.0 * interline * scale))
                    if pixel_size < 8:
                        continue
                    try:
                        template = _render_glyph(font, code, pixel_size)
                    except Exception:
                        continue
                    th, tw = template.shape[:2]
                    if th >= region.shape[0] or tw >= region.shape[1]:
                        continue
                    result = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
                    for cx, cy, score in _top_peaks(result, (th, tw), 4, threshold):
                        global_x = band["x0"] + cx
                        global_y = band["y0"] + cy
                        if abs(global_y - center_y) > 1.5 * interline:
                            continue
                        if global_x < band["left"] - 1.5 * interline or global_x > band["right"] + 1.5 * interline:
                            continue
                        detections.append({
                            "system": system_by_staff.get(band["staff"]),
                            "staff": band["staff"],
                            "staffInPart": band["staffInPart"],
                            "kind": kind,
                            "size": "small" if scale <= 0.82 else "normal",
                            "score": round(float(score), 3),
                            "scale": scale,
                            "font": font_family,
                            "x": round(float(global_x), 1),
                            "y": round(float(global_y), 1),
                            "w": int(tw),
                            "h": int(th),
                            "source": "font",
                        })
    ordered = sorted(detections, key=lambda item: item["score"], reverse=True)
    kept = []
    per_staff = {}
    for item in ordered:
        if any(existing["staff"] == item["staff"] and abs(existing["x"] - item["x"]) <= 0.8 * interline
               and abs(existing["y"] - item["y"]) <= 1.0 * interline for existing in kept):
            continue
        if per_staff.get(item["staff"], 0) >= 16:
            continue
        kept.append(item)
        per_staff[item["staff"]] = per_staff.get(item["staff"], 0) + 1
    return sorted(kept, key=lambda item: (item["staff"], item["x"]))


def compare_with_engine(data, detections, interline=None):
    """把全部字体检测结果与引擎谱号对账，返回漏认候选、冲突候选和冲突原因。"""
    if interline is None:
        interline = _number(data.get("interline"), 20.0) or 20.0
    tolerance = 0.8 * interline
    timeline = build_engine_clef_timeline(data)
    engine_events = []
    for entry in timeline.get("staves") or []:
        for event in entry.get("events") or []:
            engine_events.append({**event, "staff": entry["staff"], "staffInPart": entry["staffInPart"], "system": entry.get("system")})
    missing = []
    conflict_candidates = []
    conflicts = []
    for detection in detections:
        nearest = None
        best = tolerance + 1.0
        for event in engine_events:
            if event["staff"] != detection["staff"]:
                continue
            distance = abs(_number(event.get("x")) - _number(detection.get("x")))
            if distance <= tolerance and distance < best:
                nearest = event
                best = distance
        # 字体检测独立发现行中谱号时，也要用同一套“低置信伪和弦”证据决定小节归属：
        # 伪和弦所在小节不能当谱号所在小节，也不能当作“后面还有真实音符”。
        artifact = classify_glyph_artifact_overlap(
            data, detection["staff"], detection["x"], detection["y"],
            detection["w"], detection["h"], interline)
        excluded_ids = set(artifact["interIds"]) if artifact else set()
        measure = _measure_at(data, detection["staff"], detection["x"], excluded_ids=excluded_ids)
        if nearest is not None:
            if nearest.get("courtesy") or nearest.get("kind") == detection.get("kind"):
                continue
            conflicts.append({
                "code": "clef_conflict",
                "staff": detection["staff"],
                "staffInPart": detection["staffInPart"],
                "measure": int(measure or 0),
                "x": detection["x"],
                "kind": detection["kind"],
                "engineKind": nearest.get("kind"),
                "score": detection["score"],
                "source": "font",
                "skipped": 0,
            })
            candidate = dict(detection)
            candidate.update({"measure": int(measure or 0), "confirmed": False, "confidence": 0.0, "force_review": True})
            conflict_candidates.append(candidate)
            continue
        if measure is None:
            continue
        if not _has_notes_after(data, detection["staff"], detection["x"], interline, excluded_ids=excluded_ids):
            continue
        candidate = {
            "measure": int(measure),
            "staff": detection["staff"],
            "staffInPart": detection["staffInPart"],
            "kind": detection["kind"],
            "score": detection["score"],
            "x": detection["x"],
            "y": detection["y"],
            "w": detection["w"],
            "h": detection["h"],
            "confirmed": False,
            "confidence": 0.0,
            "source": "font",
        }
        if artifact and _number(detection.get("score")) >= AUTO_ACCEPT_SCORE:
            candidate["supersedes"] = [artifact]
        missing.append(candidate)
    return {"missingCandidates": missing, "conflictCandidates": conflict_candidates, "conflicts": conflicts}


def merge_candidates(existing, extra, interline):
    """合并 clef_scan 与字体检测候选；同一位置保留高分项，保留强制复核标记。"""
    merged = [dict(item) for item in existing or []]
    tolerance = 0.8 * interline
    for item in extra or []:
        item = dict(item)
        for index, current in enumerate(merged):
            if current.get("staff") != item.get("staff"):
                continue
            if abs(_number(current.get("x")) - _number(item.get("x"))) > tolerance:
                continue
            force = bool(current.get("force_review") or item.get("force_review"))
            # 同一位置若两套视觉证据给出不同谱号种类，不能丢弃已确认的伪和弦取代证据
            # 去自动接受另一种谱号；无论分数高低，都保留模板候选并强制人工复核。
            conflicting_kind = bool(current.get("supersedes") and current.get("kind") != item.get("kind"))
            if conflicting_kind:
                force = True
            elif _number(item.get("score")) > _number(current.get("score")):
                # 字体候选分数更高而接管同一位置时，模板候选已经拿到的模型确认证据必须保留；
                # 否则 0.654 的模板候选被模型确认 0.99 后，会被 0.684 的字体候选覆盖成
                # “confirmed=false”，白白进入待确认并跳过后续音符（Kaibutsu 第 1 页 x≈1399）。
                # 只有种类相同时才继承确认；不同种类仍交由分数/强制复核策略处理。
                if current.get("confirmed") and current.get("kind") == item.get("kind"):
                    item["confirmed"] = True
                    item["confidence"] = current.get("confidence", 0.0)
                    if current.get("model"):
                        item["model"] = current["model"]
                # 字体候选接管同一位置时，不能丢掉模板补检已确认的“伪和弦取代证据”；
                # 否则候选仍会接受，但被它取代的低分伪音不会被清理。
                if current.get("supersedes") and not item.get("supersedes"):
                    item = dict(item)
                    item["supersedes"] = current["supersedes"]
                    # 模板候选的小节已跳过伪和弦；字体候选自己的 _measure_at 还不知道取代关系。
                    if current.get("measure") is not None:
                        item["measure"] = current["measure"]
                merged[index] = item
            if force:
                merged[index]["force_review"] = True
            break
        else:
            merged.append(item)
    return merged
