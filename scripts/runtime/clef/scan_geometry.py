"""Geometry, staff-band and candidate-filtering helpers for visual clef scanning."""
from __future__ import annotations

from clef.artifacts import NOTEHEAD_OVERLAP, classify_glyph_artifact_overlap
from clef.gate import AUTO_ACCEPT_SCORE

# 候选几何/模板阈值集中在这里；警告前缀自动接受线在 clef_gate。
SCORE_MIN = 0.60
TEMPLATE_GRADE = 0.65
# 一页一个高把握谱号都没有时（例如引擎把该页字体整体判分偏低），用这个下限兜底选模板。
TEMPLATE_FALLBACK_GRADE = 0.50
CONFIRM_CONFIDENCE = 0.85
MAX_PER_TEMPLATE = 8
MAX_CANDIDATES = 40
MIN_CLEF_HEIGHT = 2.2
MAX_CLEF_HEIGHT = 7.5
CLEF_CENTER_TOLERANCE = 0.60
TEMPLATE_GRADE_MARGIN = 0.05
# 窄体高音谱号（如本页 45x135 的原生谱号）宽高比约 0.33；旧下限 0.35 会把整类模板
# 连同正确的小号换谱号候选一起拒绝。0.25 仍能挡住符干/小节线一类的细长误匹配。
MIN_CLEF_WIDTH_RATIO = 0.25
MAX_CLEF_WIDTH_RATIO = 1.2
SCALES = (0.65, 0.75, 0.85, 0.95, 1.0, 1.05, 1.15)
VERSION = 4
KIND_NAMES = {"treble": "高音谱号", "bass": "低音谱号", "alto": "中音谱号", "tenor": "次中音谱号", "baritone": "上低音谱号"}

def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _staff_map(data):
    """从音符里取 staff id 到 staffInPart 的映射；没有音符的谱表不参与。"""
    mapping = {}
    for note in data.get("notes") or []:
        staff = note.get("staff")
        part = note.get("staffInPart")
        if staff is None or part is None:
            continue
        mapping.setdefault(int(staff), int(part))
    return mapping


def staff_bands(data):
    """把每个谱表裁成一条横向带；谱号、音符都在带内。"""
    interline = _number(data.get("interline"), 20.0) or 20.0
    width = _number(data.get("width"), 0.0)
    height = _number(data.get("height"), 0.0)
    mapping = _staff_map(data)
    bands = []
    for staff in data.get("staves") or []:
        staff_id = staff.get("id")
        if staff_id is None or int(staff_id) not in mapping:
            continue
        top = staff.get("top") or []
        bottom = staff.get("bottom") or []
        if len(top) < 2 or len(bottom) < 2:
            continue
        top_y = (float(top[0]) + float(top[1])) / 2.0
        bottom_y = (float(bottom[0]) + float(bottom[1])) / 2.0
        left = _number(staff.get("left"), 0.0)
        right = _number(staff.get("right"), width)
        pad = 4.0 * interline
        x0 = max(0, int(left - 2.0 * interline))
        x1 = min(int(width), int(right + 2.0 * interline))
        y0 = max(0, int(top_y - pad))
        y1 = min(int(height), int(bottom_y + pad))
        if x1 - x0 < 20 or y1 - y0 < 20:
            continue
        bands.append({
            "staff": int(staff_id), "staffInPart": mapping[int(staff_id)],
            "left": left, "right": right, "top": top_y, "bottom": bottom_y,
            "x0": x0, "x1": x1, "y0": y0, "y1": y1,
        })
    return bands

def _measure_at(data, staff_id, x, excluded_ids=None):
    """谱号落在哪个小节：取同一谱表里横向位置在它之后的第一个真实音符。

    excluded_ids 是本次候选即将取代的伪和弦符头；小节归属必须跳过它们，
    否则谱号会被算进伪和弦所在的上一小节。
    """
    excluded = excluded_ids or set()
    notes = [note for note in data.get("notes") or [] if note.get("staff") == staff_id and note.get("measure") is not None and note.get("interId") not in excluded]
    if not notes:
        return None
    notes.sort(key=lambda note: _number(note.get("chordX")))
    interline = _number(data.get("interline"), 20.0) or 20.0
    for note in notes:
        if _number(note.get("chordX")) >= x - 0.25 * interline:
            return int(note["measure"])
    return int(notes[-1]["measure"])


def _near_known(clef, staff_part, x, y, interline):
    """这个位置是否已经有引擎谱号；有就不算“漏认”。

    谱表编号 staffInPart 会在每个系统里重复，必须同时比较纵向位置，
    否则上一个小节行里 x 相同的谱号会把这一行的候选误判成“已识别”。
    """
    for known in clef:
        if int(known.get("staffInPart", -1)) != staff_part:
            continue
        if abs(y - _number(known.get("y"))) > 3.0 * interline:
            continue
        distance = abs(x - _number(known.get("x")))
        width = max(2.0 * interline, 0.8 * _number(known.get("w")))
        if distance <= width:
            return True
    return False


def _near_notehead(data, staff, x, interline, y=None, w=0.0, h=0.0):
    """候选或包围盒压到符头时，模板通常匹配到了符头、符干或小节线。

    有完整候选和符头包围盒时，只按重叠面积判断：覆盖符头至少四分之一才拒绝。
    高谱号紧挨换谱号前的较高音符、但纵向并不重叠时，不能用横向中心距离误杀。
    只有缺少包围盒信息时，才退回中心距离规则。
    """
    for note in data.get("notes") or []:
        if int(note.get("staff", -1)) != staff:
            continue
        bounds = note.get("bounds")
        if isinstance(bounds, (list, tuple)) and len(bounds) == 4 and y is not None and w > 0 and h > 0:
            nx, ny, nw, nh = (_number(value) for value in bounds)
            if nw <= 0 or nh <= 0:
                continue
            overlap_w = min(x + w / 2.0, nx + nw) - max(x - w / 2.0, nx)
            overlap_h = min(y + h / 2.0, ny + nh) - max(y - h / 2.0, ny)
            if overlap_w > 0 and overlap_h > 0 and overlap_w * overlap_h >= NOTEHEAD_OVERLAP * nw * nh:
                return True
            continue
        if abs(_number(note.get("chordX")) - x) <= 0.9 * interline:
            return True
    return False


def _has_notes_after(data, staff, x, interline, excluded_ids=None):
    """候选之后同谱表是否还有真实音符；没有就说明它不影响本行音高。"""
    excluded = excluded_ids or set()
    for note in data.get("notes") or []:
        if int(note.get("staff", -1)) != staff or note.get("interId") in excluded:
            continue
        if _number(note.get("chordX")) > x + 0.25 * interline:
            return True
    return False


def _next_system_has_clef(data, band, interline):
    """下一系统同谱表开头是否已有谱号；有才敢把行尾候选当 courtesy 跳过。

    一个系统里有多条谱表（钢琴的右手/左手），必须按 staffInPart 找出
    同一谱表的下一行；否则会把另一条谱表当成“下一系统”，谱号位置永远对不上。
    """
    mapping = _staff_map(data)
    tops = []
    for staff in data.get("staves") or []:
        staff_id = staff.get("id")
        if staff_id is None or mapping.get(int(staff_id)) != band["staffInPart"]:
            continue
        top = staff.get("top") or []
        if not top:
            continue
        top_y = sum(_number(value) for value in top) / len(top)
        if top_y > band["bottom"] + 2.0 * interline:
            tops.append((top_y, _number(staff.get("left"))))
    if not tops:
        return False
    top_y, left = min(tops)
    for known in data.get("clefs") or []:
        if int(known.get("staffInPart", -1)) != band["staffInPart"]:
            continue
        if abs(_number(known.get("y")) - top_y) > 3.5 * interline:
            continue
        if _number(known.get("x")) <= left + 3.0 * interline:
            return True
    return False

def _diagnostic(band, kind, score, x, y, w, h, result, scale=None):
    """记录一个候选峰值的接受或拒绝原因，供诊断日志和回归测试定位误杀。"""
    item = {
        "staff": band["staff"], "staffInPart": band["staffInPart"], "kind": kind,
        "score": round(float(score), 3), "x": round(float(x), 1), "y": round(float(y), 1),
        "w": round(float(w), 1), "h": round(float(h), 1), "result": result,
    }
    if scale is not None:
        item["scale"] = round(float(scale), 3)
    return item


def _append_candidate(found, data, band, kind, score, x, y, w, h, interline, diagnostics=None, scale=None):
    """几何过滤 + 去掉已识别位置 + 补小节号。返回拒绝原因，成功时返回 None。"""
    def reject(reason):
        if diagnostics is not None:
            diagnostics.append(_diagnostic(band, kind, score, x, y, w, h, reason, scale))
        return reason

    # 行尾的提示谱号（courtesy clef）不影响本行音高，也不是换行后的谱号，跳过。
    if x >= band["right"] - 2.5 * interline:
        return reject("right_edge_or_courtesy")
    if not (band["top"] - 3.0 * interline <= y <= band["bottom"] + 3.0 * interline):
        return reject("outside_staff_vertical")
    # 谱号按谱表中心排版；模板自带五条谱线，垂直平移一个行距会重新对齐
    # 相邻谱线，把装饰线、符杠等误判成谱号。
    center_y = (band["top"] + band["bottom"]) / 2.0
    if abs(y - center_y) > CLEF_CENTER_TOLERANCE * interline:
        return reject("off_staff_center")
    if not (MIN_CLEF_HEIGHT * interline <= h <= MAX_CLEF_HEIGHT * interline):
        return reject("height_out_of_range")
    if not (MIN_CLEF_WIDTH_RATIO * h <= w <= MAX_CLEF_WIDTH_RATIO * h):
        return reject("width_out_of_range")
    if not (band["left"] - interline <= x <= band["right"] + interline):
        return reject("outside_staff_horizontal")
    if _near_known(data.get("clefs") or [], band["staffInPart"], x, y, interline):
        return reject("near_known_clef")
    # 有完整包围盒时按与符头的实际重叠面积过滤；只有缺几何信息才退回中心距离。
    # 达到自动接受线的强候选若压到的是一整个被包住的低置信伪和弦，则不是
    # “模板误压在真实音符上”，而是 Audiveris 把谱号字形拆成了音符。此时保留
    # 候选并记录 supersedes，由门禁接受后的清理阶段原子删除伪和弦；其他重叠
    # 情况（真实符头、半遮盖、混合和弦、灰区低分候选）继续沿用 near_notehead 拒绝。
    supersedes = []
    if _near_notehead(data, band["staff"], x, interline, y=y, w=w, h=h):
        artifact = classify_glyph_artifact_overlap(data, band["staff"], x, y, w, h, interline)
        if artifact is None or not (float(score) >= AUTO_ACCEPT_SCORE):
            return reject("near_notehead")
        supersedes.append(artifact)
    excluded_ids = {inter_id for item in supersedes for inter_id in item.get("interIds") or []}
    # 行尾提示谱号后面没有本行音符；只有下一系统已有自己的谱号时才跳过，
    # 否则保留候选按“证据不足”拦下，避免把下一系统的音高悄悄读错。
    # 判断“后面还有没有音”时不能把即将被取代的伪和弦算成真实后续音。
    if not _has_notes_after(data, band["staff"], x, interline, excluded_ids=excluded_ids) and _next_system_has_clef(data, band, interline):
        return reject("courtesy_clef")
    measure = _measure_at(data, band["staff"], x, excluded_ids=excluded_ids)
    if measure is None:
        return reject("no_measure")
    candidate = {
        "measure": measure, "staff": band["staff"], "staffInPart": band["staffInPart"],
        "kind": kind, "score": round(float(score), 3), "x": round(float(x), 1),
        "y": round(float(y), 1), "w": round(float(w), 1), "h": round(float(h), 1),
        "confirmed": False, "confidence": 0.0,
    }
    if supersedes:
        candidate["supersedes"] = supersedes
    found.append(candidate)
    if diagnostics is not None:
        diagnostic = _diagnostic(band, kind, score, x, y, w, h, "accepted", scale)
        if supersedes:
            diagnostic["supersedes"] = [item["chordId"] for item in supersedes]
        diagnostics.append(diagnostic)
    return None


def _dedupe(candidates, interline):
    """同一位置会被多个尺度/模板命中，只留分数最高的一个。"""
    ordered = sorted(candidates, key=lambda item: item["score"], reverse=True)
    kept = []
    for item in ordered:
        if any(item["staff"] == other["staff"] and abs(item["x"] - other["x"]) <= 0.8 * interline and abs(item["y"] - other["y"]) <= 0.8 * interline for other in kept):
            continue
        kept.append(item)
        if len(kept) >= MAX_CANDIDATES:
            break
    return sorted(kept, key=lambda item: (item["staff"], item["x"]))

def _crop_candidate(data, image, candidate):
    """按候选中心裁一小块给模型看；范围和 clef_review 的裁图保持同一口径。"""
    interline = _number(data.get("interline"), 20.0) or 20.0
    half_w = max(5.0 * interline, 1.5 * candidate["w"])
    half_h = max(6.0 * interline, 1.5 * candidate["h"])
    left = int(max(0, candidate["x"] - half_w))
    top = int(max(0, candidate["y"] - half_h))
    right = int(min(image.size[0], candidate["x"] + half_w))
    bottom = int(min(image.size[1], candidate["y"] + half_h))
    if right - left < 8 or bottom - top < 8:
        return None
    return left, top, right, bottom
