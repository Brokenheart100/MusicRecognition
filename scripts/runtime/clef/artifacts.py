"""谱号字形伪音证据与原子清除。

Audiveris 偶尔会把印在行中的谱号误拆成一枚低置信和弦：空心符头变成
NOTEHEAD_VOID、符干变成 stem。视觉补检找到的真实谱号包围盒会与这些伪符头
重叠；本模块只做两件事：
1. 判断与高置信候选重叠的是否是一整个“几乎全被谱号包住的低置信和弦”；
2. 在候选被接受后从派生 notes 中删除这些伪音，并留下可供人工重算和
   MusicXML 同步使用的审计记录。原始 OMR / engine-notes 文件不改。
"""
from __future__ import annotations

import copy
import math

from clef.gate import is_accepted

# 与 scan_geometry 原有的符头重叠门槛一致：覆盖符头面积至少四分之一才算“压到”。
NOTEHEAD_OVERLAP = 0.25
# 伪符头置信度必须明显偏低；本页真实符头最低约 0.59，伪符头为 0.17–0.32。
GLYPH_ARTIFACT_HEAD_GRADE_MAX = 0.5
# 候选框必须几乎完整包住每枚符头。本页边缘符头 20/21 宽被覆盖，约 0.95。
GLYPH_ARTIFACT_COVERAGE_MIN = 0.85
# 默认只有至少两枚符头组成的同一个和弦才按“谱号被拆成和弦”处理；
# 孤立的低分符头仍按真实音符保护。经模型紧图确认的高瘦候选可额外允许压住
# 一枚完全在框内、grade 仍低于 0.5 的孤立伪符头（例如小号谱号的顶部被误认成符头）；
# 真实音符通常 0.7+，双音/和弦仍走原来的整和弦规则。
GLYPH_ARTIFACT_MIN_HEADS = 2
GLYPH_ARTIFACT_REASON = "clef-glyph-misread"


def _referenced_head_ids(text):
    """从引擎的单符头警告/不支持项中解析它指向的 interId；未知格式返回空集。"""
    parts = str(text).split(":")
    if not parts:
        return set()
    prefix = parts[0]
    if prefix in ("unlinked-head", "unpitched-head", "conflicting-octave-shift",
                  "unresolved-rhythm", "duplicate-xml-export", "unresolved-tie-alteration"):
        return {parts[1]} if len(parts) > 1 and parts[1].isdigit() else set()
    if prefix == "invalid-key-signature":
        for index, part in enumerate(parts):
            if part == "head" and index + 1 < len(parts) and parts[index + 1].isdigit():
                return {parts[index + 1]}
    return set()


def _drop_removed_head_references(data, removed_ids):
    """去掉只属于已删伪符头的引擎警告/不支持项，避免留下幽灵诊断。"""
    if not removed_ids:
        return
    removed = {str(inter_id) for inter_id in removed_ids}
    for field in ("warnings", "unsupported"):
        items = data.get(field)
        if isinstance(items, list):
            data[field] = [item for item in items if not (_referenced_head_ids(item) & removed)]


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _integer(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _finite_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _bounds(note):
    bounds = note.get("bounds")
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return None
    values = tuple(_finite_number(value) for value in bounds)
    if any(value is None for value in values):
        return None
    if values[2] <= 0 or values[3] <= 0:
        return None
    return values


def _overlap_area(bounds, x, y, w, h):
    nx, ny, nw, nh = bounds
    left = max(nx, x - w / 2.0)
    right = min(nx + nw, x + w / 2.0)
    top = max(ny, y - h / 2.0)
    bottom = min(ny + nh, y + h / 2.0)
    if right <= left or bottom <= top:
        return 0.0
    return (right - left) * (bottom - top)


def classify_glyph_artifact_overlap(data, staff, x, y, w, h, interline=0.0,
                                    allow_single_head=False):
    """若候选压到的全部符头都属于同一个低置信伪和弦，返回取代证据，否则 None。

    条件刻意保守：只要有一枚符头置信度正常、伸到候选框外、缺几何信息，
    或候选还压到别的和弦/真实符头，就返回 None，让上层维持原来的拒绝结论。
    allow_single_head 只由 model_scan 在模型紧图确认后传入：允许压住一个完整
    且 grade 仍低于 0.5 的孤立符头；不会放宽 grade，也不会删除高分真实音符。
    """
    staff_id = _integer(staff)
    if staff_id is None or w <= 0 or h <= 0:
        return None
    staff_notes = []
    for note in data.get("notes") or []:
        if not isinstance(note, dict) or _integer(note.get("staff")) != staff_id:
            continue
        staff_notes.append(note)

    overlapping = []
    missing_bounds_nearby = False
    horizontal_limit = 0.9 * interline if interline > 0 else 0.0
    for note in staff_notes:
        bounds = _bounds(note)
        if bounds is None:
            # 与 _near_notehead 的降级规则一致：缺 bounds 时只按横向中心距离保守处理。
            if horizontal_limit > 0 and abs(_number(note.get("chordX")) - x) <= horizontal_limit:
                missing_bounds_nearby = True
            continue
        area = bounds[2] * bounds[3]
        overlap = _overlap_area(bounds, x, y, w, h)
        if overlap <= 0:
            continue
        coverage = overlap / area
        if coverage >= NOTEHEAD_OVERLAP:
            overlapping.append((note, coverage))
    if not overlapping or missing_bounds_nearby:
        return None

    chord_ids = {_integer(note.get("chordId")) for note, _ in overlapping}
    if len(chord_ids) != 1 or None in chord_ids:
        return None
    chord_id = next(iter(chord_ids))
    chord_notes = [note for note in staff_notes if _integer(note.get("chordId")) == chord_id]
    # 被包住的必须是整个和弦：有成员没被候选盖到就不算“谱号字形整体被拆”。
    if len(chord_notes) != len(overlapping):
        return None
    required_heads = 1 if allow_single_head and len(chord_notes) == 1 else GLYPH_ARTIFACT_MIN_HEADS
    if len(chord_notes) < required_heads:
        return None

    entries = []
    for note, coverage in overlapping:
        inter_id = _integer(note.get("interId"))
        grade = _finite_number(note.get("grade"))
        if inter_id is None or grade is None or grade >= GLYPH_ARTIFACT_HEAD_GRADE_MAX:
            return None
        if coverage < GLYPH_ARTIFACT_COVERAGE_MIN:
            return None
        entries.append((inter_id, grade, coverage))
    if len({inter_id for inter_id, _, _ in entries}) != len(entries):
        return None
    entries.sort(key=lambda item: item[0])
    return {
        "reason": GLYPH_ARTIFACT_REASON,
        "chordId": chord_id,
        "interIds": [item[0] for item in entries],
        "headGrades": [round(item[1], 3) for item in entries],
        "coverage": [round(item[2], 3) for item in entries],
    }


def _evidence_ids(evidence):
    if not isinstance(evidence, dict):
        return None, set()
    chord_id = _integer(evidence.get("chordId"))
    ids = set()
    for value in evidence.get("interIds") or []:
        inter_id = _integer(value)
        if inter_id is not None:
            ids.add(inter_id)
    return chord_id, ids


def remove_accepted_glyph_artifacts(data, candidates):
    """删除已接受谱号候选所取代的伪和弦，返回本次追加的审计记录。

    只处理 is_accepted(candidate) 为真的候选；待确认或强制复核候选不动 notes。
    删除后同步减少 headCount，避免把已确认的字形伪音算成“未识别符头”；
    原始音符快照保留在 data["glyphArtifacts"] 里，供诊断、人工重算和 MusicXML 清理。
    """
    accepted = [item for item in candidates or []
                if isinstance(item, dict) and is_accepted(item) and item.get("supersedes")]
    if not accepted:
        return []
    existing_value = data.get("glyphArtifacts")
    if existing_value is None:
        existing = []
    elif not isinstance(existing_value, list):
        raise ValueError("glyphArtifacts must be a list")
    else:
        # 先复制列表，等全部证据校验和 notes 清理成功后再一次性写回，异常时不留半成品。
        existing = list(existing_value)
    known_ids = set()
    for record in existing:
        if isinstance(record, dict):
            for value in record.get("interIds") or []:
                inter_id = _integer(value)
                if inter_id is not None:
                    known_ids.add(inter_id)

    notes = data.get("notes") or []
    added = []
    remove_keys = set()
    for candidate in accepted:
        staff_id = _integer(candidate.get("staff"))
        for evidence in candidate.get("supersedes") or []:
            chord_id, ids = _evidence_ids(evidence)
            if chord_id is None or not ids:
                raise ValueError("Clef glyph artifact evidence is incomplete")
            if ids <= known_ids:
                continue
            candidates_for_removal = [
                note for note in notes
                if isinstance(note, dict)
                and _integer(note.get("interId")) in ids
                and _integer(note.get("chordId")) == chord_id
                and _integer(note.get("staff")) == staff_id
            ]
            if {_integer(note.get("interId")) for note in candidates_for_removal} != ids:
                raise ValueError("Clef glyph artifact evidence does not match recognized notes")
            record = {
                "reason": evidence.get("reason") or GLYPH_ARTIFACT_REASON,
                "staff": staff_id,
                "staffInPart": _integer(candidate.get("staffInPart")),
                "kind": str(candidate.get("kind") or "unknown"),
                "candidateX": _number(candidate.get("x")),
                "candidateScore": _number(candidate.get("score")),
                "chordId": chord_id,
                "interIds": sorted(ids),
                "headGrades": list(evidence.get("headGrades") or []),
                "coverage": list(evidence.get("coverage") or []),
                "notes": [copy.deepcopy(note) for note in candidates_for_removal],
            }
            existing.append(record)
            added.append(record)
            known_ids.update(ids)
            remove_keys.update((chord_id, staff_id, inter_id) for inter_id in ids)
    if not added:
        return []
    data["notes"] = [
        note for note in notes
        if not (isinstance(note, dict)
                and (_integer(note.get("chordId")), _integer(note.get("staff")),
                     _integer(note.get("interId"))) in remove_keys)
    ]
    removed_count = len(notes) - len(data["notes"])
    data["glyphArtifacts"] = existing
    data["headCount"] = int(data.get("headCount", len(notes))) - removed_count
    if data["headCount"] < len(data["notes"]):
        raise ValueError("Glyph artifact removal produced an invalid head count")
    _drop_removed_head_references(data, {inter_id for _, _, inter_id in remove_keys})
    return added


def remove_recorded_glyph_artifacts(data):
    """幂等清除 data["glyphArtifacts"] 已登记、但仍在 notes 中的伪和弦。

    新识别的 raw 在写入前已经删除伪音；人工重算再调用一次，保证即使上游
    把未清理的 notes 连同清除记录一起传入，伪音也不会重新进入时间轴和标注。
    """
    records = data.get("glyphArtifacts")
    if not isinstance(records, list) or not records:
        return 0
    keys = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        chord_id = _integer(record.get("chordId"))
        staff_id = _integer(record.get("staff"))
        if chord_id is None or staff_id is None:
            continue
        for value in record.get("interIds") or []:
            inter_id = _integer(value)
            if inter_id is not None:
                keys.add((chord_id, staff_id, inter_id))
    if not keys:
        return 0
    notes = data.get("notes") or []
    kept = [
        note for note in notes
        if not (isinstance(note, dict)
                and (_integer(note.get("chordId")), _integer(note.get("staff")),
                     _integer(note.get("interId"))) in keys)
    ]
    removed = len(notes) - len(kept)
    if not removed:
        return 0
    data["notes"] = kept
    data["headCount"] = int(data.get("headCount", len(notes))) - removed
    if data["headCount"] < len(kept):
        raise ValueError("Recorded glyph artifact removal produced an invalid head count")
    _drop_removed_head_references(data, {inter_id for _, _, inter_id in keys})
    return removed
