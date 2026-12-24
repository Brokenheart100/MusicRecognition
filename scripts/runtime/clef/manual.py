"""按人工提交的 ClefTimeline 重算整页音符（纯函数，不读写文件）。

唯一音高权威仍是传入的 ClefTimeline + pitch_resolver；这里只负责清掉上次结果、
保留引擎谱号作为反推依据、把旧待确认候选按新时间轴解决或继续拦截，
并重建 clefReview 与谱号警告。
"""
import copy

from clef.artifacts import remove_accepted_glyph_artifacts, remove_recorded_glyph_artifacts
from clef.gate import (
    evaluate_clef_review,
    review_warnings,
    suppress_uncertain_notes,
    warnings as candidate_warnings,
)
from clef.timeline_evidence import build_engine_clef_timeline
from clef.timeline_model import normalize_timeline
from clef.pitch_resolver import resolve_note_pitches

CLEF_WARNING_PREFIX = "clef-"
PENDING_RESOLVE_TOLERANCE = 0.60


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _staff_events(timeline, staff_id):
    for entry in timeline.get("staves") or []:
        try:
            same_staff = int(entry.get("staff")) == int(staff_id)
        except (TypeError, ValueError):
            same_staff = False
        if same_staff:
            return entry.get("events") or []
    return []


def _resolved_by_timeline(candidate, timeline, interline):
    """人工时间轴上同谱表内 0.6 行距处的 active 非 courtesy 事件即解决旧候选。"""
    staff = candidate.get("staff")
    if staff is None:
        return False
    try:
        candidate_x = float(candidate.get("x"))
    except (TypeError, ValueError):
        return False
    tolerance = PENDING_RESOLVE_TOLERANCE * interline
    for event in _staff_events(timeline, staff):
        if event.get("courtesy") or not event.get("active", True):
            continue
        if abs(_number(event.get("x")) - candidate_x) <= tolerance:
            return True
    return False


def _unresolved_pending(raw_review, timeline, interline):
    unresolved = []
    for candidate in (raw_review or {}).get("pendingCandidates") or []:
        if not isinstance(candidate, dict):
            continue
        if _resolved_by_timeline(candidate, timeline, interline):
            continue
        # 旧待确认候选本身未达接受线；补齐强制复核标志，避免压缩后的候选丢失该属性后误放行。
        item = dict(candidate)
        item["force_review"] = True
        item["active"] = False
        unresolved.append(item)
    return unresolved


def apply_manual_timeline(data, timeline):
    """返回按权威 ClefTimeline 重算后的 notes 载荷副本；不修改入参。"""
    if not isinstance(data, dict):
        raise ValueError("notes data must be an object")
    updated = copy.deepcopy(data)
    raw_review = copy.deepcopy(updated.get("clefReview") or {})
    submitted = normalize_timeline(timeline, updated)
    interline = _number(submitted.get("interline"), _number(updated.get("interline"), 20.0)) or 20.0
    # 先清掉上一次重算/跳过留下的状态，全部音高只由本次时间轴重新判定。
    for note in updated.get("notes") or []:
        if not isinstance(note, dict):
            continue
        note.pop("skipLabel", None)
        note.pop("clefOverride", None)
    # 因模板/字体证据冲突而强制复核的候选带有 supersedes；人工时间轴在容差内确认后，
    # 执行与自动接受相同的伪和弦清除，不能让它在人工重算时重新变成可标注音符。
    pending_artifacts = []
    current_note_ids = {note.get("interId") for note in updated.get("notes") or [] if isinstance(note, dict)}
    for candidate in raw_review.get("pendingCandidates") or []:
        if not isinstance(candidate, dict) or not candidate.get("supersedes"):
            continue
        if not _resolved_by_timeline(candidate, submitted, interline):
            continue
        artifact_ids = {inter_id for evidence in candidate["supersedes"] if isinstance(evidence, dict)
                        for inter_id in evidence.get("interIds") or []}
        if artifact_ids & current_note_ids:
            pending_artifacts.append({**candidate, "confirmed": True, "force_review": False, "active": True})
    if pending_artifacts:
        remove_accepted_glyph_artifacts(updated, pending_artifacts)
    # 字形伪音不是“可待确认的真实音符”：已登记在 glyphArtifacts 里的伪和弦必须在
    # 重算前幂等清除，否则人工接受/修改谱号后它们会重新进入时间轴、校对快照和导出。
    remove_recorded_glyph_artifacts(updated)
    # 引擎谱号时间轴只作为反推符头谱表位置的输入，不能替代提交的权威时间轴。
    engine_timeline = build_engine_clef_timeline(updated)
    resolution = resolve_note_pitches(updated, submitted, engine_timeline=engine_timeline)
    unresolved = _unresolved_pending(raw_review, submitted, interline)
    suppress_uncertain_notes(updated, unresolved)
    review = evaluate_clef_review(updated, submitted, unresolved, resolution=resolution)
    updated["clefTimeline"] = submitted
    updated["clefReview"] = review
    warnings = [item for item in updated.get("warnings") or []
                if not str(item).startswith(CLEF_WARNING_PREFIX)]
    warnings += candidate_warnings(unresolved) + review_warnings(review)
    updated["warnings"] = warnings
    return updated


recompute_notes = apply_manual_timeline
