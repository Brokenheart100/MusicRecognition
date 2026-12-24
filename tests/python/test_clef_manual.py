"""人工谱号时间轴重算（clef_manual）与 recompute 流水线入口测试。"""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))
from clef.manual import apply_manual_timeline
from recognition.pitch_validation import musicxml_root, validate_pitches
from render.musicxml_timeline import MUSICXML_TIMELINE_VERSION


def note(inter_id=1, chord_x=500.0, **overrides):
    value = {
        "interId": inter_id, "part": 1, "measure": 1, "xmlMeasure": "1",
        "staff": 1, "staffInPart": 0, "voice": 1, "xmlX": int(chord_x),
        "chordX": chord_x, "step": "B", "alter": 1,
        "writtenOctave": 3, "octave": 3, "octaveShift": 0, "nativeOctaveShift": 0,
        "sourceStep": "B", "sourceOctave": 3, "engineAlter": 1, "fifths": 0,
        "clefOverride": 0, "bounds": [chord_x - 10, 120, 20, 20],
    }
    value.update(overrides)
    return value


def base_data(notes=None, clefs=None):
    chosen_notes = [note()] if notes is None else notes
    return {
        "sheet": 1,
        "headCount": len(chosen_notes),
        "engine": "Audiveris 5.11.0",
        "width": 1200, "height": 800, "interline": 18,
        "unsupported": [],
        "staves": [
            {"id": 1, "system": 1, "left": 100, "right": 1100,
             "top": [100, 100], "bottom": [171, 171]},
        ],
        "clefs": clefs if clefs is not None else [
            {"measure": 1, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
             "grade": 0.8, "x": 110.0, "y": 135.5, "w": 50, "h": 65},
        ],
        "notes": chosen_notes,
        "warnings": [],
    }


def event(x, kind, **overrides):
    value = {"x": x, "kind": kind, "size": "normal", "courtesy": False,
             "active": True, "source": "manual", "confidence": 1.0,
             "bbox": [x - 18, 88, 36, 94]}
    value.update(overrides)
    return value


def timeline(events=None):
    return {
        "schemaVersion": 1, "ruleVersion": 1, "interline": 18,
        "staves": [{
            "system": 1, "staff": 1, "staffInPart": 0,
            "events": events if events is not None else [
                event(110.0, "bass", source="engine", confidence=0.8),
            ],
        }],
    }


def pending_candidate(x=400.0, score=0.65, kind="treble"):
    return {"measure": 1, "staff": 1, "staffInPart": 0, "kind": kind, "score": score,
            "x": x, "y": 135.5, "w": 36.0, "h": 94.0, "confirmed": False,
            "confidence": 0.0, "skipped": 0}


def data_with_pending(x=400.0):
    data = base_data(
        notes=[note(i, value) for i, value in enumerate([300.0, 500.0, 700.0, 1000.0], start=1)],
        clefs=[
            {"measure": 1, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
             "grade": 0.8, "x": 110.0, "y": 135.5, "w": 50, "h": 65},
            {"measure": 2, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
             "grade": 0.8, "x": 900.0, "y": 135.5, "w": 50, "h": 65},
        ],
    )
    data["clefReview"] = {
        "schemaVersion": 1, "status": "needs_review",
        "reasons": [{"code": "uncertain_clef_candidate", "staff": 1, "staffInPart": 0,
                     "measure": 1, "x": x, "kind": "treble", "source": "visual", "skipped": 0}],
        "pendingCandidates": [pending_candidate(x)],
        "resolution": {"resolved": 4, "changed": 0, "unresolved": 0},
        "diagnosticCount": 0,
    }
    return data


class ManualTimelineTests(unittest.TestCase):
    def test_restores_stale_skipped_notes_and_recomputes_pitch(self):
        data = base_data(notes=[note(1, 500.0, step="C", alter=0, writtenOctave=4, octave=4,
                                  clefOverride=1, skipLabel=True)])
        data_before = copy.deepcopy(data)
        submitted = timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            event(400.0, "treble", source="manual", size="small"),
        ])
        updated = apply_manual_timeline(data, submitted)
        updated_note = updated["notes"][0]
        self.assertNotIn("skipLabel", updated_note)
        self.assertEqual((updated_note["step"], updated_note["alter"],
                          updated_note["writtenOctave"], updated_note["octave"]), ("G", 1, 5, 5))
        self.assertEqual(updated_note["clefOverride"], 1)
        self.assertEqual(updated["clefReview"]["status"], "pass")
        self.assertEqual(updated["clefReview"]["pendingCandidates"], [])
        self.assertEqual(updated["clefReview"]["resolution"]["changed"], 1)
        self.assertEqual(data, data_before)
        self.assertIsNot(updated, data)
        self.assertIsNot(updated["notes"], data["notes"])
        self.assertIsNot(updated_note, data["notes"][0])

    def test_changed_pitches_apply_only_after_the_event(self):
        data = base_data(notes=[note(1, 300.0), note(2, 600.0)])
        updated = apply_manual_timeline(data, timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            event(400.0, "treble", source="manual", size="small"),
        ]))
        before, after = updated["notes"]
        self.assertEqual((before["step"], before["alter"], before["writtenOctave"]), ("B", 1, 3))
        self.assertEqual(before["clefOverride"], 0)
        self.assertEqual((after["step"], after["alter"], after["writtenOctave"]), ("G", 1, 5))
        self.assertEqual(after["clefOverride"], 1)

    def test_removed_event_recomputes_previous_clef_from_source_fields(self):
        data = base_data(notes=[note(1, 600.0, step="G", alter=1, writtenOctave=5, octave=5,
                                  clefOverride=1)])
        updated = apply_manual_timeline(data, timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
        ]))
        updated_note = updated["notes"][0]
        self.assertEqual((updated_note["step"], updated_note["alter"],
                          updated_note["writtenOctave"], updated_note["octave"]), ("B", 1, 3, 3))
        self.assertEqual(updated_note["clefOverride"], 0)

    def test_courtesy_event_stays_inactive_and_does_not_change_pitch(self):
        data = base_data(notes=[note(1, 600.0)])
        updated = apply_manual_timeline(data, timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            {"x": 400.0, "kind": "treble", "size": "small", "courtesy": True,
             "active": True, "source": "manual", "confidence": 1.0},
        ]))
        courtesy_event = updated["clefTimeline"]["staves"][0]["events"][-1]
        self.assertFalse(courtesy_event["active"])
        self.assertTrue(courtesy_event["courtesy"])
        updated_note = updated["notes"][0]
        self.assertEqual((updated_note["step"], updated_note["writtenOctave"]), ("B", 3))
        self.assertEqual(updated_note["clefOverride"], 0)
        self.assertEqual(updated["clefReview"]["status"], "pass")

    def test_manual_event_within_tolerance_resolves_pending_candidate(self):
        data = data_with_pending(400.0)
        updated = apply_manual_timeline(data, timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            event(405.0, "treble", source="manual", size="small"),
            event(900.0, "bass", source="engine", confidence=0.8),
        ]))
        self.assertEqual(updated["clefReview"]["status"], "pass")
        self.assertEqual(updated["clefReview"]["pendingCandidates"], [])
        self.assertEqual(updated["clefReview"]["reasons"], [])
        self.assertFalse(any(warning.startswith("clef-") for warning in updated["warnings"]))
        flags = [bool(item.get("skipLabel")) for item in updated["notes"]]
        self.assertEqual(flags, [False, False, False, False])
        for item in updated["notes"][1:3]:
            self.assertEqual((item["step"], item["alter"], item["writtenOctave"]), ("G", 1, 5))
        self.assertEqual(updated["notes"][0]["clefOverride"], 0)
        self.assertEqual(updated["notes"][3]["clefOverride"], 0)

    def test_unresolved_pending_candidate_suppresses_notes_and_blocks_pass(self):
        data = data_with_pending(400.0)
        updated = apply_manual_timeline(data, timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            event(900.0, "bass", source="engine", confidence=0.8),
        ]))
        review = updated["clefReview"]
        self.assertEqual(review["status"], "needs_review")
        self.assertEqual(len(review["pendingCandidates"]), 1)
        self.assertEqual(review["pendingCandidates"][0]["score"], 0.65)
        self.assertEqual(review["pendingCandidates"][0]["skipped"], 2)
        self.assertIn("uncertain_clef_candidate", [reason["code"] for reason in review["reasons"]])
        flags = [bool(item.get("skipLabel")) for item in updated["notes"]]
        self.assertEqual(flags, [False, True, True, False])
        expected = "clef-missing:measure=1;staff=0;kind=treble;score=0.650;confirmed=0;skipped=2"
        self.assertIn(expected, updated["warnings"])

    def test_unsupported_manual_clef_enters_review_and_skips_pitch(self):
        data = base_data(notes=[note(1, 300.0), note(2, 500.0)])
        updated = apply_manual_timeline(data, timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            event(400.0, "baritone", source="manual"),
        ]))
        review = updated["clefReview"]
        self.assertEqual(review["status"], "needs_review")
        codes = [reason["code"] for reason in review["reasons"]]
        self.assertIn("unsupported_clef", codes)
        self.assertIn("clef_resolution_failed", codes)
        self.assertFalse(updated["notes"][0].get("skipLabel"))
        self.assertTrue(updated["notes"][1].get("skipLabel"))
        self.assertTrue(any(warning.startswith("clef-missing:") for warning in updated["warnings"]))

    def test_warnings_keep_non_clef_and_regenerate_clef_entries(self):
        data = data_with_pending(400.0)
        data["warnings"] = [
            "unrecognized-head:1",
            "clef-corrected:measure=1;staff=0;kind=treble;score=0.800;confirmed=0",
            "clef-missing:old",
            "clef-review:measure=1;staff=0;engine=bass;verdict=missing;grade=0.500;confidence=0.910",
            "octave-candidate-without-line:7",
        ]
        updated = apply_manual_timeline(data, timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            event(900.0, "bass", source="engine", confidence=0.8),
        ]))
        warnings = updated["warnings"]
        self.assertEqual(warnings[:2], ["unrecognized-head:1", "octave-candidate-without-line:7"])
        self.assertNotIn("clef-missing:old", warnings)
        self.assertFalse(any(item.startswith("clef-corrected:") for item in warnings))
        self.assertFalse(any(item.startswith("clef-review:") for item in warnings))
        self.assertIn(
            "clef-missing:measure=1;staff=0;kind=treble;score=0.650;confirmed=0;skipped=2", warnings)

    def test_inputs_are_not_mutated(self):
        data = data_with_pending(400.0)
        data["warnings"] = ["unrecognized-head:1", "clef-missing:old"]
        data["notes"][1]["skipLabel"] = True
        submitted = timeline(events=[
            event(110.0, "bass", source="engine", confidence=0.8),
            event(900.0, "bass", source="engine", confidence=0.8),
        ])
        data_before = copy.deepcopy(data)
        timeline_before = copy.deepcopy(submitted)
        updated = apply_manual_timeline(data, submitted)
        self.assertEqual(data, data_before)
        self.assertEqual(submitted, timeline_before)
        self.assertIsNot(updated["clefTimeline"], submitted)


def write_engine_score(path, step="A", octave=4, with_clef=False):
    clef = ('<attributes><clef><sign>G</sign><line>2</line></clef></attributes>'
            if with_clef else "")
    xml = (
        '<score-partwise><part id="P1"><measure number="1">' + clef
        + '<note default-x="100"><pitch><step>' + step + '</step><octave>' + str(octave) + '</octave></pitch>'
        + '<voice>1</voice><staff>1</staff></note></measure></part></score-partwise>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", '<container><rootfile full-path="score.xml"/></container>')
        archive.writestr("score.xml", xml)


def write_artifact_baseline(path):
    """未套用时间轴的引擎基线：一枚伪和弦 + 一枚真实 A4，用于验证重算时重放清理。"""
    xml = (
        '<score-partwise><part id="P1"><measure number="1">'
        '<note default-x="90"><pitch><step>C</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>5</voice><type>half</type><staff>1</staff></note>'
        '<note default-x="98"><chord /><pitch><step>E</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>5</voice><type>half</type><staff>1</staff></note>'
        '<note default-x="97"><chord /><pitch><step>G</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>5</voice><type>half</type><staff>1</staff></note>'
        '<note default-x="100"><pitch><step>A</step><octave>4</octave></pitch>'
        '<duration>24</duration><voice>1</voice><type>half</type><staff>1</staff></note>'
        '</measure></part></score-partwise>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", "<container><rootfile full-path=\"score.xml\"/></container>")
        archive.writestr("score.xml", xml)


def artifact_record():
    notes = []
    for inter_id, xml_x, step in ((31, 90, "C"), (32, 98, "E"), (33, 97, "G")):
        notes.append({
            "interId": inter_id, "chordId": 99, "part": 1, "xmlMeasure": "1",
            "staff": 1, "staffInPart": 0, "voice": 5, "xmlX": xml_x,
            "xmlExportOccurrences": 1, "chordX": 100.0, "step": step,
            "alter": 0, "writtenOctave": 4, "octave": 4, "octaveShift": 0,
            "nativeOctaveShift": 0, "engineAlter": 0, "grade": 0.2,
        })
    return {
        "reason": "clef-glyph-misread", "staff": 1, "staffInPart": 0,
        "kind": "treble", "candidateX": 92.0, "candidateScore": 0.78,
        "chordId": 99, "interIds": [31, 32, 33],
        "headGrades": [0.2, 0.2, 0.2], "coverage": [1.0, 1.0, 1.0],
        "notes": notes,
    }


def create_recompute_job(base):
    job = base / "job"
    raw = job / "raw"
    raw.mkdir(parents=True)
    notes_data = {
        "sheet": 1, "headCount": 1, "engine": "Audiveris 5.11.0",
        "width": 400, "height": 300, "interline": 18, "unsupported": [],
        "staves": [{"id": 1, "system": 1, "left": 20, "right": 380,
                    "top": [100, 100], "bottom": [171, 171]}],
        "clefs": [{"measure": 1, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
                   "grade": 0.8, "x": 30.0, "y": 135.5, "w": 50, "h": 65}],
        "notes": [{
            "interId": 1, "part": 1, "measure": 1, "xmlMeasure": "1",
            "staff": 1, "staffInPart": 0, "voice": 1, "xmlX": 100, "chordX": 200.0,
            "step": "A", "alter": 0, "writtenOctave": 4, "octave": 4,
            "octaveShift": 0, "nativeOctaveShift": 0, "sourceStep": "A",
            "sourceOctave": 4, "engineAlter": 0, "fifths": 0, "clefOverride": 0,
            "bounds": [90, 110, 20, 20], "system": 1,
        }],
        "clefTimeline": {
            "schemaVersion": 1, "ruleVersion": 1, "interline": 18,
            "staves": [{"system": 1, "staff": 1, "staffInPart": 0, "centerY": 135.5,
                        "events": [{"id": "engine-start", "x": 30.0, "kind": "bass",
                                    "size": "normal", "courtesy": False, "active": True,
                                    "source": "engine", "confidence": 0.8,
                                    "bbox": [5, 103, 50, 65]}]}],
        },
        "clefReview": {
            "schemaVersion": 1, "status": "needs_review",
            "reasons": [{"code": "uncertain_clef_candidate", "staff": 1, "staffInPart": 0,
                         "measure": 1, "x": 150.0, "kind": "treble", "source": "visual",
                         "skipped": 0}],
            "pendingCandidates": [{"measure": 1, "staff": 1, "staffInPart": 0,
                                   "kind": "treble", "score": 0.65, "x": 150.0, "y": 135.5,
                                   "w": 36.0, "h": 94.0, "confirmed": False, "confidence": 0.0,
                                   "skipped": 0}],
            "resolution": {"resolved": 1, "changed": 0, "unresolved": 0},
            "diagnosticCount": 0,
        },
        "warnings": ["octave-candidate-without-line:1", "clef-missing:old"],
    }
    (raw / "notes-1.json").write_text(json.dumps(notes_data, ensure_ascii=False), encoding="utf-8")
    Image.new("RGB", (400, 300), "white").save(raw / "recognition.png")
    write_engine_score(raw / "score.mxl")
    submitted = {
        "schemaVersion": 1, "ruleVersion": 1, "interline": 18,
        "staves": [{"system": 1, "staff": 1, "staffInPart": 0, "events": [
            {"id": "engine-start", "x": 30.0, "kind": "bass", "size": "normal",
             "courtesy": False, "active": True, "source": "engine", "confidence": 0.8,
             "bbox": [5, 103, 50, 65]},
            {"id": "manual-confirm-1", "x": 145.0, "kind": "treble", "size": "small",
             "courtesy": False, "active": True, "source": "manual", "confidence": 1.0,
             "bbox": [127, 88, 36, 94]},
        ]}],
    }
    timeline_path = job / "timeline-3.json"
    timeline_path.write_text(json.dumps(submitted), encoding="utf-8")
    output_path = job / "notes-recompute-3.json"
    return {"job": job, "raw": raw, "timeline": timeline_path, "output": output_path}


def run_recompute(fixture, extra=None, include_timeline=True):
    command = [
        sys.executable, str(ROOT / "scripts" / "runtime" / "pipeline.py"), "recompute",
        "--root", str(ROOT), "--job", str(fixture["job"]), "--extension", ".pdf",
        "--version", "3", "--output", str(fixture["output"]),
    ]
    if include_timeline:
        command += ["--timeline", str(fixture["timeline"])]
    if extra:
        command += extra
    return subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


class PipelineRecomputeTests(unittest.TestCase):
    def test_recompute_writes_notes_and_versioned_score_without_touching_raw(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = create_recompute_job(Path(temp))
            raw = fixture["raw"]
            before = {path.name: path.read_bytes() for path in sorted(raw.iterdir())}
            result = run_recompute(fixture)
            self.assertEqual(result.returncode, 0, result.stderr)
            after = {path.name: path.read_bytes() for path in sorted(raw.iterdir())}
            self.assertEqual(after, before)
            self.assertTrue(fixture["output"].is_file())
            updated = json.loads(fixture["output"].read_text(encoding="utf-8"))
            self.assertEqual((updated["width"], updated["height"], updated["interline"],
                              updated["engine"]), (400, 300, 18, "Audiveris 5.11.0"))
            self.assertEqual(updated["clefReview"]["status"], "pass")
            self.assertEqual(updated["clefReview"]["pendingCandidates"], [])
            self.assertEqual(updated["clefReview"]["reasons"], [])
            updated_note = updated["notes"][0]
            self.assertEqual((updated_note["step"], updated_note["alter"],
                              updated_note["writtenOctave"], updated_note["octave"]), ("F", 0, 6, 6))
            self.assertEqual(updated_note["clefOverride"], 1)
            self.assertNotIn("skipLabel", updated_note)
            self.assertEqual(updated["warnings"], ["octave-candidate-without-line:1"])
            self.assertEqual(updated["musicxmlTimelineVersion"], MUSICXML_TIMELINE_VERSION)
            staff = updated["clefTimeline"]["staves"][0]
            self.assertEqual(staff["centerY"], 135.5)
            events = staff["events"]
            ids = [item["id"] for item in events]
            self.assertIn("manual-confirm-1", ids)
            self.assertTrue(all(isinstance(item, str) and item for item in ids))
            self.assertEqual(ids, [item["id"] for item in sorted(events, key=lambda e: (e["x"], e["id"]))])
            score = fixture["job"] / "score-3.mxl"
            self.assertTrue(score.is_file())
            root = musicxml_root(score)
            clef = root.find(".//clef")
            assert clef is not None
            self.assertEqual((clef.findtext("sign"), clef.findtext("line"), clef.get("number")),
                             ("G", "2", "1"))
            pitch = root.find(".//pitch")
            assert pitch is not None
            self.assertEqual((pitch.findtext("step"), pitch.findtext("alter"), pitch.findtext("octave")),
                             ("F", None, "6"))
            self.assertIn("clef recompute:", result.stdout)

    def test_recompute_replays_artifact_cleanup_on_dirty_engine_baseline(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = create_recompute_job(Path(temp))
            raw = fixture["raw"]
            notes_data = json.loads((raw / "notes-1.json").read_text(encoding="utf-8"))
            notes_data["glyphArtifacts"] = [artifact_record()]
            (raw / "notes-1.json").write_text(json.dumps(notes_data, ensure_ascii=False), encoding="utf-8")
            write_artifact_baseline(raw / "timeline-base-score.mxl")
            before = {str(path.relative_to(raw)): path.read_bytes()
                      for path in sorted(raw.rglob("*")) if path.is_file()}
            result = run_recompute(fixture)
            self.assertEqual(result.returncode, 0, result.stderr)
            after = {str(path.relative_to(raw)): path.read_bytes()
                     for path in sorted(raw.rglob("*")) if path.is_file()}
            self.assertEqual(after, before)
            updated = json.loads(fixture["output"].read_text(encoding="utf-8"))
            self.assertEqual([note["interId"] for note in updated["notes"]], [1])
            self.assertEqual(updated["headCount"], 1)
            self.assertEqual(len(updated["glyphArtifacts"]), 1)
            self.assertEqual((updated["notes"][0]["step"], updated["notes"][0]["writtenOctave"]),
                             ("F", 6))
            root = musicxml_root(fixture["job"] / "score-3.mxl")
            pitches = root.findall(".//pitch")
            self.assertEqual(len(pitches), 1)
            self.assertEqual((pitches[0].findtext("step"), pitches[0].findtext("octave")), ("F", "6"))
            rests = [note for note in root.findall(".//note") if note.find("rest") is not None]
            self.assertEqual(len(rests), 1)
            self.assertEqual((rests[0].findtext("duration"), rests[0].findtext("voice")), ("24", "5"))
            clef = root.find(".//clef")
            assert clef is not None
            self.assertEqual((clef.findtext("sign"), clef.findtext("line")), ("G", "2"))
            validate_pitches(updated, fixture["job"] / "score-3.mxl")

    def test_recompute_uses_engine_baseline_when_raw_score_is_already_patched(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = create_recompute_job(Path(temp))
            raw = fixture["raw"]
            (raw / "omr").mkdir()
            (raw / "omr" / "engine-input.mxl").write_bytes((raw / "score.mxl").read_bytes())
            notes_data = json.loads((raw / "notes-1.json").read_text(encoding="utf-8"))
            notes_data["notes"][0].update({"step": "F", "alter": 0, "writtenOctave": 6,
                                           "octave": 6, "clefOverride": 1})
            notes_data["musicxmlTimelineVersion"] = 1
            (raw / "notes-1.json").write_text(json.dumps(notes_data, ensure_ascii=False), encoding="utf-8")
            write_engine_score(raw / "score.mxl", step="F", octave=6, with_clef=True)
            before = {str(path.relative_to(raw)): path.read_bytes()
                      for path in sorted(raw.rglob("*")) if path.is_file()}
            result = run_recompute(fixture)
            self.assertEqual(result.returncode, 0, result.stderr)
            after = {str(path.relative_to(raw)): path.read_bytes()
                     for path in sorted(raw.rglob("*")) if path.is_file()}
            self.assertEqual(after, before)
            updated = json.loads(fixture["output"].read_text(encoding="utf-8"))
            self.assertEqual(updated["clefReview"]["status"], "pass")
            updated_note = updated["notes"][0]
            self.assertEqual((updated_note["step"], updated_note["alter"],
                              updated_note["writtenOctave"], updated_note["octave"]), ("F", 0, 6, 6))
            self.assertEqual(updated_note["clefOverride"], 1)
            self.assertEqual(updated["musicxmlTimelineVersion"], MUSICXML_TIMELINE_VERSION)
            root = musicxml_root(fixture["job"] / "score-3.mxl")
            pitch = root.find(".//pitch")
            assert pitch is not None
            self.assertEqual(pitch.findtext("step"), "F")
            self.assertEqual(pitch.findtext("octave"), "6")
            self.assertIsNotNone(root.find(".//clef"))

    def test_recompute_rejects_invalid_timeline_without_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = create_recompute_job(Path(temp))
            before = {path.name: path.read_bytes() for path in sorted(fixture["raw"].iterdir())}
            fixture["timeline"].write_text("{}", encoding="utf-8")
            result = run_recompute(fixture)
            self.assertNotEqual(result.returncode, 0)
            error = json.loads((fixture["job"] / "error.json").read_text(encoding="utf-8"))
            self.assertEqual(error["code"], "invalid-timeline")
            self.assertFalse(fixture["output"].exists())
            self.assertFalse((fixture["job"] / "score-3.mxl").exists())
            after = {path.name: path.read_bytes() for path in sorted(fixture["raw"].iterdir())}
            self.assertEqual(after, before)

    def test_recompute_requires_timeline_argument(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = create_recompute_job(Path(temp))
            result = run_recompute(fixture, include_timeline=False)
            self.assertNotEqual(result.returncode, 0)
            error = json.loads((fixture["job"] / "error.json").read_text(encoding="utf-8"))
            self.assertEqual(error["code"], "invalid-recompute-request")
            self.assertFalse(fixture["output"].exists())
            self.assertFalse((fixture["job"] / "score-3.mxl").exists())

    def test_recompute_prefers_saved_timeline_base_over_broken_engine_input(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = create_recompute_job(Path(temp))
            raw = fixture["raw"]
            notes_data = json.loads((raw / "notes-1.json").read_text(encoding="utf-8"))
            notes_data["musicxmlTimelineVersion"] = 1
            (raw / "notes-1.json").write_text(json.dumps(notes_data, ensure_ascii=False), encoding="utf-8")
            # 旧任务容易缺少可用 omr 导出；只要识别阶段留存的干净基线存在，就应优先使用它。
            write_engine_score(raw / "timeline-base-score.mxl")
            (raw / "omr").mkdir()
            (raw / "omr" / "engine-input.mxl").write_bytes(b"not a musicxml archive")
            before = {str(path.relative_to(raw)): path.read_bytes()
                      for path in sorted(raw.rglob("*")) if path.is_file()}
            result = run_recompute(fixture)
            self.assertEqual(result.returncode, 0, result.stderr)
            after = {str(path.relative_to(raw)): path.read_bytes()
                     for path in sorted(raw.rglob("*")) if path.is_file()}
            self.assertEqual(after, before)
            root = musicxml_root(fixture["job"] / "score-3.mxl")
            self.assertEqual(len(root.findall(".//clef")), 1)
            pitch = root.find(".//pitch")
            assert pitch is not None
            self.assertEqual((pitch.findtext("step"), pitch.findtext("octave")), ("F", "6"))


if __name__ == "__main__":
    unittest.main()
