"""谱号时间轴证据构建：合并引擎谱号、视觉候选与人工事件。

规范化与校验由 clef.timeline_model 提供；本模块只负责生成证据时间轴。
"""
import copy

from clef.review import engine_kind
from clef.timeline_model import (
    CLEF_RULE_VERSION,
    CLEF_TIMELINE_SCHEMA_VERSION,
    _finalize_timeline,
    _number,
)

def staff_mapping(data):
    """staff id -> staffInPart；以实际有音符的谱表为准。"""
    mapping = {}
    for note in data.get("notes") or []:
        staff = note.get("staff")
        part = note.get("staffInPart")
        if staff is None or part is None:
            continue
        mapping.setdefault(int(staff), int(part))
    return mapping


def _staff_geometry(data, mapping):
    rows = {}
    for staff in data.get("staves") or []:
        sid = staff.get("id")
        if sid is None or int(sid) not in mapping:
            continue
        top = staff.get("top") or []
        bottom = staff.get("bottom") or []
        if not top or not bottom:
            continue
        top_y = sum(_number(v) for v in top) / len(top)
        bottom_y = sum(_number(v) for v in bottom) / len(bottom)
        rows[int(sid)] = {
            "system": int(staff["system"]) if staff.get("system") is not None else None,
            "staff": int(sid),
            "staffInPart": mapping[int(sid)],
            "left": _number(staff.get("left"), 0.0),
            "right": _number(staff.get("right"), 0.0),
            "centerY": (top_y + bottom_y) / 2.0,
        }
    return rows


def _has_notes_after(data, staff_id, x, interline):
    for note in data.get("notes") or []:
        if int(note.get("staff", -1)) != staff_id:
            continue
        if _number(note.get("chordX")) > x + 0.25 * interline:
            return True
    return False


def _staff_for_clef(clef, rows, interline):
    part = clef.get("staffInPart")
    y = _number(clef.get("y"))
    best = None
    for sid, row in rows.items():
        if part is None or int(part) != row["staffInPart"]:
            continue
        distance = abs(row["centerY"] - y)
        if distance > 3.0 * interline:
            continue
        if best is None or distance < best[0]:
            best = (distance, sid)
    return best[1] if best else None


def _normalize_kind(shape):
    text = str(shape or "").upper()
    kind = engine_kind(shape)
    if kind is None:
        return "unknown"
    if kind in ("treble", "bass") and "8" in text:
        return kind + "_8"
    return kind


def _timeline_from_events(rows, events, interline):
    staves = []
    for sid in sorted(rows):
        row = rows[sid]
        ordered = sorted(events.get(sid, []), key=lambda item: item["x"])
        staves.append({
            "system": row["system"],
            "staff": sid,
            "staffInPart": row["staffInPart"],
            "centerY": round(row["centerY"], 1),
            "events": ordered,
        })
    return _finalize_timeline({
        "schemaVersion": CLEF_TIMELINE_SCHEMA_VERSION,
        "ruleVersion": CLEF_RULE_VERSION,
        "interline": int(round(interline)),
        "staves": staves,
    })


def build_engine_clef_timeline(data):
    """只用引擎原始 clefs 生成谱号时间轴，作为引擎音高反推用的证据。"""
    interline = _number(data.get("interline"), 20.0) or 20.0
    mapping = staff_mapping(data)
    rows = _staff_geometry(data, mapping)
    events = {sid: [] for sid in rows}
    for clef in data.get("clefs") or []:
        sid = _staff_for_clef(clef, rows, interline)
        if sid is None:
            continue
        x = _number(clef.get("x"))
        y = _number(clef.get("y"))
        w = _number(clef.get("w"))
        h = _number(clef.get("h"))
        shape = str(clef.get("shape") or "").upper()
        courtesy = not _has_notes_after(data, sid, x, interline)
        events[sid].append({
            "x": round(x, 1),
            "kind": _normalize_kind(clef.get("shape")),
            "size": "small" if "SMALL" in shape else "normal",
            "courtesy": bool(courtesy),
            "active": not courtesy,
            "source": "engine",
            "confidence": round(_number(clef.get("grade")), 3),
            "bbox": [round(x - w / 2.0, 1), round(y - h / 2.0, 1), round(w, 1), round(h, 1)],
        })
    return _timeline_from_events(rows, events, interline)


def build_clef_timeline(data, candidates=None, manual_events=None):
    """合并引擎谱号、视觉候选和人工事件，输出 ClefTimeline。"""
    timeline = copy.deepcopy(build_engine_clef_timeline(data))
    interline = _number(timeline.get("interline"), 20.0) or 20.0
    by_staff = {entry["staff"]: entry for entry in timeline["staves"]}
    for candidate in candidates or []:
        sid = candidate.get("staff")
        if sid is None or int(sid) not in by_staff:
            continue
        x = _number(candidate.get("x"))
        y = _number(candidate.get("y"))
        w = _number(candidate.get("w"))
        h = _number(candidate.get("h"))
        courtesy = not _has_notes_after(data, int(sid), x, interline)
        # 候选接受结果由 clef_gate 写入 candidate["active"]；时间轴不再自行判断阈值或模型确认。
        active = bool(candidate.get("active", False)) and not courtesy
        event = {
            "x": round(x, 1),
            "kind": str(candidate.get("kind") or "unknown").lower(),
            "size": "small",
            "courtesy": bool(courtesy),
            "active": active,
            # 模板/字体候选保持 visual；模型单独发现的事件标为 vlm 便于审计。
            "source": "vlm" if candidate.get("source") == "vlm" else "visual",
            "confidence": round(_number(candidate.get("score")), 3),
            "bbox": [round(x - w / 2.0, 1), round(y - h / 2.0, 1), round(w, 1), round(h, 1)],
        }
        if isinstance(candidate.get("id"), str) and candidate["id"].strip():
            event["id"] = candidate["id"]
        by_staff[int(sid)]["events"].append(event)
    if manual_events is None:
        manual_events = data.get("manualClefEvents") or []
    for item in manual_events or []:
        sid = item.get("staff")
        if sid is None or int(sid) not in by_staff:
            continue
        x = _number(item.get("x"))
        courtesy = bool(item.get("courtesy", False)) or not _has_notes_after(data, int(sid), x, interline)
        events = by_staff[int(sid)]["events"]
        events[:] = [event for event in events
                     if event.get("source") == "manual" or abs(event["x"] - x) > 0.6 * interline]
        event = {
            "x": round(x, 1),
            "kind": str(item.get("kind") or "unknown").lower(),
            "size": str(item.get("size") or "normal").lower(),
            "courtesy": courtesy,
            "active": bool(item.get("active", not courtesy)) and not courtesy,
            "source": "manual",
            "confidence": 1.0,
            "bbox": item.get("bbox") or [round(x, 1), 0.0, 0.0, 0.0],
        }
        if isinstance(item.get("id"), str) and item["id"].strip():
            event["id"] = item["id"]
        events.append(event)
    return _finalize_timeline(timeline)
