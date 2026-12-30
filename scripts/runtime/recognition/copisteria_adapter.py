"""Optional Copisteria OMR adapter. Heavy imports stay inside functions."""
from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image

from operations.common import PipelineError
from recognition.copisteria_validation import COPISTERIA_VERSION, ENGINE_NAME

DEFAULT_DETECTOR = "28m"
DEFAULT_DEVICE = "cpu"
DEFAULT_INTERLINE = 20
DETECTOR_WEIGHTS = {
    "28m": "small/v7_obj-recall-30m_best.pt",
    "2m": "small/v7_obj-recall_best.pt",
}
DETECTOR_ALIASES = {
    "28m": "28m",
    "30m": "28m",
    "v7_obj-recall-30m_best": "28m",
    "v7_obj-recall-30m_best.pt": "28m",
    "2m": "2m",
    "v7_obj-recall_best": "2m",
    "v7_obj-recall_best.pt": "2m",
}
MXL_CONTAINER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<container>\n'
    '  <rootfiles>\n'
    '    <rootfile full-path="score.musicxml" media-type="application/vnd.recordare.musicxml+xml"/>\n'
    '  </rootfiles>\n'
    '</container>\n'
)
_PITCH_NAME_RE = re.compile(r"^\s*([A-Ga-g])([#b♯♭]*)(-?\d+)\s*$")


def detector_name(value=None):
    raw = (value if value is not None else os.environ.get("COPISTERIA_DETECTOR", DEFAULT_DETECTOR)).strip().lower()
    if not raw:
        raw = DEFAULT_DETECTOR
    normalized = DETECTOR_ALIASES.get(raw)
    if normalized is None:
        raise PipelineError("copisteria-unavailable", f"Unsupported COPISTERIA_DETECTOR={raw!r}; use 28m (default) or 2m.")
    return normalized


def device_name(value=None):
    raw = (value if value is not None else os.environ.get("COPISTERIA_DEVICE", DEFAULT_DEVICE)).strip().lower()
    return raw or DEFAULT_DEVICE


def resolve_root(root=None):
    configured = os.environ.get("COPISTERIA_ROOT", "").strip()
    if configured:
        return Path(configured).expanduser()
    if root is None:
        root = Path(__file__).resolve().parents[3]
    return Path(root) / ".tools" / "copisteria"


def resolve_model_paths(root, detector):
    models = Path(root) / "models"
    return models / "evidence-2m.pt", models / DETECTOR_WEIGHTS[detector]


def _require_available(root, detector):
    root = Path(root)
    source = root / "src" / "copisteria"
    if not source.is_dir():
        raise PipelineError("copisteria-unavailable", f"Copisteria source is missing at {source}. Set COPISTERIA_ROOT or run scripts/setup/bootstrap-copisteria.ps1.")
    evidence, detector_path = resolve_model_paths(root, detector)
    taxonomy = root / "models" / "yolo_v7_taxonomy.json"
    missing = [str(path) for path in (evidence, detector_path, taxonomy) if not path.is_file()]
    if missing:
        raise PipelineError("copisteria-unavailable", "Copisteria model weights are missing: " + ", ".join(missing) + ". Run scripts/setup/bootstrap-copisteria.ps1 or point COPISTERIA_ROOT at a provisioned Copisteria root.")


def _import_copisteria(root):
    source = str(Path(root) / "src")
    if source not in sys.path:
        sys.path.insert(0, source)
    try:
        pipeline = importlib.import_module("copisteria.pipeline")
        revise = importlib.import_module("copisteria.revise")
        read = importlib.import_module("copisteria.read")
        write = importlib.import_module("copisteria.write")
    except (ImportError, OSError) as error:
        raise PipelineError("copisteria-unavailable", f"Cannot import Copisteria from {source}: {error}. Install its Python dependencies (numpy, pillow, scipy, opencv-python, torch, torchvision) into the runtime Python.") from error
    inputs_fn = getattr(pipeline, "inputs", None)
    if not callable(inputs_fn):
        try:
            inputs_module = importlib.import_module("copisteria.pipeline.inputs")
            inputs_fn = getattr(inputs_module, "inputs", inputs_module if callable(inputs_module) else None)
        except (ImportError, OSError):
            inputs_fn = None
    read_revised = getattr(revise, "read_revised", None)
    load_model = getattr(read, "load_model", None)
    write_fn = getattr(write, "write", None)
    missing = [
        name for name, value in (
            ("copisteria.pipeline.inputs", inputs_fn),
            ("copisteria.revise.read_revised", read_revised),
            ("copisteria.read.load_model", load_model),
            ("copisteria.write.write", write_fn),
        ) if not callable(value)
    ]
    if missing:
        raise PipelineError("copisteria-unavailable", "Copisteria package is missing expected entry points: " + ", ".join(missing) + ". Install Copisteria 1.3.4.")
    return {"inputs": inputs_fn, "read_revised": read_revised, "load_model": load_model, "write_module": write, "write": write_fn}


def load_copisteria_model(load_model, evidence_path, detector_path, device, models_root=None, detector_key=None):
    evidence = str(evidence_path)
    detector = str(detector_path)
    models = str(models_root) if models_root is not None else None
    detector_key = detector_key or Path(detector).stem
    try:
        signature = inspect.signature(load_model)
    except (TypeError, ValueError):
        signature = None
    if signature is not None:
        positional = []
        kwargs = {}
        unknown_required = False
        for parameter in signature.parameters.values():
            if parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                continue
            name = parameter.name.lower()
            value = None
            if ("evidence" in name or "checkpoint" in name or "weights_path" in name or "model_path" in name
                    or name in ("path", "weights", "model")):
                value = evidence
            elif "device" in name:
                value = device
            elif ("det" in name or "obj" in name) and "size" in name:
                value = detector_key
            elif "det" in name or "detector" in name or name.startswith("obj"):
                value = detector
            elif models is not None and (
                    name in ("models", "models_root", "weights_root")
                    or (("model" in name or "weight" in name) and any(token in name for token in ("dir", "root", "folder")))):
                value = models
            elif parameter.default is inspect.Parameter.empty:
                unknown_required = True
            if value is not None:
                if parameter.kind is inspect.Parameter.POSITIONAL_ONLY:
                    positional.append(value)
                else:
                    kwargs[parameter.name] = value
        if not unknown_required:
            try:
                return load_model(*positional, **kwargs)
            except Exception as error:
                raise PipelineError("copisteria-unavailable", f"Cannot load Copisteria weights from {evidence} and {detector}: {error}") from error
        candidates = [
            (evidence, detector, device),
            (evidence, detector),
            (detector, evidence, device),
            (detector, evidence),
        ]
        for arguments in candidates:
            try:
                signature.bind(*arguments)
            except TypeError:
                continue
            try:
                return load_model(*arguments)
            except Exception as error:
                raise PipelineError("copisteria-unavailable", f"Cannot load Copisteria weights from {evidence} and {detector}: {error}") from error
        raise PipelineError("copisteria-unavailable", f"Cannot call copisteria.read.load_model with weights {evidence} and {detector}; signature={signature}")
    for arguments in ((evidence, detector, device), (evidence, detector), (evidence, device), (evidence,)):
        try:
            return load_model(*arguments)
        except Exception as error:
            if len(arguments) == 1:
                raise PipelineError("copisteria-unavailable", f"Cannot load Copisteria weights from {evidence} and {detector}: {error}") from error
    raise PipelineError("copisteria-unavailable", f"Cannot call copisteria.read.load_model with weights {evidence} and {detector}")


def _get_attr(obj, name, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _first_value(obj, names):
    for name in names:
        value = _get_attr(obj, name, None)
        if value is not None:
            return value
    return None


def _as_int(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return int(value)
    try:
        if hasattr(value, "__index__"):
            return int(value.__index__())
    except Exception:
        pass
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if math.isfinite(number) and number.is_integer() else None


def _as_float(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _normalize_step(value):
    if isinstance(value, str):
        text = value.strip()
        if len(text) == 1 and text.upper() in "CDEFGAB":
            return text.upper()
    return None


def _parse_pitch_name(value):
    if not isinstance(value, str):
        return None
    match = _PITCH_NAME_RE.match(value)
    if not match:
        return None
    accidental = match.group(2)
    alter = accidental.count("#") + accidental.count("♯") - accidental.count("b") - accidental.count("♭")
    return match.group(1).upper(), alter, int(match.group(3))


def _pitch_from_object(obj, depth=0):
    if obj is None or depth > 2:
        return None
    if isinstance(obj, str):
        return _parse_pitch_name(obj)
    if isinstance(obj, (tuple, list)) and len(obj) == 3:
        step = _normalize_step(obj[0])
        alter = _as_int(obj[1])
        octave = _as_int(obj[2])
        if step is not None and alter is not None and octave is not None:
            return step, alter, octave
    if isinstance(obj, dict) or hasattr(obj, "__dict__") or hasattr(obj, "step"):
        step = _normalize_step(_first_value(obj, ("step", "pitchStep", "pitch_step", "letter")))
        octave = _as_int(_first_value(obj, ("octave", "pitchOctave", "pitch_octave", "oct")))
        if step is not None and octave is not None:
            alter_raw = _first_value(obj, ("alter", "pitchAlter", "pitch_alter", "accidental", "acc"))
            alter = 0 if alter_raw is None else _as_int(alter_raw)
            if alter is not None:
                return step, alter, octave
        for name in ("pitch", "name", "pitch_name", "pitchName", "scientific"):
            value = _first_value(obj, (name,))
            if value is not None and value is not obj:
                nested = _pitch_from_object(value, depth + 1)
                if nested is not None:
                    return nested
    return None


def _local_tag(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child_by_local(element, name):
    for child in element:
        if _local_tag(child.tag) == name:
            return child
    return None


def _pitch_from_xml_pitch(pitch):
    step_el = _child_by_local(pitch, "step")
    octave_el = _child_by_local(pitch, "octave")
    if step_el is None or octave_el is None or step_el.text is None or octave_el.text is None:
        return None
    step = _normalize_step(step_el.text)
    alter_el = _child_by_local(pitch, "alter")
    alter_text = alter_el.text if alter_el is not None and alter_el.text is not None else "0"
    try:
        octave = int(octave_el.text.strip())
        alter = int(round(float(alter_text)))
    except ValueError:
        return None
    if step is None:
        return None
    return step, alter, octave


def _pitch_from_xml_element(element):
    if not isinstance(element, ET.Element):
        return None
    tag = _local_tag(element.tag)
    if tag == "pitch":
        return _pitch_from_xml_pitch(element)
    if tag == "note":
        pitch = _child_by_local(element, "pitch")
        return _pitch_from_xml_pitch(pitch) if pitch is not None else None
    notes = [child for child in element.iter() if _local_tag(child.tag) == "note"]
    if len(notes) == 1:
        pitch = _child_by_local(notes[0], "pitch")
        if pitch is not None:
            return _pitch_from_xml_pitch(pitch)
    return None


def _musicxml_note_metadata(musicxml):
    try:
        root = ET.fromstring(musicxml)
    except (ET.ParseError, TypeError) as error:
        raise PipelineError("copisteria-mapping-failed", "Copisteria writer returned invalid MusicXML") from error
    parts = [child for child in list(root) if _local_tag(child.tag) == "part"]
    if _local_tag(root.tag) == "part":
        parts = [root]
    entries = []
    for part_index, part in enumerate(parts, start=1):
        measure_seq = 0
        for measure in list(part):
            if _local_tag(measure.tag) != "measure":
                continue
            measure_seq += 1
            try:
                measure_no = int(str(measure.attrib.get("number", "")).strip())
            except ValueError:
                measure_no = measure_seq
            for child in list(measure):
                if _local_tag(child.tag) != "note":
                    continue
                # Copisteria 会在某声部提前结束小节时补一个 print-object="no" 的隐藏休止符占位；
                # 它由 writer 直接写 XML，不经过 _note 钩子，因此不属于 captured 调用，也不是谱面上的音符。
                if str(child.attrib.get("print-object", "")).strip().lower() == "no" and _child_by_local(child, "rest") is not None:
                    continue
                pitch_element = _child_by_local(child, "pitch")
                staff_element = _child_by_local(child, "staff")
                voice_element = _child_by_local(child, "voice")
                staff_no = _as_int(staff_element.text) if staff_element is not None and staff_element.text else 1
                if staff_no is None or staff_no < 1:
                    staff_no = 1
                voice_no = _as_int(voice_element.text) if voice_element is not None and voice_element.text else None
                entries.append({
                    "pitch": _pitch_from_xml_pitch(pitch_element) if pitch_element is not None else None,
                    "part": part_index,
                    "measure": measure_no,
                    "staffInPart": staff_no - 1,
                    "voice": voice_no,
                })
    return entries


def reconcile_pitches_from_musicxml(musicxml, captured):
    """Attach final MusicXML pitches and note location metadata to captured writer events."""
    if not captured:
        return captured
    xml_notes = _musicxml_note_metadata(musicxml)
    if len(xml_notes) != len(captured):
        raise PipelineError("copisteria-mapping-failed",
            f"Copisteria writer emitted {len(xml_notes)} MusicXML notes for {len(captured)} captured writer calls")
    for entry, xml in zip(captured, xml_notes):
        entry["pitch"] = xml["pitch"]
        fields = dict(entry.get("fields") or {})
        fields["part"] = xml["part"]
        fields["measure"] = xml["measure"]
        fields["staffInPart"] = xml["staffInPart"]
        if xml["voice"] is not None:
            fields["voice"] = xml["voice"]
        entry["fields"] = fields
        defaults = set(entry.get("defaults") or ())
        defaults.difference_update(("part", "measure", "staffInPart"))
        if xml["voice"] is not None:
            defaults.discard("voice")
        entry["defaults"] = sorted(defaults)
    return captured


def _pitch_from_text(value):
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped:
        return None
    parsed = _parse_pitch_name(stripped)
    if parsed is not None:
        return parsed
    if "<" not in stripped:
        return None
    try:
        element = ET.fromstring(stripped)
    except ET.ParseError:
        try:
            element = ET.fromstring("<root>" + stripped + "</root>")
        except ET.ParseError:
            return None
    return _pitch_from_xml_element(element)


def _pitch_from_any(value):
    if value is None:
        return None
    if isinstance(value, ET.Element):
        pitch = _pitch_from_xml_element(value)
        if pitch is not None:
            return pitch
    if isinstance(value, (str, bytes)):
        pitch = _pitch_from_text(value)
        if pitch is not None:
            return pitch
    pitch = _pitch_from_object(value)
    if pitch is not None:
        return pitch
    if isinstance(value, dict):
        for key in ("note", "xml", "text", "element", "result"):
            if key in value:
                pitch = _pitch_from_any(value[key])
                if pitch is not None:
                    return pitch
    if isinstance(value, (list, tuple)):
        for item in value:
            pitch = _pitch_from_any(item)
            if pitch is not None:
                return pitch
    return None


def _snapshot_containers(args, kwargs):
    snapshots = []
    for value in (*args, *kwargs.values()):
        if isinstance(value, list):
            snapshots.append(("list", value, len(value)))
        elif isinstance(value, ET.Element):
            snapshots.append(("element", value, len(value)))
    return snapshots


def _pitch_from_containers(snapshots):
    for kind, container, before in snapshots:
        if kind == "list":
            for item in container[before:]:
                pitch = _pitch_from_any(item)
                if pitch is not None:
                    return pitch
        else:
            children = list(container)
            for child in children[before:]:
                pitch = _pitch_from_any(child)
                if pitch is not None:
                    return pitch
    return None


def _bound_arguments(function, args, kwargs):
    try:
        return dict(inspect.signature(function).bind_partial(*args, **kwargs).arguments)
    except (TypeError, ValueError):
        return {}


def _iter_sources(event, bound):
    sources = []
    if event is not None:
        sources.append(event)
    if bound:
        sources.append(bound)
    for value in bound.values():
        if value is event:
            continue
        if isinstance(value, (tuple, list)):
            sources.extend(value)
        else:
            sources.append(value)
    return sources


def _find_event(args, kwargs):
    for value in (*args, *kwargs.values()):
        if isinstance(value, dict) and "si" in value:
            return value
        if value is not None and not isinstance(value, (str, bytes, int, float, bool)) and hasattr(value, "si"):
            return value
    return None


def _extract_si(event, bound):
    if event is not None:
        value = _as_int(_first_value(event, ("si", "symbol_index", "sym_index", "symbol", "sym")))
        if value is not None:
            return value
    for source in _iter_sources(None, bound):
        if source is None or isinstance(source, (str, bytes, int, float, bool)):
            continue
        for alias in ("si", "symbol_index", "sym_index", "symbol", "sym"):
            value = _as_int(_get_attr(source, alias, None))
            if value is not None:
                return value
    return None


FIELD_ALIASES = {
    "measure": ("measure", "measure_number", "measureNumber", "bar", "bar_number", "barNumber"),
    "part": ("part", "part_id", "partId", "part_index", "partIndex"),
    "staff": ("staff", "staff_id", "staffId", "staff_index", "staffIndex"),
    "voice": ("voice", "voice_id", "voiceId", "voice_index", "voiceIndex"),
    "system": ("system", "system_id", "systemId", "system_index", "systemIndex"),
    "staffInPart": ("staffInPart", "staff_in_part", "staff_inPart"),
    "chordId": ("chordId", "chord_id", "chord", "chord_index", "chordIndex"),
}


def _extract_fields(event, bound):
    sources = _iter_sources(event, bound)
    fields = {}
    defaults = []
    for name, aliases in FIELD_ALIASES.items():
        value = None
        for source in sources:
            if source is None or isinstance(source, (str, bytes, int, float, bool)):
                continue
            for alias in aliases:
                parsed = _as_int(_get_attr(source, alias, None))
                if parsed is not None:
                    value = parsed
                    break
            if value is not None:
                break
        if value is None and name in ("measure", "part", "staff", "voice"):
            value = 1
            defaults.append(name)
        fields[name] = value
    if fields.get("staffInPart") is None and fields.get("staff") is not None:
        fields["staffInPart"] = max(0, fields["staff"] - 1)
    return fields, defaults


def _pitch_from_call(result, snapshots, event, bound):
    pitch = _pitch_from_any(result)
    if pitch is not None:
        return pitch
    pitch = _pitch_from_containers(snapshots)
    if pitch is not None:
        return pitch
    sources = _iter_sources(event, bound)
    for source in sources:
        if source is None or isinstance(source, (str, bytes, int, float, bool)):
            continue
        step = _normalize_step(_first_value(source, ("step",)))
        octave = _as_int(_first_value(source, ("octave",)))
        if step is not None and octave is not None:
            alter = _as_int(_first_value(source, ("alter",)))
            return step, 0 if alter is None else alter, octave
    for source in sources:
        pitch = _pitch_from_object(source)
        if pitch is not None:
            return pitch
    return None


def write_with_event_capture(write_module, rd, image):
    write_fn = getattr(write_module, "write", None)
    if not callable(write_fn):
        raise PipelineError("copisteria-unavailable", "Copisteria write.write entry point is unavailable")
    namespace = getattr(write_fn, "__globals__", None)
    if isinstance(namespace, dict) and callable(namespace.get("_note")):
        target, original_note = namespace, namespace["_note"]
    else:
        target, original_note = write_module, getattr(write_module, "_note", None)
    if not callable(original_note):
        raise PipelineError("copisteria-unavailable", "Copisteria write module does not expose _note; install Copisteria 1.3.4 so final pitches can be tied to Event.si anchors.")
    captured = []
    def spy(*args, **kwargs):
        snapshots = _snapshot_containers(args, kwargs)
        result = original_note(*args, **kwargs)
        bound = _bound_arguments(original_note, args, kwargs)
        event = _find_event(args, kwargs)
        fields, defaults = _extract_fields(event, bound)
        captured.append({
            "pitch": _pitch_from_call(result, snapshots, event, bound),
            "si": _extract_si(event, bound),
            "fields": fields,
            "defaults": defaults,
        })
        return result
    if isinstance(target, dict):
        target["_note"] = spy
    else:
        setattr(target, "_note", spy)
    try:
        musicxml = write_fn(rd, texts=None, image=image)
    finally:
        if isinstance(target, dict):
            target["_note"] = original_note
        else:
            setattr(target, "_note", original_note)
    return musicxml, captured


def _box_values(box):
    if isinstance(box, dict):
        for keys in (("x0", "y0", "x1", "y1"), ("left", "top", "right", "bottom")):
            if all(key in box for key in keys):
                return tuple(box[key] for key in keys)
        if all(key in box for key in ("x", "y", "w", "h")):
            x, y, w, h = (box[key] for key in ("x", "y", "w", "h"))
            return x, y, x + w, y + h
    for names in (("x0", "y0", "x1", "y1"), ("left", "top", "right", "bottom")):
        if all(hasattr(box, name) for name in names):
            return tuple(getattr(box, name) for name in names)
    if isinstance(box, (list, tuple)) and len(box) == 4:
        return tuple(box)
    if box is not None and not isinstance(box, (str, bytes)) and hasattr(box, "__iter__"):
        values = list(box)
        if len(values) == 4:
            return tuple(values)
    raise PipelineError("copisteria-mapping-failed", f"Unsupported Copisteria symbol box: {box!r}")


def _box_to_bounds(box, width, height):
    values = _box_values(box)
    numbers = []
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError) as error:
            raise PipelineError("copisteria-mapping-failed", f"Copisteria symbol box has a non-numeric coordinate: {values!r}") from error
        if not math.isfinite(number):
            raise PipelineError("copisteria-mapping-failed", f"Copisteria symbol box has a non-finite coordinate: {values!r}")
        numbers.append(number)
    x0, y0, x1, y1 = numbers
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x0 = max(0.0, min(float(width), x0))
    x1 = max(0.0, min(float(width), x1))
    y0 = max(0.0, min(float(height), y0))
    y1 = max(0.0, min(float(height), y1))
    if x1 <= x0 or y1 <= y0:
        raise PipelineError("copisteria-mapping-failed", f"Copisteria symbol box is outside the image: {values!r}")
    return [x0, y0, x1 - x0, y1 - y0]


def estimate_interline(rd):
    layout = _get_attr(rd, "layout", None)
    for obj in (rd, layout):
        if obj is None:
            continue
        for name in ("interline", "sp", "staff_space", "staffSpace", "line_space", "lineSpace", "line_gap", "lineGap"):
            value = _as_float(_get_attr(obj, name, None))
            if value is not None and value > 0:
                return max(1, int(round(value)))
    return DEFAULT_INTERLINE


def build_notes(rd, captured, width, height, engine=ENGINE_NAME):
    layout = _get_attr(rd, "layout", None)
    syms = _get_attr(layout, "syms", None)
    if syms is None:
        raise PipelineError("copisteria-mapping-failed", "Copisteria reading does not expose layout.syms")
    tokens = _get_attr(rd, "tok", None)
    notes = []
    default_metadata = False
    for call_index, call in enumerate(captured):
        pitch = call.get("pitch")
        if pitch is None:
            continue
        si = call.get("si")
        if si is None:
            raise PipelineError("copisteria-mapping-failed", f"Copisteria writer event #{call_index} has no symbol index (si)")
        if isinstance(si, bool) or not isinstance(si, int) or si < 0 or si >= len(syms):
            raise PipelineError("copisteria-mapping-failed", f"Copisteria writer event #{call_index} references invalid symbol index {si!r}")
        try:
            symbol = syms[si]
        except (IndexError, KeyError, TypeError) as error:
            raise PipelineError("copisteria-mapping-failed", f"Copisteria symbol index {si} is unavailable") from error
        box = _get_attr(symbol, "box", None)
        if box is None:
            raise PipelineError("copisteria-mapping-failed", f"Copisteria symbol {si} has no box")
        bounds = _box_to_bounds(box, width, height)
        fields = dict(call.get("fields") or {})
        defaults = set(call.get("defaults") or ())
        symbol_staff = _as_int(_get_attr(symbol, "staff", None))
        if symbol_staff is not None and symbol_staff >= 0:
            fields["staff"] = symbol_staff
            defaults.discard("staff")
            staves = _get_attr(layout, "staves", None)
            if fields.get("system") is None and staves is not None:
                try:
                    system_index = _as_int(_get_attr(staves[symbol_staff], "system", None))
                except (IndexError, KeyError, TypeError):
                    system_index = None
                if system_index is not None:
                    fields["system"] = system_index
        if "voice" in defaults and tokens is not None:
            try:
                token = tokens[si]
            except (IndexError, KeyError, TypeError):
                token = None
            if token is not None:
                voice_obj = _get_attr(token, "voice", None)
                voice = _as_int(_get_attr(voice_obj, "v", voice_obj))
                if voice is not None:
                    fields["voice"] = voice
                    defaults.discard("voice")
        if defaults:
            default_metadata = True
        note = {
            "interId": len(notes) + 1,
            "measure": fields.get("measure", 1),
            "part": fields.get("part", 1),
            "staff": fields.get("staff", 1),
            "voice": fields.get("voice", 1),
            "step": pitch[0],
            "alter": pitch[1],
            "octave": pitch[2],
            "bounds": bounds,
        }
        # 保留 Copisteria 的检测置信度与音位属性置信度，供辅助漏音对账区分高/低置信候选。
        # 主引擎产物只是多带诊断字段，既有校验与 C# 解析会忽略未知字段。
        confidence = getattr(symbol, "p", None)
        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and math.isfinite(confidence):
            note["confidence"] = round(float(confidence), 4)
        attr_p = getattr(symbol, "attr_p", None)
        staff_position_confidence = attr_p.get("staff_position") if isinstance(attr_p, dict) else None
        if isinstance(staff_position_confidence, (int, float)) and not isinstance(staff_position_confidence, bool) and math.isfinite(staff_position_confidence):
            note["staffPositionConfidence"] = round(float(staff_position_confidence), 4)
        if getattr(symbol, "cand", False):
            note["detectorCandidate"] = True
        for name in ("system", "chordId", "staffInPart"):
            value = fields.get(name)
            if value is not None:
                note[name] = value
        if "staffInPart" not in note:
            note["staffInPart"] = max(0, note["staff"] - 1)
        notes.append(note)
    warnings = ["copisteria-default-metadata"] if default_metadata else []
    return {
        "sheet": 1,
        "width": int(width),
        "height": int(height),
        "interline": estimate_interline(rd),
        "engine": engine,
        "headCount": len(notes),
        "unsupported": [],
        "notes": notes,
        "warnings": warnings,
    }


def pack_mxl(musicxml_text, path):
    if isinstance(musicxml_text, bytes):
        musicxml_text = musicxml_text.decode("utf-8")
    if not isinstance(musicxml_text, str) or not musicxml_text.strip():
        raise PipelineError("copisteria-inference-failed", "Copisteria MusicXML text is empty")
    path = Path(path)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("META-INF/container.xml", MXL_CONTAINER)
        archive.writestr("score.musicxml", musicxml_text)
    return path


def _write_binary_mask(attempt):
    try:
        with Image.open(attempt / "recognition.png") as recognition:
            mask = recognition.convert("L").point([0 if value < 128 else 255 for value in range(256)])
            mask.save(attempt / "binary.png")
    except OSError:
        pass


def recognize_page(args, attempt, source, started, on_progress=None):
    def emit_progress(percent, stage):
        if on_progress is None:
            return
        try:
            on_progress(max(0, min(100, int(round(percent)))), stage)
        except Exception:
            pass

    attempt = Path(attempt)
    emit_progress(0, "copisteria-load")
    root = resolve_root(getattr(args, "root", None))
    detector = detector_name()
    device = device_name()
    os.environ["COPISTERIA_DETECTOR"] = detector
    _require_available(root, detector)
    modules = _import_copisteria(root)
    evidence, detector_path = resolve_model_paths(root, detector)
    emit_progress(4, "copisteria-model")
    model = load_copisteria_model(modules["load_model"], evidence, detector_path, device, models_root=root / "models", detector_key=detector)
    emit_progress(14, "copisteria-model")
    image_path = attempt / "engine-input.png"
    if not image_path.is_file():
        raise PipelineError("copisteria-unavailable", "Copisteria input image engine-input.png is missing")
    with Image.open(image_path) as source_image:
        image = source_image.convert("L")
    emit_progress(18, "copisteria-detect")
    try:
        dets, cands, feats = modules["inputs"](image_path, model)
        emit_progress(36, "copisteria-read")
        reading = modules["read_revised"](dets, image.width, image.height, model, device=device, image=image, cands=cands, feats=feats)
    except PipelineError:
        raise
    except Exception as error:
        raise PipelineError("copisteria-inference-failed", "Copisteria page recognition failed: " + str(error)) from error
    emit_progress(72, "copisteria-write")
    try:
        musicxml, captured = write_with_event_capture(modules["write_module"], reading, image)
    except PipelineError:
        raise
    except Exception as error:
        raise PipelineError("copisteria-inference-failed", "Copisteria MusicXML writing failed: " + str(error)) from error
    emit_progress(86, "copisteria-write")
    if isinstance(musicxml, bytes):
        try:
            musicxml = musicxml.decode("utf-8")
        except UnicodeDecodeError as error:
            raise PipelineError("copisteria-inference-failed", "Copisteria returned non-UTF-8 MusicXML") from error
    if not isinstance(musicxml, str) or not musicxml.strip():
        raise PipelineError("copisteria-inference-failed", "Copisteria writer returned empty MusicXML")
    captured = reconcile_pitches_from_musicxml(musicxml, captured)
    with Image.open(attempt / "recognition.png") as recognition:
        width, height = recognition.size
    data = build_notes(reading, captured, width, height)
    (attempt / "notes-1.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    pack_mxl(musicxml, attempt / "score.mxl")
    _write_binary_mask(attempt)
    emit_progress(97, "copisteria-package")
    manifest = {
        "sourceSha256": hashlib.sha256(Path(source).read_bytes()).hexdigest(),
        "engine": ENGINE_NAME,
        "engineKind": "copisteria",
        "preprocessing": getattr(args, "preprocess", "none"),
        "copisteriaVersion": COPISTERIA_VERSION,
        "copisteriaDetector": detector,
        "copisteriaDevice": device,
        "elapsedSeconds": time.monotonic() - started,
    }
    (attempt / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    print(f"copisteria: detector={detector} device={device} notes={len(data['notes'])}", flush=True)
    emit_progress(100, "copisteria-done")
