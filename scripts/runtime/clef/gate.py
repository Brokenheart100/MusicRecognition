"""谱号证据融合与门禁：候选接受、待确认与三态结果的唯一策略。

clef_scan / clef_font_detector 只产候选与模型确认证据，clef_review 只产复核警告；
本模块集中决定接受线、待确认候选、受影响音符跳过和页面状态。
"""
import copy

from clef.timeline_model import validate_timeline

GATE_SCHEMA_VERSION = 1
STATUS_PASS = "pass"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_BLOCKED = "blocked"
# 自动接受线集中在这里：达到分数或经模型确认的候选才可进入时间轴生效事件。
AUTO_ACCEPT_SCORE = 0.70
# 兼容旧名字；新代码统一使用 AUTO_ACCEPT_SCORE / is_accepted。
AUTO_FIX_SCORE = AUTO_ACCEPT_SCORE
PREFIX = "clef-missing:"
CORRECTED_PREFIX = "clef-corrected:"


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def is_accepted(candidate):
    """候选是否达到自动接受线；强制复核候选必须留待人工确认。"""
    if not isinstance(candidate, dict):
        return False
    if candidate.get("force_review"):
        return False
    return bool(candidate.get("confirmed")) or _number(candidate.get("score")) >= AUTO_ACCEPT_SCORE


# 旧名字保留为别名，接受策略只存在于本模块。
fixable = is_accepted


def accepted_candidates(candidates):
    """返回达到接受线的候选。"""
    return [item for item in candidates or [] if is_accepted(item)]


def pending_candidates(candidates):
    """返回仍未达到接受线、需要待确认的候选。"""
    return [item for item in candidates or [] if not is_accepted(item)]


correctable = accepted_candidates
uncorrectable = pending_candidates


def apply_candidate_policy(candidates):
    """把接受结果写入候选的显式 active 标志，供 clef_timeline 构建使用。"""
    for item in candidates or []:
        if isinstance(item, dict):
            item["active"] = is_accepted(item)
    return candidates or []


def _compact_candidate(item):
    compact = {
        "measure": item.get("measure"),
        "staff": item.get("staff"),
        "staffInPart": item.get("staffInPart"),
        "kind": item.get("kind"),
        "score": item.get("score"),
        "x": item.get("x"),
        "y": item.get("y"),
        "w": item.get("w"),
        "h": item.get("h"),
        "confirmed": bool(item.get("confirmed")),
        "confidence": item.get("confidence", 0.0),
        "skipped": int(item.get("skipped", 0) or 0),
    }
    # 模型漏认扫描的来源与模型置信度只作审计/展示；旧候选不会凭空多出这些字段。
    if item.get("source"):
        compact["source"] = item["source"]
    if item.get("model"):
        compact["model"] = item["model"]
    if "modelConfidence" in item:
        compact["modelConfidence"] = item["modelConfidence"]
    # 待确认候选可能因模板/字体证据冲突被强制复核；保留它已确认的伪和弦取代证据，
    # 人工核对并接受后才能在重算时清除这些伪音。
    if item.get("supersedes"):
        compact["supersedes"] = copy.deepcopy(item["supersedes"])
    return compact


def evaluate_clef_review(data, timeline, candidates, resolution=None, diagnostics=None,
                          suspicious=None, blocked_reason=None):
    """汇总时间轴冲突、未解决音高和低置信候选，返回三态门禁结果。"""
    reasons = []
    pending = []
    for issue in validate_timeline(data, timeline):
        reasons.append(dict(issue))
    if resolution is not None:
        for issue in resolution.get("issues") or []:
            reasons.append(dict(issue))
    for candidate in candidates or []:
        if is_accepted(candidate):
            continue
        compact = _compact_candidate(candidate)
        pending.append(compact)
        reasons.append({
            "code": "uncertain_clef_candidate",
            "staff": candidate.get("staff"),
            "staffInPart": candidate.get("staffInPart"),
            "measure": candidate.get("measure"),
            "x": candidate.get("x"),
            "kind": candidate.get("kind"),
            "source": candidate.get("source") or "visual",
            "skipped": int(candidate.get("skipped", 0) or 0),
        })
    for item in suspicious or []:
        reason = dict(item)
        reason.setdefault("code", "suspicious_clef_symbol")
        reason.setdefault("source", "visual")
        reasons.append(reason)
    deduped = []
    seen = set()
    for reason in reasons:
        key = (reason.get("code"), reason.get("staff"), reason.get("staffInPart"),
               reason.get("x"), reason.get("kind"), reason.get("detail"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(reason)
    if blocked_reason is not None:
        status = STATUS_BLOCKED
        deduped.append({"code": "blocked", "detail": str(blocked_reason), "staff": None,
                        "staffInPart": None, "measure": 0, "x": None, "kind": "unknown",
                        "source": "pipeline", "skipped": 0})
    elif deduped:
        status = STATUS_NEEDS_REVIEW
    else:
        status = STATUS_PASS
    return {
        "schemaVersion": GATE_SCHEMA_VERSION,
        "status": status,
        "reasons": deduped,
        "pendingCandidates": pending,
        "resolution": {
            "resolved": int((resolution or {}).get("resolved", 0)),
            "changed": int((resolution or {}).get("changed", 0)),
            "unresolved": int((resolution or {}).get("unresolved", 0)),
        },
        "diagnosticCount": len(diagnostics or []),
    }


def review_warnings(review):
    """把非候选类门禁原因转成现有前端可解析的 clef-missing 警告。"""
    if not review:
        return []
    result = []
    for reason in review.get("reasons") or []:
        if reason.get("code") == "uncertain_clef_candidate":
            continue
        measure = int(reason.get("measure") or 0)
        staff = reason.get("staffInPart")
        if staff is None:
            staff = reason.get("staff")
        if staff is None:
            staff = 0
        kind = reason.get("kind") or "unknown"
        result.append(
            "clef-missing:measure=" + str(measure)
            + ";staff=" + str(int(staff))
            + ";kind=" + str(kind)
            + ";score=0;confirmed=0;skipped=" + str(int(reason.get("skipped", 0) or 0))
        )
    return result


def suppress_uncertain_notes(data, candidates):
    """给证据不足谱号影响范围内的音符打 skipLabel，返回本次跳过的音符数。

    不确定的谱号只影响它之后的音符；从候选横坐标之后开始，到同一谱表下一个
    已知谱号之前为止。这些音符保留在 notes 里供音高对账，但不打简谱标注。
    若待确认候选本身压着伪和弦符头（supersedes），这些伪音也要隐藏，直到人工
    确认或拒绝；确认后由重算流程执行同一套原子清除。
    """
    uncertain = pending_candidates(candidates)
    if not uncertain:
        return 0
    interline = _number(data.get("interline"), 20.0) or 20.0
    staves = {int(staff["id"]): staff for staff in data.get("staves") or [] if staff.get("id") is not None}
    notes = data.get("notes") or []
    total = 0
    for item in uncertain:
        staff_id = int(item.get("staff", -1))
        x = _number(item.get("x"))
        artifact_ids = {
            inter_id
            for evidence in item.get("supersedes") or []
            if isinstance(evidence, dict)
            for inter_id in evidence.get("interIds") or []
        }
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
            if note.get("skipLabel"):
                continue
            if int(note.get("staff", -1)) == staff_id and note.get("interId") in artifact_ids:
                note["skipLabel"] = True
                skipped += 1
                continue
            if int(note.get("staff", -1)) != staff_id:
                continue
            note_x = _number(note.get("chordX"))
            if note_x <= x + 0.25 * interline:
                continue
            if next_clef_x is not None and note_x >= next_clef_x - 0.25 * interline:
                continue
            note["skipLabel"] = True
            skipped += 1
        item["skipped"] = skipped
        total += skipped
    return total


def warnings(candidates):
    """把候选写成结构化警告；达到接受线的用 clef-corrected，其余用 clef-missing。"""
    result = []
    for item in candidates or []:
        prefix = CORRECTED_PREFIX if is_accepted(item) else PREFIX
        skipped = f";skipped={int(item.get('skipped', 0))}" if "skipped" in item else ""
        result.append(
            prefix + f"measure={item['measure']};staff={item['staffInPart']};kind={item['kind']};"
            + f"score={_number(item['score']):.3f};confirmed={1 if item.get('confirmed') else 0}" + skipped
        )
    return result


candidate_warnings = warnings
