"""统一音高重算：音高只由 ClefTimeline 和引擎写出的音高反推得到。

引擎音高是在引擎当时假定的谱号下写出的；先用引擎谱号时间轴反推符头的谱表相对位置，
再用权威 ClefTimeline 在该位置的谱号重新计算音名和八度。换谱号不是对已有音高做移调。
"""
from clef.timeline_evidence import build_engine_clef_timeline
from clef.timeline_model import effective_clef

PITCH_RULE_VERSION = 1
_STEPS = "CDEFGAB"
_STEP_INDEX = {name: index for index, name in enumerate(_STEPS)}
_KEY_SHARPS = "FCGDAEB"
_KEY_FLATS = "BEADGCF"
_BOTTOM_LINE_DIATONIC = {"treble": 30, "bass": 18, "alto": 24, "tenor": 22}


def key_alteration(fifths, step):
    """按调号返回某个音名的升降号数。"""
    try:
        count = int(fifths or 0)
    except (TypeError, ValueError):
        count = 0
    name = str(step or "").upper()
    if count > 0:
        return 1 if name in _KEY_SHARPS[:min(count, 7)] else 0
    if count < 0:
        return -1 if name in _KEY_FLATS[:min(-count, 7)] else 0
    return 0


def resolve_pitch(note, engine_event, timeline_event):
    """根据引擎事件和权威事件返回新音高字段，失败时返回错误码。"""
    if engine_event is None or timeline_event is None:
        return None, "missing_clef"
    engine_kind = engine_event.get("kind")
    target_kind = timeline_event.get("kind")
    if engine_kind not in _BOTTOM_LINE_DIATONIC or target_kind not in _BOTTOM_LINE_DIATONIC:
        return None, "unsupported_clef:" + str(target_kind or engine_kind)
    source_step = str(note.get("sourceStep") or note.get("step") or "").upper()
    if source_step not in _STEP_INDEX:
        return None, "invalid_source_step"
    source_octave = int(note.get("sourceOctave", note.get("writtenOctave", note.get("octave", 0))))
    source_diatonic = source_octave * 7 + _STEP_INDEX[source_step]
    staff_relative = source_diatonic - _BOTTOM_LINE_DIATONIC[engine_kind]
    target_diatonic = staff_relative + _BOTTOM_LINE_DIATONIC[target_kind]
    target_step = _STEPS[target_diatonic % 7]
    target_octave = target_diatonic // 7
    engine_alter = int(note.get("engineAlter", note.get("sourceAlter", note.get("alter", 0))) or 0)
    fifths = note.get("fifths")
    accidental = engine_alter - key_alteration(fifths, source_step)
    target_alter = key_alteration(fifths, target_step) + accidental
    return {"step": target_step, "alter": target_alter, "writtenOctave": target_octave}, None


def resolve_note_pitches(data, timeline, engine_timeline=None):
    """用统一时间轴重算所有音符；无法确定的音符打 skipLabel 并回传问题列表。"""
    if engine_timeline is None:
        engine_timeline = build_engine_clef_timeline(data)
    issues = []
    issue_by_key = {}
    resolved = 0
    changed = 0
    unresolved = 0
    for note in data.get("notes") or []:
        staff = int(note.get("staff", -1))
        x = float(note.get("chordX", 0.0) or 0.0)
        engine_event = effective_clef(engine_timeline, staff, x)
        timeline_event = effective_clef(timeline, staff, x)
        result, error = resolve_pitch(note, engine_event, timeline_event)
        if error is not None:
            unresolved += 1
            note["skipLabel"] = True
            kind = timeline_event.get("kind") if timeline_event else (engine_event.get("kind") if engine_event else "unknown")
            source = timeline_event.get("source") if timeline_event else "timeline"
            key = (error, staff, kind)
            if key not in issue_by_key:
                issue = {
                    "code": "clef_resolution_failed",
                    "detail": error,
                    "staff": staff,
                    "staffInPart": note.get("staffInPart"),
                    "measure": int(note.get("measure", 0) or 0),
                    "x": round(x, 1),
                    "kind": kind,
                    "source": source,
                    "skipped": 0,
                }
                issues.append(issue)
                issue_by_key[key] = issue
            issue_by_key[key]["skipped"] += 1
            continue
        assert result is not None
        resolved += 1
        source_step = str(note.get("sourceStep") or note.get("step") or "").upper()
        source_octave = int(note.get("sourceOctave", note.get("writtenOctave", note.get("octave", 0))))
        engine_alter = int(note.get("engineAlter", note.get("sourceAlter", note.get("alter", 0))) or 0)
        octave_shift = int(note.get("octaveShift", 0) or 0)
        before = (note.get("step"), note.get("alter"), note.get("writtenOctave"), note.get("octave"))
        note["step"] = result["step"]
        note["alter"] = result["alter"]
        note["writtenOctave"] = result["writtenOctave"]
        note["octave"] = result["writtenOctave"] + octave_shift
        changed_pitch = (result["step"], result["alter"], result["writtenOctave"]) != (source_step, engine_alter, source_octave)
        note["clefOverride"] = 1 if changed_pitch or (engine_event or {}).get("kind") != (timeline_event or {}).get("kind") else 0
        if before != (note.get("step"), note.get("alter"), note.get("writtenOctave"), note.get("octave")):
            changed += 1
    return {"resolved": resolved, "changed": changed, "unresolved": unresolved, "issues": issues}
