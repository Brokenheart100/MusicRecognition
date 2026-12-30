"""可选辅助漏音扫描：用 Copisteria 再识别同一页，找出 Audiveris 没覆盖的音符候选。

高置信候选（检测置信度与音位属性置信度都达到阈值）写入 auxiliary-note-candidates.json 时带
autoAdopted=True，由 C# 识别管线作为自动补录的手工音符并入修订，并走统一自动排版；
低置信候选仍留在 artifact 与 structured warning 中，等待工作台人工确认补录。
本模块不直接改 notes 或标注。主引擎失败或 Copisteria 不可用时只记录错误，不影响 Audiveris 主流程。
"""
from __future__ import annotations

import json
import math
import os
import shutil
import time
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

ENABLE_ENV = "MUSICRECOGNITION_AUXILIARY_NOTE_SCAN"
VERSION = 3
TOLERANCE_INTERLINE = 1.25
MIN_TOLERANCE = 16.0
WARNING_PREFIX = "auxiliary-note:"
# 自动补录阈值：只把两项置信度都足够高的候选当作可自动排版；其余留给人工确认。
AUTO_ADOPT_CONFIDENCE = 0.90
AUTO_ADOPT_STAFF_POSITION_CONFIDENCE = 0.90
STEPS = {"C", "D", "E", "F", "G", "A", "B"}
FIELDS = ("staff", "system", "measure", "part", "voice", "staffInPart")


def enabled():
    return os.environ.get(ENABLE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def manifest_version():
    """返回写入 manifest 的缓存指纹；关闭时为 0（缺字段的旧 raw 也按 0 处理）。"""
    if not enabled():
        return 0
    try:
        from recognition.copisteria_adapter import COPISTERIA_VERSION
        version = COPISTERIA_VERSION
    except Exception:
        version = "unavailable"
    return f"{VERSION}.copisteria-{version}"


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _center(note):
    bounds = note.get("bounds")
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return None
    x, y, w, h = (_number(value) for value in bounds)
    if w <= 0 or h <= 0:
        return None
    return x + w / 2.0, y + h / 2.0


def _mode(values, default=0):
    values = [int(value) for value in values if isinstance(value, (int, float))]
    return Counter(values).most_common(1)[0][0] if values else default


def _probability(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0.0 <= value <= 1.0


def _adoption(confidence, staff_position_confidence, detector_candidate):
    """只自动补录检测置信度与音位置信度都高的候选；返回 (是否自动, 需人工的原因列表)。"""
    review = []
    if confidence is None:
        review.append("missing-confidence")
    elif confidence < AUTO_ADOPT_CONFIDENCE:
        review.append("low-confidence")
    if staff_position_confidence is None:
        review.append("missing-pitch-confidence")
    elif staff_position_confidence < AUTO_ADOPT_STAFF_POSITION_CONFIDENCE:
        review.append("low-pitch-confidence")
    if detector_candidate:
        review.append("subthreshold-detection")
    return not review, review


def _pitch(note):
    step = str(note.get("step") or "").strip().upper()
    alter = note.get("alter", 0)
    octave = note.get("octave")
    if step not in STEPS or not isinstance(alter, int) or isinstance(alter, bool) or not -2 <= alter <= 2:
        return None
    if not isinstance(octave, int) or isinstance(octave, bool) or not 0 <= octave <= 9:
        return None
    return {"step": step, "alter": alter, "octave": octave}


def build_candidates(notes_data, copisteria_notes):
    """按空间覆盖把 Copisteria 音符和 Audiveris 对账，返回未覆盖候选与字段映射诊断。"""
    audiveris = [note for note in notes_data.get("notes") or [] if isinstance(note, dict) and _center(note)]
    copisteria = [note for note in copisteria_notes or [] if isinstance(note, dict) and _center(note)]
    interline = _number(notes_data.get("interline"), 18.0) or 18.0
    tolerance = max(MIN_TOLERANCE, TOLERANCE_INTERLINE * interline)
    audiveris_points = [(_center(note), note) for note in audiveris]
    pairs = []
    extras = []
    for note in copisteria:
        point = _center(note)
        nearest = None
        for aud_point, aud_note in audiveris_points:
            distance = math.hypot(point[0] - aud_point[0], point[1] - aud_point[1])
            if nearest is None or distance < nearest[0]:
                nearest = (distance, aud_note)
        if nearest is not None and nearest[0] <= tolerance:
            pairs.append((nearest[1], note, nearest[0]))
        else:
            extras.append((note, nearest[0] if nearest else None))
    # 两套引擎的编号体系不同（Copisteria 的 system/staff 从 0 开始）；从已匹配音符学习字段偏移，
    # 不把本页的 +1 经验写死到其他页面/字体。
    # 注意偏移可能随谱表组变化：实测 Guren 第 2 页前 3 组 measure 偏移为 0、后 3 组为 +1；
    # 因此优先用同一 (Copisteria system, staff) 已匹配音符的局部众数，缺失时按 system 回退，最后才用全页众数。
    offsets = {name: _mode([aud.get(name) - note.get(name) for aud, note, _ in pairs if isinstance(aud.get(name), (int, float)) and isinstance(note.get(name), (int, float))], default=(1 if name in {"staff", "system"} else 0)) for name in FIELDS}
    groups = defaultdict(list)
    systems = defaultdict(list)
    for aud, note, _ in pairs:
        groups[(note.get("system"), note.get("staff"))].append((aud, note))
        systems[note.get("system")].append((aud, note))
    def _pool_offsets(pool):
        result = {}
        for name in FIELDS:
            values = [aud.get(name) - note.get(name) for aud, note in pool if isinstance(aud.get(name), (int, float)) and isinstance(note.get(name), (int, float))]
            value = _mode(values, default=None)
            if value is not None:
                result[name] = value
        return result
    group_offsets = {key: _pool_offsets(pool) for key, pool in groups.items()}
    system_offsets = {key: _pool_offsets(pool) for key, pool in systems.items()}

    def _resolve_offset(name, note):
        local = group_offsets.get((note.get("system"), note.get("staff")), {})
        if name in local:
            return local[name]
        # staff/system/measure/staffInPart 在同谱表组内通常一致，局部样本不足时整组借用。
        if name in {"staff", "system", "measure", "staffInPart"}:
            by_system = system_offsets.get(note.get("system"), {})
            if name in by_system:
                return by_system[name]
        return offsets[name]

    known_staffs = {int(note["staff"]) for note in audiveris if isinstance(note.get("staff"), (int, float))}
    candidates = []
    seen = set()
    skipped = 0
    for note, nearest_distance in extras:
        pitch = _pitch(note)
        point = _center(note)
        if pitch is None or point is None:
            skipped += 1
            continue
        mapped = {name: int(note.get(name, 0)) + _resolve_offset(name, note) for name in FIELDS}
        if mapped["staff"] not in known_staffs or mapped["measure"] < 1 or mapped["part"] < 1 or mapped["system"] < 1 or mapped["staff"] < 1 or mapped["voice"] < 0:
            skipped += 1
            continue
        key = (mapped["staff"], round(point[0] / max(1.0, tolerance)), round(point[1] / max(1.0, tolerance)), pitch["step"], pitch["alter"], pitch["octave"])
        if key in seen:
            continue
        seen.add(key)
        bounds = note.get("bounds") or [0, 0, 0, 0]
        confidence = note.get("confidence")
        confidence = round(float(confidence), 4) if _probability(confidence) else None
        staff_position = note.get("staffPositionConfidence")
        staff_position = round(float(staff_position), 4) if _probability(staff_position) else None
        detector_candidate = note.get("detectorCandidate") is True
        auto_adopted, review_reasons = _adoption(confidence, staff_position, detector_candidate)
        candidates.append({
            "x": round(point[0], 1), "y": round(point[1], 1),
            "w": round(_number(bounds[2]), 1), "h": round(_number(bounds[3]), 1),
            **mapped, "pitch": pitch,
            "nearestAudiverisDistance": None if nearest_distance is None else round(nearest_distance, 1),
            "confidence": confidence,
            "staffPositionConfidence": staff_position,
            "detectorCandidate": detector_candidate,
            "autoAdopted": auto_adopted,
            "reviewReasons": review_reasons,
        })
    candidates.sort(key=lambda item: (item["system"], item["staff"], item["measure"], item["y"], item["x"], item["pitch"]["step"], item["pitch"]["alter"]))
    for index, candidate in enumerate(candidates, start=1):
        candidate["id"] = f"aux-{index}"
    auto_adopted = sum(1 for candidate in candidates if candidate["autoAdopted"])
    return candidates, {
        "tolerance": round(tolerance, 2),
        "audiverisNoteCount": len(audiveris),
        "copisteriaNoteCount": len(copisteria),
        "matchedCount": len(pairs),
        "offsets": offsets,
        "localOffsets": {f"{key[0]}:{key[1]}": value for key, value in sorted(group_offsets.items(), key=lambda item: (str(item[0][0]), str(item[0][1])))},
        "skipped": skipped,
        "autoAdoptedCount": auto_adopted,
        "reviewCount": len(candidates) - auto_adopted,
        "autoAdoptThresholds": {"confidence": AUTO_ADOPT_CONFIDENCE, "staffPositionConfidence": AUTO_ADOPT_STAFF_POSITION_CONFIDENCE},
    }


def warning_line(candidate):
    """写入 notes-1.json warnings 的结构化候选；高置信已自动补录的候选也保留，删除自动补录后可重新进入待确认。"""
    pitch = candidate["pitch"]
    line = (f"{WARNING_PREFIX}id={candidate['id']};x={candidate['x']};y={candidate['y']};w={candidate['w']};h={candidate['h']};"
            f"staff={candidate['staff']};staffInPart={candidate['staffInPart']};system={candidate['system']};measure={candidate['measure']};part={candidate['part']};voice={candidate['voice']};"
            f"step={pitch['step']};alter={pitch['alter']};octave={pitch['octave']}")
    if candidate.get("confidence") is not None:
        line += f";confidence={candidate['confidence']}"
        if candidate.get("staffPositionConfidence") is not None:
            line += f";staffPositionConfidence={candidate['staffPositionConfidence']}"
        line += f";auto={1 if candidate.get('autoAdopted') else 0}"
    return line


def scan(notes_data, attempt, source, root, on_progress=None):
    """在同一识别 attempt 上运行 Copisteria，返回候选 artifact 载荷；临时副本用完即删。

    调用方负责捕获异常并降级：辅助扫描失败不能影响 Audiveris 主结果发布。
    on_progress 可选，接收本阶段内 0–100 的完成比例与阶段名。
    """
    def emit_progress(fraction, stage):
        if on_progress is None:
            return
        try:
            on_progress(max(0, min(100, int(round(fraction)))), stage)
        except Exception:
            pass

    attempt = Path(attempt)
    auxiliary_dir = attempt / "auxiliary-copisteria"
    if auxiliary_dir.exists():
        shutil.rmtree(auxiliary_dir)
    auxiliary_dir.mkdir(parents=True)
    local_started = time.monotonic()
    emit_progress(2, "auxiliary-prepare")
    try:
        for name in ("engine-input.png", "recognition.png"):
            source_image = attempt / name
            if not source_image.is_file():
                raise FileNotFoundError(f"Auxiliary scan input is missing: {name}")
            shutil.copyfile(source_image, auxiliary_dir / name)
        from recognition.copisteria_adapter import COPISTERIA_VERSION, detector_name, recognize_page
        # recognize_page 只看 root/preprocess；engine-input.png 已按本次预处理生成，不再重复处理。
        auxiliary_args = SimpleNamespace(root=root, preprocess="none")
        # 模型加载/推理占本阶段 2%–90%，随 Copisteria 内部阶段推进；候选对账占最后 10%。
        recognize_page(auxiliary_args, auxiliary_dir, source, local_started,
                       on_progress=lambda fraction, stage: emit_progress(2 + 0.88 * fraction, stage))
        emit_progress(92, "auxiliary-candidates")
        copisteria = json.loads((auxiliary_dir / "notes-1.json").read_text(encoding="utf-8"))
        candidates, diagnostics = build_candidates(notes_data, copisteria.get("notes") or [])
        emit_progress(100, "auxiliary-done")
        return {
            "schemaVersion": 1, "scan": "copisteria-auxiliary", "version": VERSION,
            "engine": copisteria.get("engine") or f"Copisteria {COPISTERIA_VERSION}",
            "detector": detector_name(), "status": "ok",
            "candidates": candidates, **diagnostics,
            "elapsedSeconds": round(time.monotonic() - local_started, 2),
        }
    finally:
        shutil.rmtree(auxiliary_dir, ignore_errors=True)


def failure_payload(error):
    """辅助扫描失败时的审计载荷；不产生候选、不产生 warning。"""
    code = getattr(error, "code", None) or type(error).__name__
    return {"schemaVersion": 1, "scan": "copisteria-auxiliary", "version": VERSION, "status": "failed", "errorCode": str(code), "candidates": []}