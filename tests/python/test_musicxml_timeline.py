"""MusicXML 预览与 ClefTimeline 同步测试。"""
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from render.musicxml_timeline import MUSICXML_TIMELINE_VERSION, apply_timeline_to_musicxml
from recognition.pitch_validation import musicxml_root, validate_pitches


def write_score(path, step="A", octave=4, accidental=False):
    accidental_xml = "<accidental>natural</accidental>" if accidental else ""
    xml = "<score-partwise><part id=\"P1\"><measure number=\"1\">"
    xml += "<note default-x=\"100\"><pitch><step>" + step + "</step><octave>" + str(octave) + "</octave></pitch>"
    xml += accidental_xml + "<voice>1</voice><staff>1</staff></note></measure></part></score-partwise>"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", "<container><rootfile full-path=\"score.xml\"/></container>")
        archive.writestr("score.xml", xml)


def score_data(clef_override=1):
    return {
        "headCount": 1,
        "unsupported": [],
        "notes": [{
            "interId": 1, "part": 1, "measure": 1, "xmlMeasure": "1", "staffInPart": 0,
            "xmlX": 100, "voice": 1, "step": "C", "alter": 1, "writtenOctave": 5,
            "octave": 5, "octaveShift": 0, "nativeOctaveShift": 0,
            "sourceStep": "A", "sourceOctave": 4, "engineAlter": 0,
            "clefOverride": clef_override, "staff": 1, "chordX": 200,
        }],
    }


def timeline():
    return {
        "schemaVersion": 1, "ruleVersion": 1, "interline": 18,
        "staves": [{"system": 1, "staff": 1, "staffInPart": 0, "events": [{
            "x": 150.0, "kind": "treble", "size": "small", "courtesy": False,
            "active": True, "source": "visual", "confidence": 0.8, "bbox": [132, 100, 36, 94],
        }]}],
    }


class MusicXmlTimelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "score.mxl"

    def test_rewrites_pitch_and_inserts_midline_clef(self):
        write_score(self.path, accidental=True)
        data = score_data()
        result = apply_timeline_to_musicxml(self.path, data, timeline())
        self.assertTrue(result["changed"])
        self.assertEqual(result["changedPitches"], 1)
        self.assertEqual(result["insertedClefs"], 1)
        self.assertEqual(data["musicxmlTimelineVersion"], MUSICXML_TIMELINE_VERSION)
        root = musicxml_root(self.path)
        measure = root.find("./part/measure")
        assert measure is not None
        self.assertEqual([child.tag for child in list(measure)[:2]], ["attributes", "note"])
        clef = root.find(".//clef")
        assert clef is not None
        self.assertEqual(clef.findtext("sign"), "G")
        self.assertEqual(clef.findtext("line"), "2")
        self.assertEqual(clef.get("number"), "1")
        pitch = root.find(".//pitch")
        assert pitch is not None
        self.assertEqual(pitch.findtext("step"), "C")
        self.assertEqual(pitch.findtext("alter"), "1")
        self.assertEqual(pitch.findtext("octave"), "5")
        accidental = root.find(".//accidental")
        assert accidental is not None
        self.assertEqual(accidental.text, "sharp")
        report = validate_pitches(data, self.path)
        self.assertEqual(report["matchedMusicXmlNotes"], 1)

    def test_clef_number_uses_staff_entry_part(self):
        write_score(self.path)
        data = score_data()
        timeline_data = timeline()
        timeline_data["staves"][0]["staffInPart"] = 1
        result = apply_timeline_to_musicxml(self.path, data, timeline_data)
        self.assertEqual(result["insertedClefs"], 1)
        clef = musicxml_root(self.path).find(".//clef")
        assert clef is not None
        self.assertEqual(clef.get("number"), "2")

    def test_no_changes_does_not_rewrite_file(self):
        write_score(self.path)
        original = self.path.read_bytes()
        data = score_data(clef_override=0)
        result = apply_timeline_to_musicxml(self.path, data, {"staves": []})
        self.assertFalse(result["changed"])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertNotIn("musicxmlTimelineVersion", data)

    def test_second_call_is_idempotent(self):
        write_score(self.path)
        data = score_data()
        first = apply_timeline_to_musicxml(self.path, data, timeline())
        second = apply_timeline_to_musicxml(self.path, data, timeline())
        self.assertTrue(first["changed"])
        self.assertFalse(second["changed"])
        self.assertTrue(second["alreadyPatched"])

    def test_final_pitch_must_match_patched_musicxml(self):
        write_score(self.path)
        data = score_data()
        apply_timeline_to_musicxml(self.path, data, timeline())
        data["notes"][0]["step"] = "D"
        with self.assertRaises(ValueError):
            validate_pitches(data, self.path)

    def test_threshold_keeps_legacy_unpatched_behavior(self):
        write_score(self.path)
        data = score_data()
        report = validate_pitches(data, self.path)
        self.assertEqual(report["matchedMusicXmlNotes"], 1)
        self.assertNotIn("musicxmlTimelineVersion", data)


if __name__ == "__main__":
    unittest.main()
