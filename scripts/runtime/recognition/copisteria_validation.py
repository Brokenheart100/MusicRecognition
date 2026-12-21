"""Copisteria page validation independent of Audiveris xmlX/clef assumptions."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image

from operations.common import PipelineError
from recognition.pitch_validation import musicxml_root
from recognition.preprocess import IDENTITY

COPISTERIA_VERSION = "1.3.4"
ENGINE_NAME = f"Copisteria {COPISTERIA_VERSION}"
STEPS = frozenset("CDEFGAB")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _require(condition, code, message):
    if not condition:
        raise PipelineError(code, message)


def _musicxml_pitch_counter(path):
    try:
        root = musicxml_root(path)
    except (OSError, ValueError, KeyError, StopIteration, zipfile.BadZipFile, ET.ParseError) as error:
        raise PipelineError("pitch-consistency-failed", "Cannot read Copisteria score.mxl: " + str(error)) from error
    pitches = Counter()
    for note in root.findall(".//note"):
        pitch = note.find("pitch")
        if pitch is None:
            continue
        step = (pitch.findtext("step") or "").strip().upper()
        octave_text = pitch.findtext("octave")
        if step not in STEPS or octave_text is None:
            raise PipelineError("pitch-consistency-failed", "Copisteria score.mxl contains an incomplete pitch")
        try:
            octave = int(octave_text)
            alter = int(round(float(pitch.findtext("alter", "0"))))
        except ValueError as error:
            raise PipelineError("pitch-consistency-failed", "Copisteria score.mxl contains a non-numeric pitch") from error
        pitches[(step, alter, octave)] += 1
    return pitches


def validate_copisteria(raw, write=True):
    """Validate Copisteria notes/MusicXML without Audiveris-only anchor rules."""
    raw = Path(raw)
    notes_path = raw / "notes-1.json"
    try:
        data = json.loads(notes_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise PipelineError("copisteria-invalid-output", "Copisteria notes-1.json is missing") from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PipelineError("copisteria-invalid-output", "Cannot read Copisteria notes-1.json: " + str(error)) from error
    _require(isinstance(data, dict), "copisteria-invalid-output", "Copisteria notes-1.json must be a JSON object")
    _require(_is_int(data.get("sheet")) and data["sheet"] == 1, "invalid-note-count", "Copisteria output must describe exactly one sheet")
    width, height = data.get("width"), data.get("height")
    _require(_is_int(width) and width > 0 and _is_int(height) and height > 0, "geometry-mismatch", "Copisteria width/height must be positive integers")
    _require(_is_int(data.get("interline")) and data["interline"] > 0, "copisteria-invalid-output", "Copisteria interline must be a positive integer")
    engine = data.get("engine")
    _require(isinstance(engine, str) and engine.startswith("Copisteria "), "copisteria-invalid-output", "Copisteria notes must declare the Copisteria engine")
    warnings = data.get("warnings")
    _require(isinstance(warnings, list) and all(isinstance(item, str) for item in warnings), "copisteria-invalid-output", "Copisteria warnings must be a list of strings")
    notes = data.get("notes")
    _require(isinstance(notes, list) and notes, "invalid-note-count", "Copisteria produced no notes")
    head_count = data.get("headCount")
    _require(_is_int(head_count) and head_count >= 0, "invalid-note-count", "Copisteria headCount must be a non-negative integer")
    _require(len(notes) <= head_count, "invalid-note-count", "Copisteria notes exceed the detected head count")
    seen = set()
    for index, note in enumerate(notes):
        _require(isinstance(note, dict), "invalid-note-count", f"Copisteria note #{index} must be an object")
        inter_id = note.get("interId")
        _require(_is_int(inter_id) and inter_id > 0, "invalid-note-count", f"Copisteria note #{index} has an invalid interId")
        _require(inter_id not in seen, "invalid-note-count", f"Copisteria note interId {inter_id} is duplicated")
        seen.add(inter_id)
        for name in ("measure", "part", "staff", "voice", "alter", "octave"):
            _require(_is_int(note.get(name)), "copisteria-invalid-output", f"Copisteria note {inter_id} has an invalid {name}")
        _require(note.get("step") in STEPS, "copisteria-invalid-output", f"Copisteria note {inter_id} has an invalid step")
        for name in ("system", "chordId", "staffInPart"):
            if name in note and note[name] is not None:
                _require(_is_int(note[name]), "copisteria-invalid-output", f"Copisteria note {inter_id} has an invalid {name}")
        bounds = note.get("bounds")
        _require(isinstance(bounds, (list, tuple)) and len(bounds) == 4 and all(_is_number(value) for value in bounds), "geometry-mismatch", f"Copisteria note {inter_id} has invalid bounds")
        x, y, w, h = bounds
        epsilon = 1e-6
        _require(w > 0 and h > 0 and x >= -epsilon and y >= -epsilon and x + w <= width + epsilon and y + h <= height + epsilon, "geometry-mismatch", f"Copisteria note {inter_id} bounds are outside the image")
    image_path = raw / "recognition.png"
    _require(image_path.is_file(), "geometry-mismatch", "Copisteria recognition.png is missing")
    try:
        with Image.open(image_path) as image:
            size = image.size
    except OSError as error:
        raise PipelineError("geometry-mismatch", "Cannot read Copisteria recognition.png: " + str(error)) from error
    _require(size == (width, height), "geometry-mismatch", "Copisteria notes dimensions do not match recognition.png")
    preprocessing_path = raw / "preprocessing.json"
    if preprocessing_path.exists():
        metadata = json.loads(preprocessing_path.read_text(encoding="utf-8"))
        if metadata["geometryChanged"] or metadata["sourceToRecognition"] != IDENTITY or metadata["recognitionToSource"] != IDENTITY:
            raise PipelineError("geometry-mismatch", "Only identity photometric preprocessing is validated")
        if metadata["sourceSize"] != [width, height] or metadata["sourceRasterSha256"] != hashlib.sha256(image_path.read_bytes()).hexdigest():
            raise PipelineError("geometry-mismatch", "Preprocessing metadata no longer matches the original raster")
    score_path = raw / "score.mxl"
    if score_path.exists():
        note_pitches = Counter((note["step"], note["alter"], note["octave"]) for note in notes)
        xml_pitches = _musicxml_pitch_counter(score_path)
        if note_pitches != xml_pitches:
            raise PipelineError("pitch-consistency-failed", f"Copisteria note pitches disagree with score.mxl; notes={dict(note_pitches)} xml={dict(xml_pitches)}")
    return data
