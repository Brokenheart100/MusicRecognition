"""Recover dashed octave spans beside Audiveris numeral candidates using OpenCV.

No pitch is inferred here. Audiveris owns staff/chord links and pitch calculation.
Evidence is retained for every accepted/rejected candidate; coordinates stay unchanged.
"""
import json
import hashlib
import math
from pathlib import Path
# 这个文件只做一件事：根据谱面上的虚线（八度线）判断某个音比谱面写的高/低一个八度。
# Audiveris 负责音高和谱表关系；这里不自己推音高，只把虚线翻译成八度偏移并保留证据。
# 为什么需要它：简谱用上下点表示八度，漏掉虚线会让同一个音标错八度。
# 生活类比：校对员发现书里漏了“高八度”注记，去原文找那根虚线确认，找不到就标待人工。
# 接受、拒绝、无法判断的候选都会写进证据文件，方便人工复核。


# 没装 OpenCV 时抛这个，提示去装依赖，而不是悄悄跳过八度恢复。
class OctaveRecoveryUnavailable(RuntimeError):
    # 错误码供 C# 侧分类和提示用。
    code = 'octave-recovery-unavailable'


# 有候选项但无法确定属于哪个谱表时抛这个，要求人工核对。
class OctaveEvidenceError(RuntimeError):
    code = 'octave-evidence-ambiguous'


# 同一符头同时落在方向相反的已确认八度线内；属于证据冲突，不是源文件损坏。
# 继承 ValueError 以兼容既有调用方对输入/证据冲突的捕获方式。
class OctaveConflictError(ValueError):
    code = 'octave-evidence-ambiguous'


OCTAVE_CONFLICT_PREFIX = 'conflicting-octave-shift:'
OCTAVE_RECOVERY_IGNORED_MODE = 'ignored-conflicts'


def ignore_octave_conflicts(data, reason='engine-conflict', applied=False):
    """临时降级：把八度冲突降为警告，保留当前八度值并继续产出整页标注。

    applied=True 表示已应用物理恢复结果，只容忍引擎的旧冲突标记；
    applied=False 表示保留引擎原生八度，不应用任何尚未确认的恢复结果。
    """
    unsupported = list(data.get('unsupported') or [])
    conflicts = list(dict.fromkeys(str(item) for item in unsupported if str(item).startswith(OCTAVE_CONFLICT_PREFIX)))
    data['unsupported'] = [item for item in unsupported if not str(item).startswith(OCTAVE_CONFLICT_PREFIX)]
    warnings = data.setdefault('warnings', [])
    for item in conflicts:
        warning = 'octave-conflict-ignored:' + item.rsplit(':', 1)[-1]
        if warning not in warnings:
            warnings.append(warning)
    marker = 'octave-recovery-ignored:' + reason
    if marker not in warnings:
        warnings.append(marker)
    data['octaveRecovery'] = {'mode': OCTAVE_RECOVERY_IGNORED_MODE, 'reason': reason,
                              'applied': bool(applied), 'conflicts': conflicts}
    return data


# 输入识别结果 JSON、识别用图片和输出路径，
# 产出八度修复清单：每条接受/拒绝的虚线及其证据。
# 这个函数不会改动 notes 数据，只写证据文件。
OCTAVE_RECOVERY_VERSION = 3
ALGORITHM = f"opencv-dashed-octaves-v{OCTAVE_RECOVERY_VERSION}"
# 自动发现只处理“引擎一个八度候选都没导出”的页面中的高置信长虚线（8va/8vb）：
# 数字 8 的连通域必须有两个空心孔；虚线至少 24 段、跨 30 个行距、距谱表 2–5 个行距。
AUTO_MIN_DASHES = 24
AUTO_MIN_SPAN_INTERLINES = 30.0
AUTO_MIN_STAFF_DISTANCE = 2.0
AUTO_MAX_STAFF_DISTANCE = 5.0


def _dash_runs(np, row):
    """返回一行二值像素里的连续墨迹段 (start, end)，包含端点。"""
    values = row.astype(np.int8)
    changes = np.diff(np.concatenate(([0], values, [0])))
    starts = np.where(changes == 1)[0]
    ends = np.where(changes == -1)[0] - 1
    return list(zip(starts.tolist(), ends.tolist()))


def _find_octave_numeral(cv2, mask, start, line_y, il):
    """在虚线左端附近找带两个空心孔的“8”数字字形；找不到就不自动接受。"""
    height, width = mask.shape
    x0 = max(0, int(round(start - 3.0 * il)))
    x1 = min(width, int(round(start + 0.5 * il)))
    y0 = max(0, int(round(line_y - 2.0 * il)))
    y1 = min(height, int(round(line_y + 2.0 * il)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    roi = mask[y0:y1, x0:x1].astype("uint8")
    count, labels, stats, _ = cv2.connectedComponentsWithStats(roi, 8)
    best = None
    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        if not (0.8 * il <= h <= 2.4 * il and 0.3 * il <= w <= 1.8 * il):
            continue
        if not (0.25 <= w / max(1, h) <= 1.8 and area >= 0.12 * il * il):
            continue
        component = (labels == index).astype("uint8")
        contours, hierarchy = cv2.findContours(component, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        holes = sum(1 for item in hierarchy[0] if item[3] != -1) if hierarchy is not None else 0
        if holes < 2:
            continue
        if best is None or area > best["area"]:
            best = {"x": x0 + x, "y": y0 + y, "w": w, "h": h, "area": area, "holes": holes}
    return best


def _discover_octave_spans(cv2, np, mask, data, il):
    """当引擎没有导出任何八度候选时，从谱表上/下方的长虚线 + 数字 8 发现八度范围。

    只做保守兜底：虚线在谱表上方 2–5 个行距（ALTA）或下方 2–5 个行距（BASSA），
    至少 24 段短划、跨度至少 30 个行距，且左端有带两个空心孔的数字 8；无法唯一归属到
    一条谱表则跳过。命中结果仍交给 apply_to_notes 与 pitch_validation 做统一校验。
    """
    height, width = mask.shape
    dash_width = (max(3, int(round(il * 0.28))), int(math.ceil(il * 0.85)))
    dash_gap = (max(2, int(math.floor(il * 0.15))), int(math.ceil(il * 0.85)))
    raw = []
    for staff in data.get("staves") or []:
        top_values = staff.get("top") or []
        bottom_values = staff.get("bottom") or []
        if not top_values or not bottom_values or staff.get("left") is None or staff.get("right") is None:
            continue
        top = sum(float(value) for value in top_values) / len(top_values)
        bottom = sum(float(value) for value in bottom_values) / len(bottom_values)
        left = int(max(0, float(staff["left"]) + il))
        right = int(min(width, float(staff["right"]) - il))
        if right - left < AUTO_MIN_SPAN_INTERLINES * il:
            continue
        for kind in ("ALTA", "BASSA"):
            if kind == "ALTA":
                ya = max(0, int(round(top - AUTO_MAX_STAFF_DISTANCE * il)))
                yb = min(height - 1, int(round(top - AUTO_MIN_STAFF_DISTANCE * il)))
            else:
                ya = max(0, int(round(bottom + AUTO_MIN_STAFF_DISTANCE * il)))
                yb = min(height - 1, int(round(bottom + AUTO_MAX_STAFF_DISTANCE * il)))
            for y in range(ya, yb + 1):
                chain = []
                for start, end in _dash_runs(np, mask[y, left:right]):
                    start += left
                    end += left
                    width_run = end - start + 1
                    if not (dash_width[0] <= width_run <= dash_width[1]):
                        chain = []
                        continue
                    if chain and dash_gap[0] <= start - chain[-1][1] - 1 <= dash_gap[1]:
                        chain.append((start, end))
                    else:
                        chain = [(start, end)]
                    if len(chain) >= AUTO_MIN_DASHES:
                        span = chain[-1][1] - chain[0][0] + 1
                        if span >= AUTO_MIN_SPAN_INTERLINES * il:
                            raw.append({"srcStaff": staff.get("id"), "zone": kind, "y": y,
                                        "start": chain[0][0], "end": chain[-1][1],
                                        "dashes": len(chain), "span": span,
                                        "ink": sum(end - start + 1 for start, end in chain)})
    raw.sort(key=lambda item: (-item["dashes"], -item["span"], item["y"]))
    kept = []
    for item in raw:
        if any(abs(item["y"] - other["y"]) <= 0.4 * il
               and not (item["end"] < other["start"] - il or item["start"] > other["end"] + il)
               for other in kept):
            continue
        kept.append(item)
    spans = []
    for item in kept:
        center_x = (item["start"] + item["end"]) / 2.0
        matches = []
        for staff in data.get("staves") or []:
            top_values = staff.get("top") or []
            bottom_values = staff.get("bottom") or []
            if not top_values or not bottom_values:
                continue
            if not float(staff["left"]) - il <= item["start"] <= float(staff["right"]) + il:
                continue
            fraction = (center_x - staff["left"]) / max(1, staff["right"] - staff["left"])
            top = staff["top"][0] + fraction * (staff["top"][1] - staff["top"][0])
            bottom = staff["bottom"][0] + fraction * (staff["bottom"][1] - staff["bottom"][0])
            if AUTO_MIN_STAFF_DISTANCE * il <= top - item["y"] <= AUTO_MAX_STAFF_DISTANCE * il:
                matches.append((top - item["y"], staff, "ALTA"))
            if AUTO_MIN_STAFF_DISTANCE * il <= item["y"] - bottom <= AUTO_MAX_STAFF_DISTANCE * il:
                matches.append((item["y"] - bottom, staff, "BASSA"))
        if len(matches) != 1:
            continue
        distance, staff, kind = matches[0]
        numeral = _find_octave_numeral(cv2, mask, item["start"], item["y"], il)
        if numeral is None:
            continue
        x1 = max(0, min(numeral["x"], item["start"]) - int(round(0.2 * il)))
        x2 = int(min(item["end"], float(staff["right"])))
        covered = [note for note in data.get("notes") or []
                   if note.get("staff") == staff.get("id") and x1 <= float(note.get("chordX", -1)) <= x2]
        if not covered:
            continue
        spans.append({"staff": staff.get("id"), "kind": kind, "x1": int(x1), "x2": x2,
                      "y": int(item["y"]), "hasHook": False, "value": 8,
                      "dashCount": int(item["dashes"]),
                      "inkDensity": round(item["ink"] / max(1, item["span"]), 4),
                      "staffDistance": round(distance, 2), "detectedBy": "dashed-line-numeral",
                      "numeralBounds": [numeral["x"], numeral["y"], numeral["w"], numeral["h"]],
                      "numeralHoles": numeral["holes"]})
    return spans

def recover(notes_path: Path, image_path: Path, output_path: Path):
    data = json.loads(notes_path.read_text(encoding="utf-8"))
    # 结果里记录算法版本、源图哈希、接受的修复和被拒的候选。
    result = {"algorithm": ALGORITHM, "version": OCTAVE_RECOVERY_VERSION, "interline": data["interline"],
        "sourceRasterSha256": hashlib.sha256(image_path.read_bytes()).hexdigest(), "repairs": [], "rejected": []}
    # 候选项来自 Audiveris 导出的“数字旁虚线位置”。
    candidates = data.get("octaveShifts", [])
    try:
        import cv2
    except ImportError as error:
        # 没有候选且没有 OpenCV：保持原来的无操作行为；有候选却缺 OpenCV 才报不可用。
        if candidates:
            raise OctaveRecoveryUnavailable('Install scripts/setup/requirements-opencv.txt to recover octave lines') from error
        output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    import numpy as np
    image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        if candidates:
            raise ValueError("Cannot read octave evidence raster")
        output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    # 灰度低于 160 视为有墨水，得到黑白前景掩码。
    mask = (image < 160).astype("uint8")
    height, width = mask.shape
    il = data["interline"]
    if candidates:
        # 逐个候选：只检查它右侧、上下约 ±0.7 倍行距的细长区域。
        for candidate in candidates:
            x, y, w, h = candidate["bounds"]
            center = y + h / 2
            x0, y0 = max(0, x + w), max(0, round(center - il * .7))
            y1 = min(height, round(center + il * .7) + 1)
            roi = mask[y0:y1, x0:]
            # Close the gaps between printed dashes, then inspect the original ink runs.
            # 先横向闭运算把虚线的小缝隙连起来，方便找出整条线。
            closed = cv2.morphologyEx(roi, cv2.MORPH_CLOSE, np.ones((1, max(3, round(il * 2))), np.uint8))
            matches = []
            # 逐行找连通段；离候选超过 4 倍行距或短于 2 倍行距的不算。
            for row, line in enumerate(closed):
                _, _, stats, _ = cv2.connectedComponentsWithStats(line[None, :])
                for left, _, length, _, _ in stats[1:]:
                    if left > il * 4 or length < il * 2:
                        continue
                    # 回到未闭运算的原图数短划，避免把连续实线误判成虚线。
                    original = roi[row:row+1, left:left+length]
                    _, _, runs, _ = cv2.connectedComponentsWithStats(original)
                    # 长度在 0.2~1.3 倍行距之间才算一根短划。
                    dash_count = sum(il * .2 <= run[2] <= il * 1.3 for run in runs[1:])
                    density = float(original.mean())
                    # 至少 2 根短划、墨水密度 18%~70% 才像八度虚线。
                    if dash_count >= 2 and .18 <= density <= .7:
                        matches.append((dash_count * il - abs(y0 + row - center), x0 + left + length - 1, y0 + row, dash_count, density))
            # 找不到虚线证据就记为“拒绝”，并写明原因。
            if not matches:
                result["rejected"].append({"id": candidate["id"], "reason": "no-dashed-line-evidence"})
                continue
            # 多行都能匹配时，选证据最强的一行（短划多、离候选中心近）。
            _, end, line_y, count, density = max(matches)
            # A real end hook disambiguates a span between two systems/staves.
            # 再看虚线末端有没有“钩子”（上下折的短线），判断它指向哪个谱表。
            radius = max(2, round(il * .4))
            vertical_roi = mask[max(0, line_y-round(il*1.5)):min(height, line_y+round(il*1.5)+1), max(0, end-radius):min(width, end+round(il*1.5)+1)]
            # 竖向开运算只保留竖直笔画，正好能提出钩子。
            vertical = cv2.morphologyEx(vertical_roi, cv2.MORPH_OPEN, np.ones((max(3, round(il*.5)), 1), np.uint8))
            _, _, hooks, _ = cv2.connectedComponentsWithStats(vertical)
            # 钩子向上记 +1、向下记 -1；没有钩子记 0，表示方向未知。
            hook_direction = 0
            origin_y = max(0, line_y-round(il*1.5))
            # 钩子高度要在 0.5~2 倍行距之间，且明显偏上或偏下才算有效。
            for hx, hy, hw, hh, area in hooks[1:]:
                top, bottom = origin_y + hy, origin_y + hy + hh - 1
                if top <= line_y + il*.4 and bottom >= line_y - il*.4 and il*.5 <= hh <= il*2:
                    up, down = line_y-top, bottom-line_y
                    if abs(down-up) >= il*.4:
                        hook_direction = 1 if down > up else -1
                        end = int(max(0, end-radius) + hx + hw//2)
            # 逐个谱表判断：虚线在谱表上方可能是 ALTA（高八度），下方可能是 BASSA。
            targets = []
            for staff in data["staves"]:
                # 谱表边界可能是斜的，按 x 线性插值算出该位置的上下边界。
                fraction = (x-staff["left"]) / max(1, staff["right"]-staff["left"])
                top = staff["top"][0] + fraction * (staff["top"][1]-staff["top"][0])
                bottom = staff["bottom"][0] + fraction * (staff["bottom"][1]-staff["bottom"][0])
                if not staff["left"]-il <= x <= staff["right"]+il:
                    continue
                if line_y < top-il*.2 and hook_direction >= 0:
                    targets.append((top-line_y, staff, "ALTA"))
                if line_y > bottom+il*.2 and hook_direction <= 0:
                    targets.append((line_y-bottom, staff, "BASSA"))
            # 找不到能对上的谱表：先写证据，再报错转人工。
            if not targets:
                result['unresolved'] = [{'id': candidate['id'], 'reason': 'no-compatible-staff', 'bounds': candidate['bounds'], 'lineY': int(line_y)}]
                output_path.write_text(json.dumps(result, indent=2), encoding='utf-8')
                raise OctaveEvidenceError(f"八度线候选 {candidate['id']} 无法确定所属谱表，尚未生成标注。")
            # 选距离最近、且方向说得通的谱表。
            distance, staff, kind = min(targets, key=lambda item: item[0])
            # 超过 12 倍行距说明离谱表太远，多半是页眉文字而不是八度线。
            if distance > il * 12:
                # Header text can contain numeral-like glyphs and many short ink
                # runs. Such a candidate is not a verified octave span. Reject
                # only the far-above-first-staff, hookless header case; retain
                # strict failure for other ambiguous lines and real end hooks.
                first_top = min(min(s['top']) for s in data['staves'])
                # 特例：页眉处、没有钩子且远在第一个谱表之上的候选，直接拒绝。
                if hook_direction == 0 and y+h <= first_top-il*12 and line_y < first_top-il*12:
                    result['rejected'].append({'id': candidate['id'], 'reason': 'header-outside-staff-region',
                        'bounds': candidate['bounds'], 'lineY': int(line_y), 'nearestStaff': staff['id'],
                        'staffDistance': float(distance), 'maximumStaffDistance': il*12,
                        'hasHook': False, 'dashCount': int(count), 'inkDensity': round(density, 4)})
                    continue
                # 其他“太远”情况保留为待人工，不冒险自动接受。
                result['unresolved'] = [{'id': candidate['id'], 'reason': 'staff-too-far', 'bounds': candidate['bounds'],
                    'lineY': int(line_y), 'nearestStaff': staff['id'], 'staffDistance': float(distance),
                    'maximumStaffDistance': il*12, 'hasHook': hook_direction != 0}]
                output_path.write_text(json.dumps(result, indent=2), encoding='utf-8')
                raise OctaveEvidenceError(f"八度线候选 {candidate['id']} 距谱表 {distance:.1f} 像素，超过可验证范围 {il*12} 像素，需人工核对。")
            # 接受时记录完整证据：谱表、方向、起止 x、是否有钩子、短划数和密度。
            result["repairs"].append({"id": candidate["id"], "staff": staff["id"], "kind": kind,
                "x1": x, "x2": int(min(end, staff["right"])), "y": int(line_y),
                "hasHook": hook_direction != 0, "value": candidate["value"],
                "dashCount": int(count), "inkDensity": round(density, 4), "staffDistance": round(distance, 2)})
    else:
        # 引擎一个八度候选都没导出（例如 Audiveris 认出 OTTAVA ALTA 但 No chord linked 后丢弃）时，
        # 才从清晰的长虚线和数字 8 兜底发现；已有引擎候选的页面继续走原来的保守路径。
        for index, span in enumerate(_discover_octave_spans(cv2, np, mask, data, il), start=1):
            item = dict(span)
            item["id"] = f"auto-octave-{index}"
            result["repairs"].append(item)
    output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


# 把修复清单落到每个音符上：只有 chordX 落在某条已确认虚线的 x 范围内，才改八度。
# 返回改好的数据；evidence 只读，不会被修改。
def apply_to_notes(data, evidence):
    """Translate written to sounding octaves only inside verified physical spans."""
    for note in data["notes"]:
        # 先保存引擎原本的八度偏移，后面的校验还要用这个值。
        note["nativeOctaveShift"] = note["octaveShift"]
        # 找出覆盖这个符头的所有已确认虚线区间。
        spans = [span for span in evidence["repairs"] if span["staff"] == note["staff"] and span["x1"] <= note["chordX"] <= span["x2"]]
        # 每 7 个数字音级算一个八度，ALTA 加、BASSA 减。
        shifts = {(span["value"]-1)//7 * (1 if span["kind"] == "ALTA" else -1) for span in spans}
        # 同一个符头被两条方向矛盾的线覆盖，无法判断；由调用方决定降级还是失败。
        if len(shifts) > 1:
            raise OctaveConflictError(f"Conflicting octave spans for head {note['interId']}")
        # 实际发声音高 = 谱面写出的八度 + 恢复出的偏移。
        note["octaveShift"] = next(iter(shifts), 0)
        note["octave"] = note["writtenOctave"] + note["octaveShift"]
    # 被拒或没找到线的候选转成警告，前端可提示重点检查。
    data["warnings"] += [f"octave-candidate-without-line:{item['id']}" if item['reason'] == 'no-dashed-line-evidence'
                         else f"octave-candidate-rejected:{item['id']}:{item['reason']}" for item in evidence["rejected"]]
    # 证据整体挂回数据，校验和导出时能追溯。
    data["octaveRepair"] = evidence
    return data

