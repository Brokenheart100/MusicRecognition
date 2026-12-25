"""Template extraction and multi-scale matching for visual clef scanning."""
from __future__ import annotations

from clef.review import engine_kind
from clef.scan_geometry import (
    MAX_PER_TEMPLATE,
    SCALES,
    SCORE_MIN,
    TEMPLATE_FALLBACK_GRADE,
    TEMPLATE_GRADE,
    TEMPLATE_GRADE_MARGIN,
    _append_candidate,
    _dedupe,
    _diagnostic,
    _number,
    staff_bands,
)

try:  # OpenCV 是可选依赖；没装时整页扫描自动跳过，不影响基础识谱。
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - 只在没装 OpenCV 的环境走到
    cv2 = None
    np = None

def available():
    """OpenCV 装好才做视觉扫描；返回 False 时调用方应静默跳过。"""
    return cv2 is not None and np is not None

def templates(data, gray):
    """用本页高把握谱号做模板；模板自带行线和背景，匹配时对位置更敏感。

    优先只取 grade≥0.65 的高把握谱号；整页一个都没有时（某些字体页的引擎谱号 grade
    整体偏低），才回退到 grade≥0.50 的引擎谱号，避免模板补检静默失效。只要存在任意
    高把握模板就不回退，保持原有的保守行为。
    """
    height, width = gray.shape[:2]

    def collect(minimum_grade):
        items = []
        for clef in data.get("clefs") or []:
            kind = engine_kind(clef.get("shape"))
            # 覆盖表目前只支持高音/低音谱号；C 谱号不要生成无法应用的候选。
            if kind not in {"treble", "bass"}:
                continue
            grade = _number(clef.get("grade"))
            if grade < minimum_grade:
                continue
            x, y = _number(clef.get("x")), _number(clef.get("y"))
            w, h = _number(clef.get("w")), _number(clef.get("h"))
            if w < 8 or h < 8:
                continue
            left = max(0, int(round(x - w / 2.0)))
            right = min(width, int(round(x + w / 2.0)))
            top = max(0, int(round(y - h / 2.0)))
            bottom = min(height, int(round(y + h / 2.0)))
            patch = gray[top:bottom, left:right]
            if patch.shape[0] < 8 or patch.shape[1] < 8:
                continue
            items.append({"kind": kind, "grade": grade, "image": patch, "w": patch.shape[1], "h": patch.shape[0]})
        return items

    result = collect(TEMPLATE_GRADE) or collect(TEMPLATE_FALLBACK_GRADE)
    # 同种谱号若已有明显更可靠的模板，低分模板在原生尺度容易把符头误匹配成谱号。
    best_grade = {}
    for item in result:
        best_grade[item["kind"]] = max(best_grade.get(item["kind"], 0.0), item["grade"])
    result = [item for item in result
              if item["grade"] >= best_grade[item["kind"]] - TEMPLATE_GRADE_MARGIN]
    # 同一页的同类谱号通常重复出现；按种类和尺寸聚类，只保留最高分代表。
    tolerance = max(2, round(_number(data.get("interline"), 20.0) * 0.15))
    deduped = []
    for item in sorted(result, key=lambda item: item["grade"], reverse=True):
        if any(item["kind"] == kept["kind"]
               and abs(item["w"] - kept["w"]) <= tolerance
               and abs(item["h"] - kept["h"]) <= tolerance
               for kept in deduped):
            continue
        deduped.append(item)
    return deduped

def _match(gray, data, diagnostics=None):
    """在每条谱表带里做多尺度模板匹配，返回去重后的候选。"""
    if cv2 is None or np is None:
        return []
    interline = _number(data.get("interline"), 20.0) or 20.0
    patches = templates(data, gray)
    if not patches:
        return []
    found = []
    for band in staff_bands(data):
        region = gray[band["y0"]:band["y1"], band["x0"]:band["x1"]]
        if region.size == 0:
            continue
        for patch in patches:
            for scale in SCALES:
                tw = max(8, int(round(patch["w"] * scale)))
                th = max(8, int(round(patch["h"] * scale)))
                if tw >= region.shape[1] or th >= region.shape[0]:
                    continue
                resized = cv2.resize(patch["image"], (tw, th), interpolation=cv2.INTER_AREA)
                result = cv2.matchTemplate(region, resized, cv2.TM_CCOEFF_NORMED)
                result = np.nan_to_num(result, nan=-1.0)
                for peak in range(MAX_PER_TEMPLATE):
                    _, score, _, loc = cv2.minMaxLoc(result)
                    x = band["x0"] + loc[0] + tw / 2.0
                    y = band["y0"] + loc[1] + th / 2.0
                    if score < SCORE_MIN:
                        if diagnostics is not None and peak == 0:
                            diagnostics.append(_diagnostic(band, patch["kind"], score, x, y, tw, th, "below_score_min", scale))
                        break
                    _append_candidate(found, data, band, patch["kind"], score, x, y, tw, th, interline, diagnostics, scale)
                    # 把这个峰周围压掉，继续找同一条带里的下一个谱号。
                    sx0 = max(0, loc[0] - tw // 2)
                    sx1 = min(result.shape[1], loc[0] + tw // 2)
                    sy0 = max(0, loc[1] - th // 2)
                    sy1 = min(result.shape[0], loc[1] + th // 2)
                    result[sy0:sy1, sx0:sx1] = -1.0
    return _dedupe(found, interline)
