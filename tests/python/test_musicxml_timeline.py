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


def write_artifact_score(path):
    xml = (
        '<score-partwise><part id="P1"><measure number="1">'
        '<note default-x="100"><pitch><step>C</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>5</voice><type>half</type>'
        '<stem default-y="-48">down</stem><staff>1</staff></note>'
        '<note default-x="108"><chord /><pitch><step>E</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>5</voice><type>half</type>'
        '<stem default-y="-48">down</stem><staff>1</staff></note>'
        '<note default-x="107"><chord /><pitch><step>G</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>5</voice><type>half</type>'
        '<stem default-y="-48">down</stem><staff>1</staff></note>'
        '<backup><duration>48</duration></backup>'
        '<note default-x="130"><pitch><step>A</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>1</voice><type>half</type><staff>1</staff></note>'
        '</measure></part></score-partwise>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", "<container><rootfile full-path=\"score.xml\"/></container>")
        archive.writestr("score.xml", xml)


def artifact_glyph_notes():
    def head(inter_id, xml_x, step, octave, grade):
        return {
            "interId": inter_id, "chordId": 99, "part": 1, "xmlMeasure": "1",
            "staff": 1, "staffInPart": 0, "voice": 5, "xmlX": xml_x,
            "xmlExportOccurrences": 1, "chordX": 100.0, "step": step,
            "alter": 0, "writtenOctave": octave, "octave": octave,
            "octaveShift": 0, "nativeOctaveShift": 0, "engineAlter": 0,
            "grade": grade, "bounds": [90 + xml_x - 100, 110, 18, 18],
        }
    return [head(31, 100, "C", 4, 0.322), head(32, 108, "E", 4, 0.18),
            head(33, 107, "G", 4, 0.174)]


def artifact_data(with_clef=False):
    real = {
        "interId": 1, "part": 1, "measure": 1, "xmlMeasure": "1",
        "staff": 1, "staffInPart": 0, "xmlX": 130, "chordX": 130.0,
        "voice": 1, "step": "C" if with_clef else "A",
        "alter": 1 if with_clef else 0,
        "writtenOctave": 5 if with_clef else 4,
        "octave": 5 if with_clef else 4,
        "octaveShift": 0, "nativeOctaveShift": 0,
        "sourceStep": "A", "sourceOctave": 4, "engineAlter": 0,
        "clefOverride": 1 if with_clef else 0, "bounds": [120, 110, 20, 20],
    }
    return {
        "headCount": 1, "unsupported": [], "interline": 18, "notes": [real],
        "glyphArtifacts": [{
            "reason": "clef-glyph-misread", "staff": 1, "staffInPart": 0,
            "kind": "treble", "candidateX": 110.0, "candidateScore": 0.77,
            "chordId": 99, "interIds": [31, 32, 33],
            "headGrades": [0.322, 0.18, 0.174], "coverage": [1.0, 0.952, 1.0],
            "notes": artifact_glyph_notes(),
        }],
    }


def artifact_timeline():
    return {
        "schemaVersion": 1, "ruleVersion": 1, "interline": 18,
        "staves": [{"system": 1, "staff": 1, "staffInPart": 0, "events": [{
            "x": 120.0, "kind": "treble", "size": "small", "courtesy": False,
            "active": True, "source": "visual", "confidence": 0.77,
            "bbox": [102, 90, 36, 94],
        }]}],
    }


class MusicXmlGlyphArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "score.mxl"

    def test_artifact_chord_becomes_same_duration_rest_and_real_pitch_stays(self):
        write_artifact_score(self.path)
        data = artifact_data(with_clef=False)
        result = apply_timeline_to_musicxml(self.path, data, {"staves": []})
        self.assertTrue(result["changed"])
        self.assertEqual((result["removedArtifactPitches"], result["insertedArtifactRests"],
                          result["changedPitches"], result["insertedClefs"]), (3, 1, 0, 0))
        root = musicxml_root(self.path)
        measure = root.find("./part/measure")
        assert measure is not None
        children = list(measure)
        self.assertEqual([child.tag for child in children], ["note", "backup", "note"])
        rest = children[0]
        self.assertIsNotNone(rest.find("rest"))
        self.assertIsNone(rest.find("pitch"))
        self.assertIsNone(rest.find("stem"))
        self.assertEqual((rest.findtext("duration"), rest.findtext("voice"),
                          rest.findtext("type"), rest.findtext("staff")), ("24", "5", "half", "1"))
        self.assertEqual(rest.attrib.get("default-x"), "100")
        self.assertEqual([(pitch.findtext("step"), pitch.findtext("octave"))
                          for pitch in root.findall(".//pitch")], [("A", "4")])
        self.assertEqual(data["musicxmlTimelineVersion"], MUSICXML_TIMELINE_VERSION)
        report = validate_pitches(data, self.path)
        self.assertEqual(report["matchedMusicXmlNotes"], 1)

    def test_clef_and_pitch_patch_target_real_note_after_artifact_cleanup(self):
        write_artifact_score(self.path)
        data = artifact_data(with_clef=True)
        result = apply_timeline_to_musicxml(self.path, data, artifact_timeline())
        self.assertTrue(result["changed"])
        self.assertEqual((result["removedArtifactPitches"], result["insertedArtifactRests"],
                          result["changedPitches"], result["insertedClefs"]), (3, 1, 1, 1))
        root = musicxml_root(self.path)
        measure = root.find("./part/measure")
        assert measure is not None
        children = list(measure)
        self.assertEqual([child.tag for child in children],
                         ["note", "backup", "attributes", "note"])
        self.assertIsNotNone(children[0].find("rest"))
        clef = children[2].find("clef")
        assert clef is not None
        self.assertEqual((clef.findtext("sign"), clef.findtext("line"), clef.get("number")),
                         ("G", "2", "1"))
        pitches = root.findall(".//pitch")
        self.assertEqual(len(pitches), 1)
        self.assertEqual((pitches[0].findtext("step"), pitches[0].findtext("alter"),
                          pitches[0].findtext("octave")), ("C", "1", "5"))
        report = validate_pitches(data, self.path)
        self.assertEqual(report["matchedMusicXmlNotes"], 1)

    def test_missing_artifact_note_in_musicxml_fails_loudly(self):
        write_score(self.path)
        data = artifact_data(with_clef=False)
        with self.assertRaisesRegex(ValueError, "Clef glyph artifact"):
            apply_timeline_to_musicxml(self.path, data, {"staves": []})


if __name__ == "__main__":
    unittest.main()
