"""找漏认的印刷谱号：模板匹配找候选，模型可选确认，高置信候选交给导出器重算音高。

现有 clef_review 只能复核“引擎已经认出来的谱号”；如果行中的换谱号整个漏认，
它就没有候选可查。这里反过来，从识别图里找所有像谱号的位置，再和引擎结果对账：
- 同一位置已有谱号：正常，交给 clef_review 继续抽查。
- 同一位置引擎没有谱号：记为 clef-missing，识别阶段直接拦下，不生成错简谱。
- 模板匹配是图像证据，不是乐理推断；没有足够证据时只提示、不改音高。
"""
import io
import sys

from PIL import Image

from clef_review import _ask, _client, _settings, engine_kind

try:  # OpenCV 是可选依赖；没装时整页扫描自动跳过，不影响基础识谱。
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - 只在没装 OpenCV 的环境走到
    cv2 = None
    np = None

# 警告前缀和阈值集中在这里，前端和测试按这些常量对齐。
PREFIX = "clef-missing:"
CORRECTED_PREFIX = "clef-corrected:"
SCORE_MIN = 0.60
TEMPLATE_GRADE = 0.65
AUTO_FIX_SCORE = 0.70
CONFIRM_CONFIDENCE = 0.85
MAX_PER_TEMPLATE = 8
MAX_CANDIDATES = 40
NOTEHEAD_OVERLAP = 0.25
MIN_CLEF_HEIGHT = 2.2
MAX_CLEF_HEIGHT = 7.5
CLEF_CENTER_TOLERANCE = 0.60
TEMPLATE_GRADE_MARGIN = 0.05
SCALES = (0.65, 0.75, 0.85, 0.95, 1.0, 1.05, 1.15)
VERSION = 2
KIND_NAMES = {"treble": "高音谱号", "bass": "低音谱号", "alto": "中音谱号", "tenor": "次中音谱号", "baritone": "上低音谱号"}


def available():
    """OpenCV 装好才做视觉扫描；返回 False 时调用方应静默跳过。"""
    return cv2 is not None and np is not None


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


def templates(data, gray):
    """用本页高把握谱号做模板；模板自带行线和背景，匹配时对位置更敏感。"""
    height, width = gray.shape[:2]
    result = []
    for clef in data.get("clefs") or []:
        kind = engine_kind(clef.get("shape"))
        # 覆盖表目前只支持高音/低音谱号；C 谱号不要生成无法应用的候选。
        if kind not in {"treble", "bass"}:
            continue
        grade = _number(clef.get("grade"))
        if grade < TEMPLATE_GRADE:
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
        result.append({"kind": kind, "grade": grade, "image": patch, "w": patch.shape[1], "h": patch.shape[0]})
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


def _measure_at(data, staff_id, x):
    """谱号落在哪个小节：取同一谱表里横向位置在它之后的第一个音符。"""
    notes = [note for note in data.get("notes") or [] if note.get("staff") == staff_id and note.get("measure") is not None]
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


def _has_notes_after(data, staff, x, interline):
    """候选之后同谱表是否还有音符；没有就说明它不影响本行音高。"""
    for note in data.get("notes") or []:
        if int(note.get("staff", -1)) != staff:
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
    if not (0.35 * h <= w <= 1.2 * h):
        return reject("width_out_of_range")
    if not (band["left"] - interline <= x <= band["right"] + interline):
        return reject("outside_staff_horizontal")
    if _near_known(data.get("clefs") or [], band["staffInPart"], x, y, interline):
        return reject("near_known_clef")
    # 有完整包围盒时按与符头的实际重叠面积过滤；只有缺几何信息才退回中心距离。
    if _near_notehead(data, band["staff"], x, interline, y=y, w=w, h=h):
        return reject("near_notehead")
    # 行尾提示谱号后面没有本行音符；只有下一系统已有自己的谱号时才跳过，
    # 否则保留候选按“证据不足”拦下，避免把下一系统的音高悄悄读错。
    if not _has_notes_after(data, band["staff"], x, interline) and _next_system_has_clef(data, band, interline):
        return reject("courtesy_clef")
    measure = _measure_at(data, band["staff"], x)
    if measure is None:
        return reject("no_measure")
    found.append({
        "measure": measure, "staff": band["staff"], "staffInPart": band["staffInPart"],
        "kind": kind, "score": round(float(score), 3), "x": round(float(x), 1),
        "y": round(float(y), 1), "w": round(float(w), 1), "h": round(float(h), 1),
        "confirmed": False, "confidence": 0.0,
    })
    if diagnostics is not None:
        diagnostics.append(_diagnostic(band, kind, score, x, y, w, h, "accepted", scale))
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


def needs_model(candidate):
    """只有本地证据不够、但还没到硬失败线的候选才值得问模型。

    高置信候选已经能被 fixable() 直接修正，再问模型既多一次请求，也可能被
    模型误否；低于 SCORE_MIN 的候选连候选资格都没有，同样不交给模型。
    """
    score = _number(candidate.get("score"))
    return SCORE_MIN <= score < AUTO_FIX_SCORE


def confirm(candidates, data, image, ask):
    """让模型复核灰区候选；模型只能确认，不能抹掉候选。

    模型否决、种类不符、置信度不足或裁图失败时，候选仍以未确认状态保留，
    由 should_fail() 拦下整页；否则候选一消失，页面就会拿错谱号静默导出。
    """
    kept = []
    for candidate in candidates:
        if not needs_model(candidate):
            kept.append(candidate)
            continue
        box = _crop_candidate(data, image, candidate)
        if box is None:
            kept.append(candidate)
            continue
        buffer = io.BytesIO()
        image.crop(box).save(buffer, format="PNG")
        try:
            reply = ask(buffer.getvalue())
        except Exception as error:  # 网络失败不能拖垮识别；保留未确认候选交给阈值判断。
            print(f"clef-scan confirm skipped: {error}", file=sys.stderr)
            kept.append(candidate)
            continue
        if not reply:
            kept.append(candidate)
            continue
        if not reply.get("present") or reply.get("clef") != candidate["kind"]:
            kept.append(candidate)
            continue
        confidence = _number(reply.get("confidence"))
        if confidence < CONFIRM_CONFIDENCE:
            kept.append(candidate)
            continue
        candidate["confirmed"] = True
        candidate["confidence"] = round(confidence, 3)
        kept.append(candidate)
    return kept


def scan(data, image, ask=None, confirm_candidates=True, diagnostics=None):
    """扫描一页识别图，返回引擎漏认的谱号候选（不改 data、不改音高）。

    diagnostics 为可选列表；传入时记录每个模板/尺度峰值的接受或拒绝原因。
    """
    if not available():
        return []
    if cv2 is None or np is None:
        return []
    gray = np.asarray(image.convert("L"))
    found = _match(gray, data, diagnostics)
    if not found:
        return []
    client = None
    if confirm_candidates and ask is None:
        settings = _settings()
        if settings is not None:
            try:
                client = _client(settings)
                ask = lambda png: _ask(client, settings[2], png)
            except Exception as error:  # SDK 缺失或配置错误时，仍保留本地视觉候选。
                print(f"clef-scan confirm disabled: {error}", file=sys.stderr)
    try:
        if confirm_candidates and ask is not None:
            found = confirm(found, data, image, ask)
    finally:
        if client is not None:
            client.close()
    return found


def scan_file(data, path, ask=None, diagnostics=None):
    """pipeline 入口：从识别图读图并扫描；OpenCV 缺失时返回空列表。"""
    if not available():
        return []
    try:
        with Image.open(path) as image:
            return scan(data, image, ask, diagnostics=diagnostics)
    except Exception as error:  # 扫描是保护性检查，读图失败至少不要让异常伪装成识别错误。
        print(f"clef-scan skipped: {error}", file=sys.stderr)
        return []


def fixable(item):
    """够不够格自动重算：模型确认过，或模板匹配达到自动修正阈值。"""
    if item.get("force_review"):
        return False
    return bool(item.get("confirmed")) or _number(item.get("score")) >= AUTO_FIX_SCORE


def correctable(candidates):
    """可以自动按补认谱号重算音高的候选。"""
    return [item for item in candidates or [] if fixable(item)]


def uncorrectable(candidates):
    """证据不足、不能自动改音高的候选。"""
    return [item for item in candidates or [] if not fixable(item)]


def suppress_uncertain_notes(data, candidates):
    """给证据不足谱号影响范围内的音符打 skipLabel，返回本次跳过的音符数。

    不确定的谱号只影响它之后的音符；从候选横坐标之后开始，到同一谱表下一个
    已知谱号之前为止。这些音符保留在 notes 里供音高对账，但不打简谱标注。
    """
    uncertain = [item for item in candidates or [] if not fixable(item)]
    if not uncertain:
        return 0
    interline = _number(data.get("interline"), 20.0) or 20.0
    staves = {int(staff["id"]): staff for staff in data.get("staves") or [] if staff.get("id") is not None}
    notes = data.get("notes") or []
    total = 0
    for item in uncertain:
        staff_id = int(item.get("staff", -1))
        x = _number(item.get("x"))
        next_clef_x = None
        staff = staves.get(staff_id)
        if staff:
            top = staff.get("top") or []
            bottom = staff.get("bottom") or []
            if top and bottom:
                center_y = (sum(_number(value) for value in top) / len(top)
                            + sum(_number(value) for value in bottom) / len(bottom)) / 2.0
                for known in data.get("clefs") or []:
                    if int(known.get("staffInPart", -1)) != int(item.get("staffInPart", -1)):
                        continue
                    if abs(_number(known.get("y")) - center_y) > 3.0 * interline:
                        continue
                    known_x = _number(known.get("x"))
                    if known_x > x + 0.25 * interline and (next_clef_x is None or known_x < next_clef_x):
                        next_clef_x = known_x
        skipped = 0
        for note in notes:
            if int(note.get("staff", -1)) != staff_id:
                continue
            note_x = _number(note.get("chordX"))
            if note_x <= x + 0.25 * interline:
                continue
            if next_clef_x is not None and note_x >= next_clef_x - 0.25 * interline:
                continue
            if note.get("skipLabel"):
                continue
            note["skipLabel"] = True
            skipped += 1
        item["skipped"] = skipped
        total += skipped
    return total


def should_fail(candidates):
    """只要有一处漏认谱号无法可靠修正，就不生成简谱，避免静默错音。"""
    return bool(uncorrectable(candidates))


def should_correct(candidates):
    """是否存在可以带覆盖表重新导出的候选。"""
    return bool(correctable(candidates))


def override_spec(candidates):
    """把可修正候选拼成 ExportNotes 读取的 staff:x:kind;... 覆盖表。"""
    return ";".join(f"{item['staff']}:{_number(item['x']):.1f}:{item['kind']}" for item in correctable(candidates))


def warnings(candidates):
    """把候选写成结构化警告；能自动修的用 clef-corrected，修不了的用 clef-missing。"""
    result = []
    for item in candidates or []:
        prefix = CORRECTED_PREFIX if fixable(item) else PREFIX
        skipped = f";skipped={int(item.get('skipped', 0))}" if "skipped" in item else ""
        result.append(
            prefix + f"measure={item['measure']};staff={item['staffInPart']};kind={item['kind']};"
            + f"score={item['score']:.3f};confirmed={1 if item.get('confirmed') else 0}" + skipped
        )
    return result


def describe(candidates):
    """给失败卡片用的人话：点出小节、谱表、谱号种类和证据强度。"""
    if not candidates:
        return "引擎漏认了印刷谱号，但证据不足，无法自动定位"
    parts = []
    for item in candidates[:2]:
        name = KIND_NAMES.get(item["kind"], item["kind"])
        evidence = f"模板匹配 {item['score']:.2f}"
        if item.get("confirmed"):
            evidence += f"，模型确认 {item['confidence']:.2f}"
        parts.append(f"第{item['measure']}小节第{item['staffInPart'] + 1}谱表 {name}（{evidence}）")
    tail = "；".join(parts)
    if len(candidates) > 2:
        tail += f"等 {len(candidates)} 处"
    return f"引擎漏认了印刷谱号：{tail}。这些位置前后的音高可能整段不对，本页暂不生成简谱。"
