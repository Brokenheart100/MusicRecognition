"""Copisteria-specific validation tests without torch/Copisteria imports."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))

from operations.common import PipelineError, validate
from recognition import copisteria_adapter as adapter
from recognition.copisteria_validation import validate_copisteria
from recognition.preprocess import IDENTITY


def make_note(inter_id=1, **overrides):
    note = {
        "interId": inter_id, "measure": 1, "part": 1, "staff": 1, "voice": 1,
        "step": "C", "alter": 0, "octave": 4, "bounds": [10, 10, 20, 20], "staffInPart": 0,
    }
    note.update(overrides)
    return note


def make_raw(folder, *, notes=None, width=200, height=300, engine="Copisteria 1.3.4",
             head_count=None, warnings=None, score=True, xml_pitches=None, data_extra=None):
    raw = Path(folder) / "raw"
    raw.mkdir(parents=True)
    Image.new("RGB", (width, height), "white").save(raw / "recognition.png")
    notes = [make_note()] if notes is None else notes
    data = {
        "sheet": 1, "width": width, "height": height, "interline": 20,
        "engine": engine, "headCount": len(notes) if head_count is None else head_count,
        "notes": notes, "warnings": [] if warnings is None else warnings,
    }
    if data_extra:
        data.update(data_extra)
    (raw / "notes-1.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if score:
        pitches = [(note["step"], note["alter"], note["octave"]) for note in notes] if xml_pitches is None else xml_pitches
        note_xml = "".join(
            f"<note><pitch><step>{step}</step><alter>{alter}</alter><octave>{octave}</octave></pitch></note>"
            for step, alter, octave in pitches
        )
        musicxml = (
            '<?xml version="1.0"?><score-partwise version="4.0"><part-list/>'
            f'<part id="P1"><measure number="1">{note_xml}</measure></part></score-partwise>'
        )
        adapter.pack_mxl(musicxml, raw / "score.mxl")
    return raw, data


class CopisteriaValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def assertCode(self, code, raw):
        with self.assertRaises(PipelineError) as caught:
            validate_copisteria(raw)
        self.assertEqual(caught.exception.code, code)

    def test_valid_raw_passes_and_common_validate_dispatches_by_manifest(self):
        raw, data = make_raw(self.temp.name)
        self.assertEqual(validate_copisteria(raw), data)
        (raw / "manifest.json").write_text(json.dumps({"engineKind": "copisteria"}), encoding="utf-8")
        self.assertEqual(validate(raw), data)

    def test_valid_preprocessing_identity_metadata_passes(self):
        raw, _ = make_raw(self.temp.name)
        metadata = {
            "geometryChanged": False, "sourceToRecognition": IDENTITY, "recognitionToSource": IDENTITY,
            "sourceSize": [200, 300], "sourceRasterSha256": hashlib.sha256((raw / "recognition.png").read_bytes()).hexdigest(),
        }
        (raw / "preprocessing.json").write_text(json.dumps(metadata), encoding="utf-8")
        validate_copisteria(raw)

    def test_sheet_count_and_duplicate_ids_are_rejected(self):
        raw, _ = make_raw(self.temp.name, data_extra={"sheet": 2})
        self.assertCode("invalid-note-count", raw)
        raw, _ = make_raw(self.temp.name + "/empty", notes=[])
        self.assertCode("invalid-note-count", raw)
        raw, _ = make_raw(self.temp.name + "/over", notes=[make_note(1), make_note(2)], head_count=1)
        self.assertCode("invalid-note-count", raw)
        raw, _ = make_raw(self.temp.name + "/dup", notes=[make_note(1), make_note(1)])
        self.assertCode("invalid-note-count", raw)
        raw, _ = make_raw(self.temp.name + "/zero", notes=[make_note(0)])
        self.assertCode("invalid-note-count", raw)

    def test_bounds_must_be_finite_and_inside_the_image(self):
        raw, _ = make_raw(self.temp.name + "/nan", notes=[make_note(bounds=[float("nan"), 10, 20, 20])])
        self.assertCode("geometry-mismatch", raw)
        raw, _ = make_raw(self.temp.name + "/outside", notes=[make_note(bounds=[190, 10, 20, 20])])
        self.assertCode("geometry-mismatch", raw)
        raw, _ = make_raw(self.temp.name + "/zero-size", notes=[make_note(bounds=[10, 10, 0, 20])])
        self.assertCode("geometry-mismatch", raw)

    def test_dimensions_must_match_recognition_png(self):
        raw, _ = make_raw(self.temp.name)
        Image.new("RGB", (201, 300), "white").save(raw / "recognition.png")
        self.assertCode("geometry-mismatch", raw)

    def test_preprocessing_geometry_and_hash_are_checked_like_existing_validate(self):
        raw, _ = make_raw(self.temp.name + "/geometry")
        (raw / "preprocessing.json").write_text(json.dumps({"geometryChanged": True}), encoding="utf-8")
        self.assertCode("geometry-mismatch", raw)
        raw, _ = make_raw(self.temp.name + "/hash")
        metadata = {
            "geometryChanged": False, "sourceToRecognition": IDENTITY, "recognitionToSource": IDENTITY,
            "sourceSize": [200, 300], "sourceRasterSha256": "0" * 64,
        }
        (raw / "preprocessing.json").write_text(json.dumps(metadata), encoding="utf-8")
        self.assertCode("geometry-mismatch", raw)

    def test_musicxml_pitch_multiset_must_match_notes(self):
        raw, _ = make_raw(self.temp.name + "/mismatch", xml_pitches=[("D", 0, 4)])
        self.assertCode("pitch-consistency-failed", raw)
        raw, _ = make_raw(self.temp.name + "/same", notes=[make_note(1), make_note(2, octave=5)])
        validate_copisteria(raw)
        raw, _ = make_raw(self.temp.name + "/missing-score", score=False)
        validate_copisteria(raw)

    def test_required_metadata_and_note_fields_are_validated(self):
        raw, data = make_raw(self.temp.name + "/warnings")
        del data["warnings"]
        (raw / "notes-1.json").write_text(json.dumps(data), encoding="utf-8")
        self.assertCode("copisteria-invalid-output", raw)
        raw, _ = make_raw(self.temp.name + "/engine", engine="Audiveris 5.11.0")
        self.assertCode("copisteria-invalid-output", raw)
        raw, _ = make_raw(self.temp.name + "/step", notes=[make_note(step="H")])
        self.assertCode("copisteria-invalid-output", raw)
        raw, _ = make_raw(self.temp.name + "/interline", data_extra={"interline": 20.5})
        self.assertCode("copisteria-invalid-output", raw)
        raw, _ = make_raw(self.temp.name + "/optional", notes=[make_note(system="1")])
        self.assertCode("copisteria-invalid-output", raw)
        raw, data = make_raw(self.temp.name + "/headcount")
        del data["headCount"]
        (raw / "notes-1.json").write_text(json.dumps(data), encoding="utf-8")
        self.assertCode("invalid-note-count", raw)


if __name__ == "__main__":
    unittest.main()
