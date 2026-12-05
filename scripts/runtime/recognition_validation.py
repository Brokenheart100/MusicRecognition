"""Policy for accepting Audiveris pages with missing head anchors.

Unlinked, single-line (unpitched), and MusicXML-unexported rhythm-assigned heads
are omitted from the note list. They must not fail the whole page: the remaining
notes can still be annotated and the missing count is surfaced as a warning for
manual review. Any other unsupported structure still blocks the page because its
pitch may be ambiguous.
"""
PARTIAL_PREFIXES = ("unlinked-head:", "unpitched-head:")


# Return only the unsupported entries that cannot be dropped safely.
def blocking_unsupported(items):
    return [str(item) for item in (items or []) if not str(item).startswith(PARTIAL_PREFIXES)]


# Add one de-duplicated warning describing how many detected heads are missing.
def record_unrecognized(data):
    missing = int(data["headCount"]) - len(data["notes"])
    if missing < 0:
        raise ValueError("Recognized notes exceed the detected head count")
    if not missing:
        return 0
    warning = f"unrecognized-head:{missing}"
    warnings = data.setdefault("warnings", [])
    # 重新核算时替换旧计数，避免同时出现 unrecognized-head:40 和 :42。
    warnings[:] = [item for item in warnings if not str(item).startswith("unrecognized-head:")]
    warnings.append(warning)
    return missing


# Remove heads that could not be represented in MusicXML; return how many were removed.
def drop_heads(data, head_ids):
    ids = {int(head_id) for head_id in head_ids}
    notes = data.get("notes") or []
    kept = [note for note in notes if note.get("interId") not in ids]
    data["notes"] = kept
    return len(notes) - len(kept)
