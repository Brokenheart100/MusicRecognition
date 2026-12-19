"""谱号时间轴：把引擎谱号和视觉补检统一成每谱表的事件序列。

本模块只合并证据，不计算音高；音高由 pitch_resolver 统一计算。
"""
import copy
import math

from clef_review import engine_kind

CLEF_TIMELINE_SCHEMA_VERSION = 1
CLEF_RULE_VERSION = 1
SUPPORTED_KINDS = ("treble", "bass", "alto", "tenor")


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _staff_key(entry):
    """谱表排序键：system、staff、staffInPart，缺失值按 0 处理。"""
    def integer(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0
    return (integer(entry.get("system")), integer(entry.get("staff")), integer(entry.get("staffInPart")))


def _event_id(prefix, staff_id, x, kind, used):
    """生成确定性的字符串事件 id，并保证同一时间轴内唯一。"""
    base = f"{prefix}-{staff_id}-{_number(x):.1f}-{str(kind or 'unknown').lower()}"
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f"{base}-{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _finalize_timeline(timeline):
    """保留已有 id，补充缺失 id，并按 x/id 排序事件与谱表。"""
    used = set()
    for entry in timeline.get("staves") or []:
        events = entry.get("events") or []
        for event in events:
            existing = event.get("id")
            if isinstance(existing, str) and existing.strip() and existing not in used:
                used.add(existing)
                continue
            prefix = str(event.get("source") or "event").strip().lower() or "event"
            event["id"] = _event_id(prefix, entry.get("staff"), event.get("x"), event.get("kind"), used)
        events.sort(key=lambda item: (_number(item.get("x")), str(item.get("id"))))
        entry["events"] = events
    timeline["staves"] = sorted(timeline.get("staves") or [], key=_staff_key)
    return timeline


def _center_y_by_staff(data):
    """从原始谱表几何推导 staff id -> centerY。"""
    centers = {}
    for staff in (data or {}).get("staves") or []:
        sid = staff.get("id")
        top = staff.get("top") or []
        bottom = staff.get("bottom") or []
        if sid is None or not top or not bottom:
            continue
        top_y = sum(_number(value) for value in top) / len(top)
        bottom_y = sum(_number(value) for value in bottom) / len(bottom)
        try:
            centers[int(sid)] = round((top_y + bottom_y) / 2.0, 1)
        except (TypeError, ValueError):
            continue
    return centers


def normalize_timeline(timeline, data=None):
    """复制时间轴并补齐确定性 id/排序，兼容旧数据缺少 id 或 centerY 的情况。"""
    if not isinstance(timeline, dict):
        raise ValueError("ClefTimeline must be an object")
    result = copy.deepcopy(timeline)
    staves = result.get("staves")
    if not isinstance(staves, list):
        raise ValueError("ClefTimeline must contain a staves list")
    result.setdefault("schemaVersion", CLEF_TIMELINE_SCHEMA_VERSION)
    result.setdefault("ruleVersion", CLEF_RULE_VERSION)
    centers = _center_y_by_staff(data)
    normalized = []
    for entry in staves:
        if not isinstance(entry, dict):
            raise ValueError("ClefTimeline staff entries must be objects")
        prepared = dict(entry)
        if prepared.get("centerY") is None and prepared.get("staff") is not None:
            try:
                center = centers.get(int(prepared.get("staff")))
            except (TypeError, ValueError):
                center = None
            if center is not None:
                prepared["centerY"] = center
        events = prepared.get("events")
        if events is None:
            events = []
        if not isinstance(events, list):
            raise ValueError("ClefTimeline events must be a list")
        cleaned = []
        for event in events:
            if not isinstance(event, dict):
                raise ValueError("ClefTimeline events must be objects")
            item = dict(event)
            try:
                x = float(item.get("x"))
            except (TypeError, ValueError):
                raise ValueError("ClefTimeline events require a numeric x") from None
            if not math.isfinite(x):
                raise ValueError("ClefTimeline events require a finite x")
            item["x"] = x
            for field, default in (("kind", "unknown"), ("size", "normal"), ("source", "unknown")):
                value = item.get(field)
                text = str(value).strip().lower() if value is not None else ""
                item[field] = text or default
            courtesy = bool(item.get("courtesy", False))
            item["courtesy"] = courtesy
            item["active"] = bool(item.get("active", not courtesy)) and not courtesy
            cleaned.append(item)
        prepared["events"] = cleaned
        normalized.append(prepared)
    result["staves"] = normalized
    return _finalize_timeline(result)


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
            "source": "visual",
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


def effective_clef(timeline, staff_id, x):
    """返回某谱表在 x 处生效的 active 谱号事件；没有则返回 None。"""
    for entry in timeline.get("staves") or []:
        if int(entry.get("staff", -1)) != int(staff_id):
            continue
        active = None
        for event in entry.get("events") or []:
            if not event.get("active", True) or event.get("courtesy"):
                continue
            if _number(event.get("x")) <= x + 0.5:
                active = event
            else:
                break
        return active
    return None


def validate_timeline(data, timeline):
    """检查行首缺失、不支持的谱号种类和同位置冲突，返回结构化问题列表。"""
    issues = []
    interline = _number(timeline.get("interline"), data.get("interline", 20.0)) or 20.0
    notes_by_staff = {}
    for note in data.get("notes") or []:
        notes_by_staff.setdefault(int(note.get("staff", -1)), []).append(note)
    for entry in timeline.get("staves") or []:
        sid = entry.get("staff")
        if sid is None:
            continue
        events = entry.get("events") or []
        active = [event for event in events if event.get("active", True) and not event.get("courtesy")]
        staff_notes = notes_by_staff.get(int(sid), [])
        for event in active:
            if event.get("kind") not in SUPPORTED_KINDS:
                issues.append({
                    "code": "unsupported_clef",
                    "staff": int(sid),
                    "staffInPart": entry.get("staffInPart"),
                    "measure": 0,
                    "x": event.get("x"),
                    "kind": event.get("kind"),
                    "source": event.get("source"),
                    "skipped": sum(1 for note in staff_notes if _number(note.get("chordX")) >= _number(event.get("x")) - 0.5),
                })
        if staff_notes:
            first_x = min(_number(note.get("chordX")) for note in staff_notes)
            if not any(_number(event.get("x")) <= first_x + 0.5 for event in active):
                measure = min((int(note.get("measure", 0) or 0) for note in staff_notes), default=0)
                issues.append({
                    "code": "missing_start_clef",
                    "staff": int(sid),
                    "staffInPart": entry.get("staffInPart"),
                    "measure": measure,
                    "x": round(first_x, 1),
                    "kind": "unknown",
                    "source": "timeline",
                    "skipped": len(staff_notes),
                })
        for index in range(len(active)):
            for other in range(index + 1, len(active)):
                if _number(active[other].get("x")) - _number(active[index].get("x")) > 0.8 * interline:
                    break
                if active[index].get("kind") != active[other].get("kind"):
                    issues.append({
                        "code": "clef_conflict",
                        "staff": int(sid),
                        "staffInPart": entry.get("staffInPart"),
                        "measure": 0,
                        "x": active[other].get("x"),
                        "kind": active[other].get("kind"),
                        "source": active[other].get("source"),
                        "skipped": 0,
                    })
    return issues
