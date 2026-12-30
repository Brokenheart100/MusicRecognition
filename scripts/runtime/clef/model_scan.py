"""可选的视觉大模型漏认谱号扫描：全行找漏认并紧图确认，只产候选/证据。

现有 clef.review 只复核引擎已经识别出的谱号，模板/字体补检又可能因字形、字号
或伪音符重叠而完全找不到候选。本模块让模型直接扫描每个系统条带里的所有谱号，
再对通过初筛的位置裁紧图确认；它不改 data、不决定音高、不直接写 active：
- 模型单独发现的位置以 force_review=True 进入候选，由 clef_gate 判为待确认；
- 与模板/字体候选位置、种类一致时，只补充 confirmed/confidence 证据；
- 模型自报置信度不写入 score，避免绕过本地证据阈值。
默认关闭；只有 MUSICRECOGNITION_CLEF_REVIEW 与 MUSICRECOGNITION_CLEF_VLM_SCAN
同时开启且接口配置完整时才联网，失败只记日志并退回原识别流程。
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import sys
import time

from PIL import Image

from clef.artifacts import classify_glyph_artifact_overlap
from clef.review import _client, _settings
from clef.scan_geometry import (
    CONFIRM_CONFIDENCE,
    _has_notes_after,
    _measure_at,
    _near_notehead,
    _next_system_has_clef,
    staff_bands,
)

VERSION = 2
PROMPT_VERSION = 1
ENABLE_ENV = "MUSICRECOGNITION_CLEF_VLM_SCAN"

# 每个系统条带按横向瓦片扫描；常规页面一条系统刚好一张瓦片，
# 避免整页缩图导致小谱号看不清，也控制请求数。推理模型需要足够输出预算。
TILE_WIDTH = 2600
TILE_OVERLAP = 200
MAX_SCAN_CALLS = 12
MAX_CONFIRM_CALLS = 8
MAX_MODEL_CANDIDATES = 4
SCAN_BUDGET_SECONDS = 150
CONFIRM_BUDGET_SECONDS = 45
SCAN_TIMEOUT_SECONDS = 45
SCAN_RETRIES = 0
MAX_TOKENS = 4096
PROPOSAL_TOLERANCE = 1.2
# 模板补检里被 near_notehead 等规则拒绝的强峰，仍可能是被误拆成低分符头的谱号；
# 把这些局部疑点也交给模型紧图确认。低于该分数的稀疏误匹配不送模型。
LOCAL_PEAK_MIN_SCORE = 0.50
MAX_LOCAL_PROPOSALS = 6

# 模型紧图确认的几何口径。
# 小号换谱号约 5 个行距高、模型框可能略偏；中心容差适当放宽到 1.2 个行距，
# 但高度/宽高比/重叠符头等结构约束仍严格检查。
MODEL_CENTER_TOLERANCE = 1.2
MODEL_MIN_CLEF_HEIGHT = 2.2
MODEL_MAX_CLEF_HEIGHT = 8.5
MODEL_MIN_WIDTH_RATIO = 0.20
MODEL_MAX_WIDTH_RATIO = 1.3
# 模型紧框可能比真实字形窄；伪符头判别向外放宽约 0.6 个行距，真实高分音符仍拒绝。
MODEL_BBOX_PAD_RATIO = 0.60
SUPPORTED_KINDS = {"treble", "bass", "alto", "tenor"}

SCAN_PROMPT = (
    "这是一张钢琴五线谱的横向局部截图，可能是完整的一行（含上下两个谱表）或一行的一部分。\n"
    "请找出截图中所有印刷的谱号（clef），包括行中间的换谱号和小号谱号；拍号、调号、拍号数字、符头、休止符、连线、力度记号、装饰音、小节线不是谱号。\n"
    "只报告 treble（高音谱号/G 谱号）、bass（低音谱号/F 谱号）、alto（中音谱号）、tenor（次中音谱号）。\n"
    "对每个谱号给出紧包围框，坐标用相对本截图的 0 到 1 归一化值，左上角为 (0,0)，右下角为 (1,1)。\n"
    "只输出一行 JSON，不要解释：{\"clefs\":[{\"kind\":\"treble|bass|alto|tenor\",\"bbox\":[x1,y1,x2,y2],\"confidence\":0到1的小数}]}；没有谱号时返回 {\"clefs\":[]}。"
)

CONFIRM_PROMPT = (
    "这是一张钢琴五线谱的局部截图，裁剪范围围绕一个候选谱号。\n"
    "请只判断截图中是否画着一个印刷谱号（clef），以及它是哪一种，并给出它在截图中的紧包围框。\n"
    "treble=高音谱号（G 谱号），bass=低音谱号（F 谱号），alto=中音谱号（C 谱号在第三线），tenor=次中音谱号（C 谱号在第四线）。\n"
    "bbox 坐标用相对本截图的 0 到 1 归一化值，左上角为 (0,0)。\n"
    "只输出一行 JSON，不要解释：{\"present\":true或false,\"clef\":\"treble|bass|alto|tenor|none\",\"bbox\":[x1,y1,x2,y2],\"confidence\":0到1的小数}。"
)

_KIND_ALIASES = {
    "g": "treble", "g clef": "treble", "treble clef": "treble", "treble": "treble", "高音谱号": "treble",
    "f": "bass", "f clef": "bass", "bass clef": "bass", "bass": "bass", "低音谱号": "bass",
    "c": "alto", "c clef": "alto", "alto clef": "alto", "alto": "alto", "中音谱号": "alto",
    "tenor clef": "tenor", "tenor": "tenor", "次中音谱号": "tenor",
}


def enabled():
    """子开关是否开启；还需要现有抽查开关和接口配置完整才真正联网。"""
    flag = os.environ.get(ENABLE_ENV, "").strip().lower()
    return flag in {"1", "true", "yes", "on"}


def _scan_settings():
    if not enabled():
        return None
    return _settings()


def manifest_version():
    """写入 manifest 的版本指纹；关闭时返回 0，旧 raw 继续复用。"""
    settings = _scan_settings()
    if settings is None:
        return 0
    return f"{VERSION}.{PROMPT_VERSION}.{settings[2]}"


def _finite(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _number(value, default=0.0):
    number = _finite(value)
    return default if number is None else number


def _normalize_kind(value):
    text = str(value or "").strip().lower().replace("_", " ").replace("-", " ")
    return _KIND_ALIASES.get(text)


def _normalize_present(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
    return None


def _normalize_confidence(value):
    confidence = _finite(value)
    if confidence is None or not 0.0 <= confidence <= 1.0:
        return None
    return confidence


def _normalize_bbox(value):
    """解析并校验 0..1 归一化包围框；允许轻微越界后夹回边界。"""
    if isinstance(value, dict):
        if all(key in value for key in ("x1", "y1", "x2", "y2")):
            values = [value.get("x1"), value.get("y1"), value.get("x2"), value.get("y2")]
        elif all(key in value for key in ("x", "y", "w", "h")):
            x, y, w, h = (_finite(value.get(key)) for key in ("x", "y", "w", "h"))
            if None in (x, y, w, h) or w <= 0 or h <= 0:
                return None
            values = [x, y, x + w, y + h]
        else:
            return None
    elif isinstance(value, (list, tuple)) and len(value) == 4:
        values = list(value)
    else:
        return None
    numbers = [_finite(item) for item in values]
    if any(item is None for item in numbers):
        return None
    x1, y1, x2, y2 = numbers
    if x2 <= x1 or y2 <= y1:
        return None
    if min(x1, y1) < -0.05 or max(x2, y2) > 1.05:
        return None
    x1, y1 = max(0.0, x1), max(0.0, y1)
    x2, y2 = min(1.0, x2), min(1.0, y2)
    if x2 - x1 <= 1e-4 or y2 - y1 <= 1e-4:
        return None
    return [x1, y1, x2, y2]


def _json_values(text):
    """Yield JSON values embedded in prose/code fences, including arrays."""
    if not isinstance(text, str) or not text.strip():
        return
    decoder = json.JSONDecoder()
    index = 0
    while index < len(text):
        starts = [pos for pos in (text.find("{", index), text.find("[", index)) if pos >= 0]
        if not starts:
            return
        start = min(starts)
        try:
            value, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        yield value
        index = max(end, start + 1)


def _normalize_detection(item):
    if not isinstance(item, dict):
        return None
    kind = _normalize_kind(item.get("kind") if "kind" in item else item.get("clef"))
    if kind not in SUPPORTED_KINDS:
        return None
    bbox = _normalize_bbox(item.get("bbox") if "bbox" in item else item.get("box"))
    if bbox is None:
        return None
    confidence = _normalize_confidence(item.get("confidence"))
    if confidence is None:
        return None
    return {"kind": kind, "bbox": bbox, "confidence": confidence}


def parse_scan_reply(text):
    """从模型回复中解析谱号列表；坏项丢弃，整段无法解析时返回空列表。"""
    for value in _json_values(text):
        items = None
        if isinstance(value, list):
            items = value
        elif isinstance(value, dict):
            for key in ("clefs", "items", "results", "predictions"):
                if isinstance(value.get(key), list):
                    items = value[key]
                    break
            if items is None and ("kind" in value or "clef" in value) and ("bbox" in value or "box" in value):
                items = [value]
        if items is None:
            continue
        parsed = []
        for item in items:
            detection = _normalize_detection(item)
            if detection is not None:
                parsed.append(detection)
        return parsed
    return []


def parse_confirm_reply(text):
    """解析紧图确认结果；要求 present、种类和 confidence，bbox 可选。"""
    for value in _json_values(text):
        if not isinstance(value, dict):
            continue
        raw_clef = value.get("clef") if "clef" in value else value.get("kind")
        kind = _normalize_kind(raw_clef)
        present = _normalize_present(value.get("present"))
        if present is None:
            if kind in SUPPORTED_KINDS:
                present = True
            elif str(raw_clef or "").strip().lower() in {"none", "unknown", "no"}:
                present = False
            else:
                continue
        confidence = _normalize_confidence(value.get("confidence"))
        if confidence is None:
            continue
        if not present:
            return {"present": False, "clef": "none", "confidence": confidence, "bbox": None}
        if kind not in SUPPORTED_KINDS:
            continue
        bbox = _normalize_bbox(value.get("bbox") if "bbox" in value else value.get("box"))
        return {"present": True, "clef": kind, "confidence": confidence, "bbox": bbox}
    return None


def _chat(client, model, png, prompt):
    """把一张 PNG 和指定提示词发给 OpenAI 兼容接口，返回原始文本。"""
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        max_tokens=MAX_TOKENS,
        messages=[
            {"role": "system", "content": "你是乐谱校对助手，只回答 JSON。"},
            {"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}},
            ]},
        ],
    )
    return response.choices[0].message.content if response.choices else None


def _ask_scan(client, model, png):
    return parse_scan_reply(_chat(client, model, png, SCAN_PROMPT))


def _ask_confirm(client, model, png):
    return parse_confirm_reply(_chat(client, model, png, CONFIRM_PROMPT))


def _tile_png(image, box):
    buffer = io.BytesIO()
    image.crop(box).save(buffer, format="PNG")
    return buffer.getvalue()


def _regions(data, image_size):
    """按系统生成横向条带瓦片；同一系统的上下谱表一起送，减少调用并保留上下文。"""
    width, height = image_size
    interline = _number(data.get("interline"), 20.0) or 20.0
    bands = staff_bands(data)
    system_by_staff = {int(staff["id"]): staff.get("system") for staff in data.get("staves") or [] if staff.get("id") is not None}
    groups = {}
    for band in bands:
        system = system_by_staff.get(int(band["staff"]))
        groups.setdefault(system, []).append(band)
    regions = []
    for system, items in groups.items():
        left = min(item["left"] for item in items)
        right = max(item["right"] for item in items)
        top = min(item["top"] for item in items)
        bottom = max(item["bottom"] for item in items)
        x0 = max(0, int(left - 2.0 * interline))
        x1 = min(int(width), int(right + 2.0 * interline))
        y0 = max(0, int(top - 4.0 * interline))
        y1 = min(int(height), int(bottom + 4.0 * interline))
        if x1 - x0 < 20 or y1 - y0 < 20:
            continue
        start = x0
        while start < x1:
            end = min(x1, start + TILE_WIDTH)
            if end - start >= 20:
                regions.append({"system": system, "box": (start, y0, end, y1), "bands": items})
            if end >= x1:
                break
            start += TILE_WIDTH - TILE_OVERLAP
    regions.sort(key=lambda item: (item["box"][1], item["box"][0]))
    return regions


def _band_for_point(bands, y, interline):
    best = None
    for band in bands:
        center = (band["top"] + band["bottom"]) / 2.0
        distance = abs(y - center)
        if distance <= 4.0 * interline and (best is None or distance < best[0]):
            best = (distance, band)
    return best[1] if best else None


def _map_bbox(bbox, box):
    left, top, right, bottom = box
    tile_width = right - left
    tile_height = bottom - top
    return [left + bbox[0] * tile_width, top + bbox[1] * tile_height,
            left + bbox[2] * tile_width, top + bbox[3] * tile_height]


def _bbox_geometry(bbox):
    x1, y1, x2, y2 = bbox
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0, x2 - x1, y2 - y1


def _tight_box(bbox, image_size, interline):
    x, y, w, h = _bbox_geometry(bbox)
    half_width = max(5.0 * interline, 1.5 * w)
    half_height = max(6.0 * interline, 1.5 * h)
    left = int(max(0, x - half_width))
    top = int(max(0, y - half_height))
    right = int(min(image_size[0], x + half_width))
    bottom = int(min(image_size[1], y + half_height))
    if right - left < 8 or bottom - top < 8:
        return None
    return (left, top, right, bottom)


def _diagnostic(band, kind, confidence, x, y, w, h, result, stage, **extra):
    item = {
        "source": "vlm", "stage": stage,
        "staff": band["staff"], "staffInPart": band["staffInPart"], "kind": kind,
        "score": round(float(confidence), 3), "confidence": round(float(confidence), 3),
        "x": round(float(x), 1), "y": round(float(y), 1),
        "w": round(float(w), 1), "h": round(float(h), 1), "result": result,
    }
    item.update(extra)
    return item


def _local_proposals(data, peaks, interline):
    """把模板补检留下的强峰转成局部疑点提案；只是候选位置来源，仍要模型紧图确认。"""
    if not peaks:
        return []
    bands = {band["staff"]: band for band in staff_bands(data)}
    items = []
    for peak in peaks:
        if not isinstance(peak, dict):
            continue
        kind = _normalize_kind(peak.get("kind"))
        if kind not in SUPPORTED_KINDS:
            continue
        try:
            staff = int(peak.get("staff"))
        except (TypeError, ValueError):
            continue
        band = bands.get(staff)
        if band is None:
            continue
        x, y, w, h, score = (_finite(peak.get(key)) for key in ("x", "y", "w", "h", "score"))
        if None in (x, y, w, h, score) or w <= 0 or h <= 0 or score < LOCAL_PEAK_MIN_SCORE:
            continue
        # 已达自动接受线的模板候选已经是正式候选，不需要再作为局部疑点送模型确认；
        # 只把被拒强峰（near_notehead、below_score_min 等）转成局部提案，避免重复确认/重复候选。
        if str(peak.get("result") or "") in {"accepted", "near_known_clef", "right_edge_or_courtesy"}:
            continue
        if _near_known_loose(data.get("clefs") or [], band["staffInPart"], x, y, interline):
            continue
        items.append({"kind": kind, "confidence": score, "from": "local",
                      "bbox": [x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0],
                      "x": x, "y": y, "w": w, "h": h, "band": band})
    items.sort(key=lambda item: item["confidence"], reverse=True)
    kept = []
    for item in items:
        if any(other["band"]["staff"] == item["band"]["staff"]
               and abs(other["x"] - item["x"]) <= PROPOSAL_TOLERANCE * interline
               and abs(other["y"] - item["y"]) <= PROPOSAL_TOLERANCE * interline
               for other in kept):
            continue
        kept.append(item)
        if len(kept) >= MAX_LOCAL_PROPOSALS:
            break
    return kept


def _match_existing(existing, staff, x, y, interline, tolerance=0.8):
    for item in existing or []:
        if not isinstance(item, dict):
            continue
        try:
            same_staff = int(item.get("staff", -1)) == int(staff)
            close = abs(x - _number(item.get("x"))) <= tolerance * interline and abs(y - _number(item.get("y"))) <= tolerance * interline
        except (TypeError, ValueError):
            continue
        if same_staff and close:
            return item
    return None


def _near_known_loose(known_clefs, staff_part, x, y, interline):
    """紧图确认前的近似检查：模型对行首谱号的框可能上下偏，宽一点避免白花确认调用。

    只要同谱表同位置已有引擎谱号，就不需要再生成新候选；行首漏认且引擎没有
    谱号记录时仍会正常进入确认流程。
    """
    for known in known_clefs or []:
        if int(known.get("staffInPart", -1)) != int(staff_part):
            continue
        # 模型给行首谱号的框常比实际字形宽很多（例如 80x135 喷到 x≈274，而引擎谱号中心在 186）；
        # x 容差给到 5.5 个行距，避免把已经识别过的行首谱号再送一次紧图确认、白白消耗预算。
        # 真正行中的换谱号距行首远大于这个范围，仍会正常进入确认。
        if abs(y - _number(known.get("y"))) <= 4.5 * interline and abs(x - _number(known.get("x"))) <= 5.5 * interline:
            return True
    return False


def _precheck(proposal, band, interline, known_clefs):
    x, y, _w, h = proposal["x"], proposal["y"], proposal["w"], proposal["h"]
    if x >= band["right"] - 2.5 * interline:
        return "right_edge_or_courtesy"
    if not (band["left"] - interline <= x <= band["right"] + interline):
        return "outside_staff_horizontal"
    if not (band["top"] - 3.0 * interline <= y <= band["bottom"] + 3.0 * interline):
        return "outside_staff_vertical"
    if h < 1.2 * interline or h > 10.0 * interline:
        return "height_out_of_range"
    if _near_known_loose(known_clefs, band["staffInPart"], x, y, interline):
        return "near_known_clef"
    return None


def _build_model_candidate(data, band, kind, confidence, bbox, interline, model, diagnostics):
    x, y, w, h = _bbox_geometry(bbox)

    def reject(reason):
        diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, reason, "candidate"))
        return None

    center_y = (band["top"] + band["bottom"]) / 2.0
    if x >= band["right"] - 2.5 * interline:
        return reject("right_edge_or_courtesy")
    if not (band["top"] - 3.0 * interline <= y <= band["bottom"] + 3.0 * interline):
        return reject("outside_staff_vertical")
    if abs(y - center_y) > MODEL_CENTER_TOLERANCE * interline:
        return reject("off_staff_center")
    if not (MODEL_MIN_CLEF_HEIGHT * interline <= h <= MODEL_MAX_CLEF_HEIGHT * interline):
        return reject("height_out_of_range")
    if not (MODEL_MIN_WIDTH_RATIO * h <= w <= MODEL_MAX_WIDTH_RATIO * h):
        return reject("width_out_of_range")
    if not (band["left"] - interline <= x <= band["right"] + interline):
        return reject("outside_staff_horizontal")
    if _near_known_loose(data.get("clefs") or [], band["staffInPart"], x, y, interline):
        return reject("near_known_clef")
    # 模型框可能略微包不全字形边缘；只给伪和弦判别留一点容差，真实符头/框外和弦仍严格拒绝。
    # 模型框可能略微包不全字形边缘；只给伪符头判别留一点容差。紧图确认后仍只允许
    # 低 grade（<0.5）的完整符头/整和弦；真实高分音符或框外音符一律拒绝。
    pad = MODEL_BBOX_PAD_RATIO * interline
    artifact = classify_glyph_artifact_overlap(
        data, band["staff"], x, y, w + 2.0 * pad, h + 2.0 * pad, interline,
        allow_single_head=True,
    )
    supersedes = [artifact] if artifact is not None else []
    if artifact is None and _near_notehead(data, band["staff"], x, interline, y=y, w=w, h=h):
        return reject("near_notehead")
    excluded_ids = {inter_id for item in supersedes for inter_id in item.get("interIds") or []}
    if (not _has_notes_after(data, band["staff"], x, interline, excluded_ids=excluded_ids)
            and _next_system_has_clef(data, band, interline)):
        return reject("courtesy_clef")
    measure = _measure_at(data, band["staff"], x, excluded_ids=excluded_ids)
    if measure is None:
        return reject("no_measure")
    candidate = {
        "measure": measure, "staff": band["staff"], "staffInPart": band["staffInPart"],
        "kind": kind, "score": 0.0, "x": round(x, 1), "y": round(y, 1),
        "w": round(w, 1), "h": round(h, 1), "confirmed": False,
        "confidence": round(float(confidence), 3), "force_review": True,
        "source": "vlm", "model": model or "",
        "modelConfidence": round(float(confidence), 3),
    }
    if supersedes:
        candidate["supersedes"] = supersedes
    diagnostic = _diagnostic(band, kind, confidence, x, y, w, h, "accepted", "candidate")
    if supersedes:
        diagnostic["supersedes"] = [item["chordId"] for item in supersedes]
    diagnostics.append(diagnostic)
    return candidate


def _dedupe_candidates(items, interline, tolerance=0.8):
    ordered = sorted(items, key=lambda item: (-_number(item.get("confidence")), item.get("staff", 0), _number(item.get("x"))))
    kept = []
    for item in ordered:
        if any(item.get("staff") == other.get("staff")
               and abs(_number(item.get("x")) - _number(other.get("x"))) <= tolerance * interline
               and abs(_number(item.get("y")) - _number(other.get("y"))) <= tolerance * interline
               for other in kept):
            continue
        kept.append(item)
    return sorted(kept, key=lambda item: (item.get("staff", 0), _number(item.get("x"))))


def scan(data, image, existing=None, ask_scan=None, ask_confirm=None, diagnostics=None,
         stats=None, model=None, local_peaks=None, on_progress=None):
    """扫描一页识别图，返回模型单独发现的漏认候选；existing 中被确认的候选原地补充证据。

    existing: 传入模板/字体候选列表时会原地补充 confirmed/confidence 或强制复核标记；
    local_peaks: 模板补检诊断里的高分被拒峰，作为额外的局部疑点先交给模型确认；
    ask_scan/ask_confirm 可注入测试用解析后回调；diagnostics/stats 可选采集诊断。
    """
    stats = stats if stats is not None else {}
    for key in ("scanCalls", "confirmCalls", "proposals", "newCandidates", "confirmedExisting"):
        stats.setdefault(key, 0)
    # 向调用方的阶段进度回调报告本阶段内 0–100 的完成比例；回调失败不影响识谱。
    def emit_progress(fraction, stage):
        if on_progress is None:
            return
        try:
            on_progress(max(0, min(100, int(round(fraction)))), stage)
        except Exception:
            pass
    diagnostics = diagnostics if diagnostics is not None else []
    existing = existing if existing is not None else []
    interline = _number(data.get("interline"), 20.0) or 20.0
    regions = _regions(data, image.size)
    if not regions:
        return []
    stats["plannedTiles"] = len(regions)
    client = None
    if ask_scan is None:
        settings = _scan_settings()
        if settings is None:
            return []
        try:
            client = _client(settings, timeout=SCAN_TIMEOUT_SECONDS, max_retries=SCAN_RETRIES)
        except Exception as error:
            print(f"clef-model-scan disabled: {error}", file=sys.stderr)
            stats["failed"] = True
            return []
        model = model or settings[2]
        ask_scan = lambda png: _ask_scan(client, model, png)
        ask_confirm = lambda png: _ask_confirm(client, model, png)
    elif model is None:
        model = ""
    if ask_confirm is None:
        ask_confirm = lambda png: None
    stats["model"] = model or ""
    local_proposals = _local_proposals(data, local_peaks, interline)
    stats["localProposals"] = len(local_proposals)
    started = time.monotonic()
    scan_deadline = started + SCAN_BUDGET_SECONDS
    confirm_deadline = started + SCAN_BUDGET_SECONDS + CONFIRM_BUDGET_SECONDS
    try:
        proposals = []
        scan_tiles = regions[:MAX_SCAN_CALLS]
        for index, tile in enumerate(scan_tiles):
            if time.monotonic() >= scan_deadline:
                print("clef-model-scan skipped: scan time budget exhausted", file=sys.stderr)
                stats["budgetExhausted"] = True
                break
            box = tile["box"]
            stats["scanCalls"] += 1
            try:
                raw_detections = ask_scan(_tile_png(image, box))
            except Exception as error:
                print(f"clef-model-scan skipped: {error}", file=sys.stderr)
                stats["failed"] = True
                break
            # 瓦片初检占本阶段前 55%：每完成一个瓦片就推进一次，长扫描期间进度条不会停住。
            emit_progress(55 * (index + 1) / max(1, len(scan_tiles)), "clef-scan")
            if not isinstance(raw_detections, list):
                continue
            for raw in raw_detections:
                detection = _normalize_detection(raw)
                if detection is None:
                    diagnostics.append({"source": "vlm", "stage": "tile", "result": "invalid_detection"})
                    continue
                page_bbox = _map_bbox(detection["bbox"], box)
                x, y, w, h = _bbox_geometry(page_bbox)
                band = _band_for_point(tile["bands"], y, interline)
                if band is None:
                    diagnostics.append({"source": "vlm", "stage": "tile", "result": "outside_staff_vertical",
                                        "kind": detection["kind"], "confidence": round(detection["confidence"], 3),
                                        "x": round(x, 1), "y": round(y, 1), "w": round(w, 1), "h": round(h, 1)})
                    continue
                proposals.append({"kind": detection["kind"], "confidence": detection["confidence"],
                                  "bbox": page_bbox, "x": x, "y": y, "w": w, "h": h, "band": band})
        # 局部强峰排在前面先确认，避免被全行扫描的误报耗尽确认预算；
        # 重叠瓦片/局部峰重复看到同一谱号时按位置去重，只请求一次紧图确认。
        proposals.sort(key=lambda item: item["confidence"], reverse=True)
        # 按置信度统一排序，而不是把局部峰无条件排在全行提案前面：局部峰只是被拒模板峰，
        # 分数常在 0.50–0.60，若先消耗紧图确认预算（本轮 6 个误峰全回 no clef），像 x≈1399
        # 这类被模型以 0.96 看到的小号行中谱号就会因预算耗尽而被丢弃。全行高置信提案优先，
        # 预算还有剩余时再确认局部疑点（railgun 那种全行漏检仍能被局部峰兜住）。
        unique = []
        for proposal in sorted(local_proposals + proposals, key=lambda item: item["confidence"], reverse=True):
            if any(other["band"]["staff"] == proposal["band"]["staff"]
                   and abs(other["x"] - proposal["x"]) <= PROPOSAL_TOLERANCE * interline
                   and abs(other["y"] - proposal["y"]) <= PROPOSAL_TOLERANCE * interline
                   for other in unique):
                continue
            unique.append(proposal)
        stats["proposals"] = len(unique)
        new_candidates = []
        # 紧图确认占后 45%；按本轮最多会确认的提案数计，实际提前用完/跳过时由收尾补齐。
        expected_confirms = max(1, min(len(unique), MAX_CONFIRM_CALLS))
        def confirm_progress():
            emit_progress(55 + 45 * min(stats["confirmCalls"], expected_confirms) / expected_confirms, "clef-confirm")
        for proposal in unique:
            band = proposal["band"]
            kind, confidence = proposal["kind"], proposal["confidence"]
            x, y, w, h = proposal["x"], proposal["y"], proposal["w"], proposal["h"]
            reason = _precheck(proposal, band, interline, data.get("clefs") or [])
            if reason is not None:
                diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, reason, "tile"))
                continue
            matched = _match_existing(existing, band["staff"], x, y, interline)
            if matched is not None:
                if matched.get("confirmed"):
                    diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "already_confirmed", "tile"))
                    continue
                if stats["confirmCalls"] >= MAX_CONFIRM_CALLS or time.monotonic() >= confirm_deadline:
                    if time.monotonic() >= confirm_deadline:
                        stats["budgetExhausted"] = True
                    diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "confirm_budget_exhausted", "tile"))
                    continue
                box = _tight_box(proposal["bbox"], image.size, interline)
                if box is None:
                    diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "crop_failed", "tile"))
                    continue
                stats["confirmCalls"] += 1
                confirm_progress()
                try:
                    reply = ask_confirm(_tile_png(image, box))
                except Exception as error:
                    print(f"clef-model-scan confirm skipped: {error}", file=sys.stderr)
                    diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "confirm_failed", "confirm"))
                    continue
                if not reply or not reply.get("present"):
                    diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "confirm_no_clef", "confirm"))
                    continue
                if reply["confidence"] < CONFIRM_CONFIDENCE:
                    diagnostics.append(_diagnostic(band, reply["clef"], reply["confidence"], x, y, w, h, "confirm_low_confidence", "confirm"))
                    continue
                if reply["clef"] == matched.get("kind"):
                    matched["confirmed"] = True
                    matched["confidence"] = round(reply["confidence"], 3)
                    matched["model"] = model or ""
                    stats["confirmedExisting"] += 1
                    diagnostics.append(_diagnostic(band, kind, reply["confidence"], x, y, w, h, "existing_confirmed", "confirm"))
                else:
                    # 模型与本地候选种类冲突时只强制人工复核，不能直接否决或覆盖本地候选。
                    matched["force_review"] = True
                    diagnostics.append(_diagnostic(band, reply["clef"], reply["confidence"], x, y, w, h,
                                                   "existing_kind_conflict", "confirm", candidateKind=matched.get("kind")))
                continue
            if len(new_candidates) >= MAX_MODEL_CANDIDATES:
                diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "candidate_limit", "tile"))
                continue
            if stats["confirmCalls"] >= MAX_CONFIRM_CALLS or time.monotonic() >= confirm_deadline:
                if time.monotonic() >= confirm_deadline:
                    stats["budgetExhausted"] = True
                diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "confirm_budget_exhausted", "tile"))
                continue
            box = _tight_box(proposal["bbox"], image.size, interline)
            if box is None:
                diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "crop_failed", "tile"))
                continue
            stats["confirmCalls"] += 1
            confirm_progress()
            try:
                reply = ask_confirm(_tile_png(image, box))
            except Exception as error:
                print(f"clef-model-scan confirm skipped: {error}", file=sys.stderr)
                diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "confirm_failed", "confirm"))
                continue
            if not reply or not reply.get("present"):
                diagnostics.append(_diagnostic(band, kind, confidence, x, y, w, h, "confirm_no_clef", "confirm"))
                continue
            if reply["confidence"] < CONFIRM_CONFIDENCE:
                diagnostics.append(_diagnostic(band, reply["clef"], reply["confidence"], x, y, w, h, "confirm_low_confidence", "confirm"))
                continue
            if reply["clef"] != kind:
                diagnostics.append(_diagnostic(band, reply["clef"], reply["confidence"], x, y, w, h, "confirm_kind_mismatch", "confirm"))
                continue
            final_bbox = _map_bbox(reply["bbox"], box) if reply.get("bbox") else proposal["bbox"]
            # 紧图确认会返回更紧的包围框；瓦片初检的坐标偏差可能让它最初没匹配上同位置的
            # 模板/字体候选。回映后必须再对账一次：能匹配就只补充确认证据，不能再追加一条
            # VLM 候选，否则 merge 时会把 force_review 带回本地强候选，整段音符被误跳过。
            final_x, final_y, final_w, final_h = _bbox_geometry(final_bbox)
            matched_after = _match_existing(existing, band["staff"], final_x, final_y, interline)
            if matched_after is not None:
                if matched_after.get("confirmed"):
                    diagnostics.append(_diagnostic(band, reply["clef"], reply["confidence"],
                                                   final_x, final_y, final_w, final_h, "already_confirmed", "confirm"))
                elif reply["clef"] == matched_after.get("kind"):
                    matched_after["confirmed"] = True
                    matched_after["confidence"] = round(reply["confidence"], 3)
                    matched_after["model"] = model or ""
                    stats["confirmedExisting"] += 1
                    diagnostics.append(_diagnostic(band, reply["clef"], reply["confidence"],
                                                   final_x, final_y, final_w, final_h, "existing_confirmed", "confirm"))
                else:
                    matched_after["force_review"] = True
                    diagnostics.append(_diagnostic(band, reply["clef"], reply["confidence"],
                                                   final_x, final_y, final_w, final_h,
                                                   "existing_kind_conflict", "confirm",
                                                   candidateKind=matched_after.get("kind")))
                continue
            candidate = _build_model_candidate(data, band, kind, reply["confidence"], final_bbox, interline, model, diagnostics)
            if candidate is not None:
                new_candidates.append(candidate)
        kept = _dedupe_candidates(new_candidates, interline)
        stats["newCandidates"] = len(kept)
        emit_progress(100, "clef-done")
        return kept
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def scan_file(data, path, existing=None, ask_scan=None, ask_confirm=None, diagnostics=None,
              stats=None, model=None, local_peaks=None, on_progress=None):
    """pipeline 入口：从识别图读图并扫描；未启用或读图失败时返回空列表。"""
    if ask_scan is None and _scan_settings() is None:
        return []
    try:
        with Image.open(path) as image:
            return scan(data, image, existing=existing, ask_scan=ask_scan, ask_confirm=ask_confirm,
                        diagnostics=diagnostics, stats=stats, model=model, local_peaks=local_peaks,
                        on_progress=on_progress)
    except Exception as error:
        print(f"clef-model-scan skipped: {error}", file=sys.stderr)
        return []
