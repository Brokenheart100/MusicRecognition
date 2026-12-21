"""谱号时间轴模型：规范化、生效谱号查询与结构校验。

本模块只维护事件模型与校验规则；引擎、视觉和人工证据的合并由
clef_timeline_evidence 负责，音高由 pitch_resolver 统一计算。
"""
import copy
import math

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
        staff_value = prepared.get("staff")
        if prepared.get("centerY") is None and staff_value is not None:
            try:
                center = centers.get(int(staff_value))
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
            raw_x = item.get("x")
            if raw_x is None:
                raise ValueError("ClefTimeline events require a numeric x")
            try:
                x = float(raw_x)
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
