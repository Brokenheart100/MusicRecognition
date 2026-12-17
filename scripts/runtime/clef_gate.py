"""谱号证据融合与门禁：Pass / NeedsReview / Blocked。"""
from clef_scan import fixable
from clef_timeline import validate_timeline

GATE_SCHEMA_VERSION = 1
STATUS_PASS = "pass"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_BLOCKED = "blocked"


def _compact_candidate(item):
    return {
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
        if fixable(candidate):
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
            "source": "visual",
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
