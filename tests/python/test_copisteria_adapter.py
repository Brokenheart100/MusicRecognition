"""Copisteria adapter tests that do not require torch or the Copisteria package."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import cast
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))

import pipeline
from operations.common import PipelineError
from recognition import copisteria_adapter as adapter
from recognition.pitch_validation import musicxml_root


class FakeSymbol:
    def __init__(self, box):
        self.box = box
        self.staff = -1


class FakeLayout:
    def __init__(self, boxes):
        self.syms = [FakeSymbol(box) for box in boxes]
        self.sp = 0.0
        self.staves = []


class FakeReading:
    def __init__(self, boxes, tokens=None):
        self.layout = FakeLayout(boxes)
        self.tok = tokens or []


class FakeEvent:
    def __init__(self, **values):
        self.__dict__.update(values)


class ParserTests(unittest.TestCase):
    def test_engine_defaults_to_audiveris_and_accepts_copisteria(self):
        parser = pipeline.build_parser()
        default = parser.parse_args(["recognize", "--root", ".", "--job", "job", "--extension", ".png"])
        self.assertEqual(default.engine, "audiveris")
        selected = parser.parse_args(["recognize", "--root", ".", "--job", "job", "--extension", ".png", "--engine", "copisteria"])
        self.assertEqual(selected.engine, "copisteria")


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.job = Path(self.temp.name) / "job"
        self.job.mkdir()
        Image.new("RGB", (20, 20), "white").save(self.job / "source.png")

    def test_copisteria_dispatch_reports_unavailable_when_root_is_missing(self):
        missing = str(Path(self.temp.name) / "missing-copisteria")
        args = pipeline.build_parser().parse_args([
            "recognize", "--root", str(Path(self.temp.name) / "runtime"),
            "--job", str(self.job), "--extension", ".png", "--engine", "copisteria",
        ])
        with patch.dict(os.environ, {"COPISTERIA_ROOT": missing}, clear=False):
            with self.assertRaises(PipelineError) as caught:
                pipeline.dispatch(args)
        self.assertEqual(caught.exception.code, "copisteria-unavailable")
        self.assertIn("Copisteria", str(caught.exception))
        report = json.loads((self.job / "error.json").read_text(encoding="utf-8"))
        self.assertEqual(report["code"], "copisteria-unavailable")


class BuildNotesTests(unittest.TestCase):
    def test_event_si_maps_to_symbol_box_instead_of_note_order(self):
        reading = FakeReading([[10, 20, 30, 40], [100, 200, 140, 260]])
        captured = [
            {
                "pitch": ("G", 0, 4), "si": 1,
                "fields": {"measure": 2, "part": 1, "staff": 1, "voice": 2, "system": 1, "chordId": 7, "staffInPart": 0},
                "defaults": [],
            },
            {
                "pitch": ("C", 1, 4), "si": 0,
                "fields": {"measure": 1, "part": 2, "staff": 2, "voice": 1, "staffInPart": 1},
                "defaults": [],
            },
        ]
        data = adapter.build_notes(reading, captured, 200, 300)
        self.assertEqual(data["engine"], "Copisteria 1.3.4")
        self.assertEqual(data["sheet"], 1)
        self.assertEqual((data["width"], data["height"], data["interline"]), (200, 300, 20))
        self.assertEqual(data["headCount"], 2)
        self.assertEqual([note["interId"] for note in data["notes"]], [1, 2])
        self.assertEqual(data["notes"][0]["bounds"], [100.0, 200.0, 40.0, 60.0])
        self.assertEqual(data["notes"][1]["bounds"], [10.0, 20.0, 20.0, 20.0])
        self.assertEqual(data["notes"][0]["step"], "G")
        self.assertEqual(data["notes"][1]["alter"], 1)
        self.assertEqual(data["notes"][0]["chordId"], 7)
        self.assertEqual(data["notes"][1]["staffInPart"], 1)
        self.assertNotIn("clefTimeline", data)
        self.assertNotIn("clefReview", data)
        self.assertEqual(data["warnings"], [])

    def test_build_notes_carries_detection_and_staff_position_confidence(self):
        reading = FakeReading([[10, 20, 30, 40], [50, 60, 70, 80]])
        reading.layout.syms[0].p = 0.994
        reading.layout.syms[0].attr_p = {"staff_position": 0.9991, "voice_slot": 0.7}
        reading.layout.syms[0].cand = True
        reading.layout.syms[1].p = "not-a-number"
        captured = [
            {"pitch": ("G", 0, 4), "si": 0, "fields": {"measure": 2, "part": 1, "staff": 1, "voice": 1}, "defaults": []},
            {"pitch": ("C", 1, 4), "si": 1, "fields": {"measure": 2, "part": 1, "staff": 1, "voice": 1}, "defaults": []},
        ]
        data = adapter.build_notes(reading, captured, 200, 300)
        self.assertEqual(data["notes"][0]["confidence"], 0.994)
        self.assertEqual(data["notes"][0]["staffPositionConfidence"], 0.9991)
        self.assertTrue(data["notes"][0]["detectorCandidate"])
        self.assertNotIn("confidence", data["notes"][1])
        self.assertNotIn("staffPositionConfidence", data["notes"][1])
        self.assertNotIn("detectorCandidate", data["notes"][1])

    def test_unpitched_events_are_skipped_but_pitched_events_require_si(self):
        reading = FakeReading([[0, 0, 10, 10]])
        data = adapter.build_notes(reading, [{"pitch": None, "si": None, "fields": {}, "defaults": []}], 100, 100)
        self.assertEqual(data["notes"], [])
        with self.assertRaises(PipelineError) as caught:
            adapter.build_notes(reading, [{"pitch": ("C", 0, 4), "si": None, "fields": {}, "defaults": []}], 100, 100)
        self.assertEqual(caught.exception.code, "copisteria-mapping-failed")

    def test_missing_metadata_uses_defaults_and_voice_token_fallback(self):
        reading = FakeReading([[0, 0, 10, 10]], tokens=[FakeEvent(voice=FakeEvent(v=3))])
        captured = [{"pitch": ("D", 0, 4), "si": 0, "fields": {"measure": 1, "part": 1, "staff": 1, "voice": 1}, "defaults": ["voice"]}]
        data = adapter.build_notes(reading, captured, 100, 100)
        self.assertEqual(data["notes"][0]["voice"], 3)
        self.assertEqual(data["warnings"], [])
        captured[0]["defaults"] = ["measure"]
        data = adapter.build_notes(reading, captured, 100, 100)
        self.assertEqual(data["warnings"], ["copisteria-default-metadata"])


class WriterCaptureTests(unittest.TestCase):
    def test_writer_xml_pitch_wins_over_stale_event_fields(self):
        class FakeWriteModule:
            def _note(self, event, parent):
                note = ET.Element("note")
                pitch = ET.SubElement(note, "pitch")
                ET.SubElement(pitch, "step").text = "G"
                ET.SubElement(pitch, "alter").text = "0"
                ET.SubElement(pitch, "octave").text = "4"
                parent.append(note)
                return note

            def write(self, reading, texts=None, image=None):
                measure = ET.Element("measure")
                event = FakeEvent(si=1, step="C", alter=0, octave=3, measure=2, part=1, staff=1, voice=2)
                self._note(event, measure)
                return ET.tostring(measure, encoding="unicode")

        musicxml, captured = adapter.write_with_event_capture(FakeWriteModule(), object(), object())
        self.assertIn("<step>G</step>", cast(str, musicxml))
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["pitch"], ("G", 0, 4))
        self.assertEqual(captured[0]["si"], 1)
        self.assertEqual(captured[0]["fields"]["measure"], 2)
        self.assertEqual(captured[0]["fields"]["voice"], 2)

    def test_reconcile_uses_final_musicxml_pitches_and_rests(self):
        captured = [
            {"pitch": ("C", 0, 4), "si": 1, "fields": {}, "defaults": []},
            {"pitch": ("D", 0, 4), "si": 2, "fields": {}, "defaults": []},
        ]
        musicxml = (
            '<score-partwise><part><measure>'
            '<note><pitch><step>G</step><octave>4</octave></pitch></note>'
            '<note><rest/></note></measure></part></score-partwise>'
        )
        result = adapter.reconcile_pitches_from_musicxml(musicxml, captured)
        self.assertEqual(result[0]["pitch"], ("G", 0, 4))
        self.assertIsNone(result[1]["pitch"])
        self.assertEqual(result[0]["fields"], {"part": 1, "measure": 1, "staffInPart": 0})
        with self.assertRaises(PipelineError) as caught:
            adapter.reconcile_pitches_from_musicxml("<score-partwise/>", captured)
        self.assertEqual(caught.exception.code, "copisteria-mapping-failed")

    def test_reconcile_skips_hidden_padding_rests_written_directly_by_copisteria(self):
        # writer 给提前结束的声部补 print-object="no" 的隐藏休止符；它不经过 _note 钩子，不能计入音符数量。
        captured = [
            {"pitch": ("C", 0, 4), "si": 1, "fields": {"staff": 1, "voice": 1}, "defaults": ["staff", "voice"]},
            {"pitch": ("D", 0, 4), "si": 2, "fields": {"staff": 1, "voice": 1}, "defaults": ["staff", "voice"]},
        ]
        hidden = '<note print-object="no"><rest/><duration>8</duration><voice>1</voice><staff>1</staff></note>'
        musicxml = (
            '<score-partwise><part><measure number="2">'
            '<note><pitch><step>E</step><octave>4</octave></pitch><voice>1</voice><staff>1</staff></note>'
            + hidden + hidden + hidden +
            '<note><pitch><step>F</step><alter>1</alter><octave>4</octave></pitch><voice>1</voice><staff>1</staff></note>'
            '</measure></part></score-partwise>'
        )
        result = adapter.reconcile_pitches_from_musicxml(musicxml, captured)
        self.assertEqual([entry["pitch"] for entry in result], [("E", 0, 4), ("F", 1, 4)])
        self.assertEqual([entry["fields"]["measure"] for entry in result], [2, 2])
        self.assertEqual(len(result), len(captured))

    def test_reconcile_keeps_visible_rests_emitted_through_note_hook(self):
        captured = [{"pitch": None, "si": 1, "fields": {}, "defaults": []}]
        musicxml = '<score-partwise><part><measure><note><rest/><duration>4</duration><voice>1</voice></note></measure></part></score-partwise>'
        result = adapter.reconcile_pitches_from_musicxml(musicxml, captured)
        self.assertIsNone(result[0]["pitch"])
    def test_reconcile_reads_part_measure_staff_voice_and_build_uses_layout_staff_system_sp(self):
        captured = [{"pitch": None, "si": 0, "fields": {"staff": 9}, "defaults": ["staff"]}]
        musicxml = (
            '<score-partwise><part>'
            '<measure number="7"><note><pitch><step>D</step><alter>-1</alter><octave>5</octave></pitch>'
            '<voice>3</voice><staff>2</staff></note></measure>'
            '</part></score-partwise>'
        )
        captured = adapter.reconcile_pitches_from_musicxml(musicxml, captured)
        reading = FakeReading([[5, 6, 15, 16]])
        reading.layout.sp = 14.4
        reading.layout.staves = [FakeEvent(system=2)]
        reading.layout.syms[0].staff = 0
        data = adapter.build_notes(reading, captured, 100, 100)
        note = data["notes"][0]
        self.assertEqual((note["step"], note["alter"], note["octave"]), ("D", -1, 5))
        self.assertEqual((note["part"], note["measure"], note["staff"], note["voice"], note["staffInPart"]), (1, 7, 0, 3, 1))
        self.assertEqual(note["system"], 2)
        self.assertEqual(note["bounds"], [5.0, 6.0, 10.0, 10.0])
        self.assertEqual(data["interline"], 14)
        self.assertEqual(data["warnings"], [])

    def test_writer_capture_uses_named_arguments_for_si_and_fields(self):
        class FakeWriteModule:
            def _note(self, si, step, alter, octave, measure, part, staff, voice, parent):
                note = ET.Element("note")
                pitch = ET.SubElement(note, "pitch")
                ET.SubElement(pitch, "step").text = step
                ET.SubElement(pitch, "alter").text = str(alter)
                ET.SubElement(pitch, "octave").text = str(octave)
                parent.append(note)
                return note

            def write(self, reading, texts=None, image=None):
                measure = ET.Element("measure")
                self._note(1, "G", 0, 4, 2, 1, 1, 3, measure)
                return ET.tostring(measure, encoding="unicode")

        musicxml, captured = adapter.write_with_event_capture(FakeWriteModule(), object(), object())
        self.assertIn("<step>G</step>", cast(str, musicxml))
        self.assertEqual(captured[0]["si"], 1)
        self.assertEqual(captured[0]["pitch"], ("G", 0, 4))
        self.assertEqual(captured[0]["fields"]["measure"], 2)
        self.assertEqual(captured[0]["fields"]["voice"], 3)


class PackMxlTests(unittest.TestCase):
    def test_pack_mxl_writes_container_and_score(self):
        xml = (
            '<?xml version="1.0"?><score-partwise version="4.0"><part-list/>'
            '<part id="P1"><measure number="1"><note><pitch><step>C</step>'
            '<octave>4</octave></pitch></note></measure></part></score-partwise>'
        )
        with tempfile.TemporaryDirectory() as folder:
            path = adapter.pack_mxl(xml, Path(folder) / "score.mxl")
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(sorted(archive.namelist()), ["META-INF/container.xml", "score.musicxml"])
                self.assertEqual(archive.read("score.musicxml").decode("utf-8"), xml)
                container = archive.read("META-INF/container.xml").decode("utf-8")
                self.assertIn('full-path="score.musicxml"', container)
            self.assertEqual(musicxml_root(path).tag, "score-partwise")

    def test_pack_mxl_rejects_empty_musicxml(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(PipelineError) as caught:
                adapter.pack_mxl("  ", Path(folder) / "score.mxl")
        self.assertEqual(caught.exception.code, "copisteria-inference-failed")


class EnvironmentTests(unittest.TestCase):
    def test_detector_and_device_defaults_and_aliases(self):
        self.assertEqual(adapter.detector_name(""), "28m")
        self.assertEqual(adapter.detector_name("30m"), "28m")
        self.assertEqual(adapter.detector_name("2m"), "2m")
        self.assertEqual(adapter.device_name(""), "cpu")
        with self.assertRaises(PipelineError) as caught:
            adapter.detector_name("99m")
        self.assertEqual(caught.exception.code, "copisteria-unavailable")

    def test_root_prefers_environment_variable(self):
        with patch.dict(os.environ, {"COPISTERIA_ROOT": "/tmp/custom-copisteria"}, clear=False):
            self.assertEqual(adapter.resolve_root(Path("/tmp/repo")), Path("/tmp/custom-copisteria"))
        with patch.dict(os.environ, {"COPISTERIA_ROOT": ""}, clear=False):
            self.assertEqual(adapter.resolve_root(Path("/tmp/repo")), Path("/tmp/repo/.tools/copisteria"))

    def test_load_model_maps_weight_and_device_parameter_names(self):
        seen = {}
        def load_model(evidence_path, detector_path, device="cpu"):
            seen.update(evidence=evidence_path, detector=detector_path, device=device)
            return "model"
        result = adapter.load_copisteria_model(load_model, "evidence.pt", "detector.pt", "cpu")
        self.assertEqual(result, "model")
        self.assertEqual(seen, {"evidence": "evidence.pt", "detector": "detector.pt", "device": "cpu"})

    def test_load_model_accepts_upstream_single_path_signature(self):
        seen = {}
        def load_model(path, device="cpu"):
            seen.update(path=path, device=device)
            return "model"
        result = adapter.load_copisteria_model(load_model, "models/evidence-2m.pt", "models/small/det.pt", "cpu")
        self.assertEqual(result, "model")
        self.assertEqual(seen, {"path": "models/evidence-2m.pt", "device": "cpu"})

    def test_import_does_not_load_heavy_dependencies(self):
        code = (
            "import sys; sys.path.insert(0, 'scripts/runtime'); "
            "import recognition.copisteria_adapter, recognition.copisteria_validation; "
            "print('torch' in sys.modules, 'copisteria' in sys.modules)"
        )
        result = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "False False")


def write_fake_copisteria(root):
    package = Path(root) / "src" / "copisteria"
    for name in ("pipeline", "revise", "read", "write"):
        (package / name).mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "pipeline" / "__init__.py").write_text(
        "def inputs(png, model):\n    return None, None, None\n",
        encoding="utf-8",
    )
    (package / "revise" / "__init__.py").write_text(
        "class Symbol:\n"
        "    def __init__(self, box):\n        self.box = box\n"
        "class Layout:\n"
        "    def __init__(self):\n"
        "        self.syms = [Symbol([10, 10, 30, 30]), Symbol([100, 100, 140, 140])]\n"
        "class Reading:\n"
        "    def __init__(self):\n        self.layout = Layout()\n        self.tok = []\n"
        "def read_revised(dets, width, height, model, device=None, image=None, cands=None, feats=None):\n"
        "    return Reading()\n",
        encoding="utf-8",
    )
    (package / "read" / "__init__.py").write_text(
        "import os\n"
        "def load_model(evidence_path, detector_path, device=\"cpu\"):\n"
        "    assert os.path.isfile(evidence_path), evidence_path\n"
        "    assert os.path.isfile(detector_path), detector_path\n"
        "    return {\"device\": device}\n",
        encoding="utf-8",
    )
    (package / "write" / "__init__.py").write_text(
        "from types import SimpleNamespace\n"
        "import xml.etree.ElementTree as ET\n"
        "def _note(event, parent):\n"
        "    note = ET.SubElement(parent, \"note\")\n"
        "    pitch = ET.SubElement(note, \"pitch\")\n"
        "    ET.SubElement(pitch, \"step\").text = event.step\n"
        "    ET.SubElement(pitch, \"alter\").text = str(event.alter)\n"
        "    ET.SubElement(pitch, \"octave\").text = str(event.octave)\n"
        "    return note\n"
        "def write(reading, texts=None, image=None):\n"
        "    root = ET.Element(\"score-partwise\", version=\"4.0\")\n"
        "    ET.SubElement(root, \"part-list\")\n"
        "    part = ET.SubElement(root, \"part\", id=\"P1\")\n"
        "    measure = ET.SubElement(part, \"measure\", number=\"1\")\n"
        "    _note(SimpleNamespace(si=1, step=\"G\", alter=0, octave=4, measure=1, part=1, staff=1, voice=1), measure)\n"
        "    _note(SimpleNamespace(si=0, step=\"C\", alter=1, octave=4, measure=1, part=1, staff=1, voice=1), measure)\n"
        "    return ET.tostring(root, encoding=\"unicode\")\n",
        encoding="utf-8",
    )


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "copisteria"
        self.job = Path(self.temp.name) / "job"
        self.job.mkdir()
        Image.new("RGB", (200, 300), "white").save(self.job / "source.png")
        write_fake_copisteria(self.root)
        (self.root / "models" / "small").mkdir(parents=True)
        (self.root / "models" / "yolo_v7_taxonomy.json").write_text("{}", encoding="utf-8")
        (self.root / "models" / "evidence-2m.pt").write_bytes(b"evidence")
        (self.root / "models" / "small" / "v7_obj-recall-30m_best.pt").write_bytes(b"detector")
        self.env = {"COPISTERIA_ROOT": str(self.root), "COPISTERIA_DETECTOR": "28m", "COPISTERIA_DEVICE": "cpu"}
        self.addCleanup(self.cleanup_modules)

    def cleanup_modules(self):
        source = str(self.root / "src")
        while source in sys.path:
            sys.path.remove(source)
        for name in list(sys.modules):
            if name == "copisteria" or name.startswith("copisteria."):
                del sys.modules[name]

    def parse(self, engine):
        return pipeline.build_parser().parse_args([
            "recognize", "--root", str(ROOT), "--job", str(self.job),
            "--extension", ".png", "--engine", engine,
        ])

    def test_copisteria_recognition_pipeline_produces_valid_raw_and_reuses_it(self):
        args = self.parse("copisteria")
        with patch.dict(os.environ, self.env, clear=False):
            pipeline.dispatch(args)
        raw = self.job / "raw"
        self.assertTrue((raw / "notes-1.json").is_file())
        self.assertTrue((raw / "score.mxl").is_file())
        self.assertTrue((raw / "manifest.json").is_file())
        self.assertTrue((raw / "binary.png").is_file())
        self.assertFalse((self.job / "error.json").exists())
        data = json.loads((raw / "notes-1.json").read_text(encoding="utf-8"))
        self.assertEqual(data["engine"], "Copisteria 1.3.4")
        self.assertEqual(data["headCount"], 2)
        self.assertEqual([note["bounds"] for note in data["notes"]], [[100.0, 100.0, 40.0, 40.0], [10.0, 10.0, 20.0, 20.0]])
        self.assertEqual([(note["step"], note["alter"], note["octave"]) for note in data["notes"]], [("G", 0, 4), ("C", 1, 4)])
        manifest = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["engineKind"], "copisteria")
        self.assertEqual(manifest["engine"], "Copisteria 1.3.4")
        self.assertEqual(manifest["preprocessing"], "none")
        self.assertEqual(manifest["copisteriaDetector"], "28m")
        self.assertEqual(manifest["sourceSha256"], hashlib.sha256((self.job / "source.png").read_bytes()).hexdigest())
        self.assertEqual(musicxml_root(raw / "score.mxl").tag, "score-partwise")
        from recognition.pitch_validation import validate_pitches
        self.assertEqual(validate_pitches(data, raw / "score.mxl")["matchedMusicXmlNotes"], 2)
        with patch.dict(os.environ, self.env, clear=False):
            pipeline.dispatch(args)
        self.assertEqual(json.loads((raw / "notes-1.json").read_text(encoding="utf-8")), data)

    def test_copisteria_does_not_reuse_audiveris_raw(self):
        raw = self.job / "raw"
        raw.mkdir()
        (raw / "manifest.json").write_text(json.dumps({"engineKind": "audiveris"}), encoding="utf-8")
        with patch.dict(os.environ, self.env, clear=False):
            with self.assertRaises(PipelineError) as caught:
                pipeline.dispatch(self.parse("copisteria"))
        self.assertEqual(caught.exception.code, "recognition-settings-mismatch")
        self.assertEqual(json.loads((self.job / "error.json").read_text(encoding="utf-8"))["code"], "recognition-settings-mismatch")

    def test_audiveris_does_not_reuse_copisteria_raw(self):
        raw = self.job / "raw"
        raw.mkdir()
        (raw / "manifest.json").write_text(json.dumps({"engineKind": "copisteria"}), encoding="utf-8")
        with self.assertRaises(PipelineError) as caught:
            pipeline.dispatch(self.parse("audiveris"))
        self.assertEqual(caught.exception.code, "recognition-settings-mismatch")


if __name__ == "__main__":
    unittest.main()
