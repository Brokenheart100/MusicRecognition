"""谱号基准的统一预测适配器。"""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef_benchmark import load_prediction
from clef_font_detector import detect_clefs, CLEF_FONT_DETECTOR_VERSION

BUILTIN_ADAPTERS = ("audiveris", "font-detector", "product")


def _manifest(raw):
    path = raw / "manifest.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _has_notes_after(data, staff_id, x, interline):
    for note in data.get("notes") or []:
        if int(note.get("staff", -1)) != int(staff_id):
            continue
        if float(note.get("chordX", 0.0) or 0.0) > float(x or 0.0) + 0.25 * interline:
            return True
    return False


def _load_external_payload(page, name, spec):
    if isinstance(spec, dict):
        payload = spec
    elif isinstance(spec, (str, Path)):
        path = Path(spec)
        if path.is_dir():
            path = path / (str(page.get("id")) + ".json")
        if not path.exists():
            raise FileNotFoundError(f"external predictions not found for adapter {name}: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON in external predictions for adapter {name}: {path}") from error
    else:
        raise ValueError(f"external predictions for adapter {name} must be an object or path")
    if not isinstance(payload, dict):
        raise ValueError(f"external predictions for adapter {name} must be a JSON object")
    return payload


def predict_page(page, adapter):
    """返回 (events, status, notes_by_inter_id, metadata)。"""
    task_dir = Path(page.get("taskDir") or "")
    raw = task_dir / "raw"
    manifest = _manifest(raw)
    if adapter == "audiveris":
        events, status, notes = load_prediction(page, "engine")
        return events, status, notes, {"name": "audiveris", "version": manifest.get("engine", "Audiveris 5.11.0"), "offline": True, "gating": False}
    if adapter == "product":
        events, status, notes = load_prediction(page, "product")
        return events, status, notes, {"name": "product", "version": manifest.get("pitchRuleVersion"), "offline": True, "gating": True}
    if adapter == "font-detector":
        data_path = raw / "notes-1.json"
        data = json.loads(data_path.read_text(encoding="utf-8"))
        family = manifest.get("musicFamily") or "Bravura"
        audiveris_root = Path(__file__).resolve().parents[2] / ".tools" / "audiveris" / "Audiveris"
        detections = detect_clefs(data, raw / "recognition.png", audiveris_root, family)
        interline = float(data.get("interline") or 20.0)
        events = []
        for detection in detections:
            x = detection.get("x")
            courtesy = not _has_notes_after(data, detection.get("staff"), x, interline)
            events.append({
                "system": detection.get("system"),
                "staff": detection.get("staff"),
                "staffInPart": detection.get("staffInPart"),
                "x": x,
                "kind": detection.get("kind"),
                "size": detection.get("size", "normal"),
                "courtesy": courtesy,
                "active": not courtesy,
                "source": "font",
                "confidence": round(float(detection.get("score") or 0.0), 3),
            })
        notes = {int(item["interId"]): item for item in data.get("notes") or [] if "interId" in item}
        return events, "pass", notes, {"name": "font-detector", "version": CLEF_FONT_DETECTOR_VERSION, "offline": True, "gating": False}
    if adapter.startswith("external:"):
        name = adapter.split(":", 1)[1]
        predictions = page.get("externalPredictions") or {}
        if not isinstance(predictions, dict):
            raise ValueError("externalPredictions must be an object keyed by adapter name")
        spec = predictions.get(name)
        if spec is None:
            raise KeyError("missing external predictions for adapter " + name)
        payload = _load_external_payload(page, name, spec)
        events = payload.get("events") or payload.get("clefs") or payload.get("predictions") or []
        if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
            raise ValueError(f"external predictions for adapter {name} require an events list of objects")
        status = payload.get("status", "pass")
        raw_notes = payload.get("notes") or []
        if not isinstance(raw_notes, list):
            raise ValueError(f"external predictions for adapter {name} require a notes list")
        notes = {int(item["interId"]): item for item in raw_notes if isinstance(item, dict) and "interId" in item}
        if not notes and (raw / "notes-1.json").exists():
            try:
                _, _, notes = load_prediction(page, "product")
            except Exception:
                notes = {}
        raw_meta = payload.get("meta") or {}
        if not isinstance(raw_meta, dict):
            raise ValueError(f"external predictions for adapter {name} require a meta object")
        meta = dict(raw_meta)
        meta.setdefault("name", name)
        return events, status, notes, meta
    raise ValueError("unknown clef adapter: " + str(adapter))
