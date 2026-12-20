"""谱号时间轴公共入口：保留旧导入路径，实现拆分为模型与证据两个模块。

既有调用方和测试可以继续从 clef_timeline 导入全部公开函数和常量；
内部调用方可直接使用 clef.timeline_model / clef.timeline_evidence。
"""
from clef.timeline_model import (
    CLEF_RULE_VERSION,
    CLEF_TIMELINE_SCHEMA_VERSION,
    SUPPORTED_KINDS,
    _center_y_by_staff,
    _event_id,
    _finalize_timeline,
    _number,
    _staff_key,
    effective_clef,
    normalize_timeline,
    validate_timeline,
)
from clef.timeline_evidence import (
    _has_notes_after,
    _normalize_kind,
    _staff_for_clef,
    _staff_geometry,
    _timeline_from_events,
    build_clef_timeline,
    build_engine_clef_timeline,
    staff_mapping,
)

__all__ = [
    "CLEF_RULE_VERSION",
    "CLEF_TIMELINE_SCHEMA_VERSION",
    "SUPPORTED_KINDS",
    "build_clef_timeline",
    "build_engine_clef_timeline",
    "effective_clef",
    "normalize_timeline",
    "staff_mapping",
    "validate_timeline",
]
