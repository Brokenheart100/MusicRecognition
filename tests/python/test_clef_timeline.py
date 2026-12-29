"""ClefTimeline、PitchResolver 与三态门禁的单元测试。"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef.timeline import (build_clef_timeline, build_engine_clef_timeline, effective_clef,
    normalize_timeline, validate_timeline)
from clef.pitch_resolver import key_alteration, resolve_note_pitches, resolve_pitch
from clef.gate import (STATUS_BLOCKED, STATUS_NEEDS_REVIEW, STATUS_PASS, apply_candidate_policy,
    evaluate_clef_review, review_warnings)


def base_data():
    return {
        "interline": 18,
        "staves": [
            {"id": 1, "system": 1, "left": 100, "right": 1000, "top": [100, 100], "bottom": [171, 171]},
        ],
        "clefs": [
            {"measure": 1, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
             "grade": 0.8, "x": 110.0, "y": 135.5, "w": 50, "h": 65},
        ],
        "notes": [
            {"interId": 1, "staff": 1, "staffInPart": 0, "measure": 1, "chordX": 500.0,
             "sourceStep": "B", "sourceOctave": 3, "step": "B", "alter": 1,
             "writtenOctave": 3, "octave": 3, "octaveShift": 0, "engineAlter": 1,
             "fifths": 0, "clefOverride": 0},
        ],
    }


def visual_candidate(score=0.8, x=400.0, kind="treble"):
    return {"measure": 1, "staff": 1, "staffInPart": 0, "kind": kind, "score": score,
            "x": x, "y": 135.5, "w": 36.0, "h": 94.0, "confirmed": False, "confidence": 0.0}


class TimelineTests(unittest.TestCase):
    def test_two_staves_with_same_staff_in_part_are_matched_by_y(self):
        data = {
            "interline": 18,
            "staves": [
                {"id": 4, "system": 2, "left": 153, "right": 2329, "top": [1500, 1500], "bottom": [1571, 1571]},
                {"id": 8, "system": 4, "left": 153, "right": 2329, "top": [2584, 2584], "bottom": [2655, 2655]},
            ],
            "clefs": [
                {"staffInPart": 1, "shape": "BASS F_CLEF", "grade": 0.79, "x": 185.0, "y": 1551.5, "w": 50, "h": 65},
                {"staffInPart": 1, "shape": "BASS F_CLEF_SMALL", "grade": 0.75, "x": 2303.0, "y": 2610.5, "w": 38, "h": 45},
            ],
            "notes": [
                {"staff": 4, "staffInPart": 1, "chordX": 600.0, "measure": 3},
                {"staff": 8, "staffInPart": 1, "chordX": 600.0, "measure": 8},
            ],
        }
        timeline = build_engine_clef_timeline(data)
        by_staff = {entry["staff"]: entry for entry in timeline["staves"]}
        self.assertEqual(set(by_staff), {4, 8})
        self.assertEqual(by_staff[4]["events"][0]["x"], 185.0)
        self.assertEqual(by_staff[8]["events"][0]["x"], 2303.0)

    def test_courtesy_clef_is_inactive(self):
        data = base_data()
        data["clefs"] = [
            {"measure": 1, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
             "grade": 0.8, "x": 110.0, "y": 135.5, "w": 50, "h": 65},
            {"measure": 2, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF_SMALL",
             "grade": 0.8, "x": 950.0, "y": 135.5, "w": 38, "h": 45},
        ]
        timeline = build_engine_clef_timeline(data)
        events = timeline["staves"][0]["events"]
        self.assertEqual([event["courtesy"] for event in events], [False, True])
        self.assertEqual([event["active"] for event in events], [True, False])

    def test_gate_policy_controls_visual_candidate_active_flag(self):
        accepted_candidate = visual_candidate(0.8)
        uncertain_candidate = visual_candidate(0.65)
        apply_candidate_policy([accepted_candidate, uncertain_candidate])
        accepted = build_clef_timeline(base_data(), [accepted_candidate])
        uncertain = build_clef_timeline(base_data(), [uncertain_candidate])
        accepted_visual = [e for e in accepted["staves"][0]["events"] if e["source"] == "visual"][0]
        uncertain_visual = [e for e in uncertain["staves"][0]["events"] if e["source"] == "visual"][0]
        self.assertTrue(accepted_candidate["active"])
        self.assertFalse(uncertain_candidate["active"])
        self.assertTrue(accepted_visual["active"])
        self.assertFalse(uncertain_visual["active"])
        accepted_clef = effective_clef(accepted, 1, 500.0)
        uncertain_clef = effective_clef(uncertain, 1, 500.0)
        assert accepted_clef is not None and uncertain_clef is not None
        self.assertEqual(accepted_clef["kind"], "treble")
        self.assertEqual(uncertain_clef["kind"], "bass")

    def test_visual_candidate_without_gate_flag_is_inactive(self):
        timeline = build_clef_timeline(base_data(), [visual_candidate(0.9)])
        visual = [e for e in timeline["staves"][0]["events"] if e["source"] == "visual"][0]
        self.assertFalse(visual["active"])
        timeline_clef = effective_clef(timeline, 1, 500.0)
        assert timeline_clef is not None
        self.assertEqual(timeline_clef["kind"], "bass")

    def test_events_have_deterministic_ids_and_center_y(self):
        first = build_engine_clef_timeline(base_data())
        second = build_engine_clef_timeline(base_data())
        events = first["staves"][0]["events"]
        self.assertTrue(events)
        self.assertIsInstance(events[0]["id"], str)
        self.assertTrue(events[0]["id"])
        self.assertEqual([e["id"] for e in events], [e["id"] for e in second["staves"][0]["events"]])
        self.assertEqual(first["staves"][0]["centerY"], 135.5)

    def test_existing_event_ids_are_preserved(self):
        candidate = visual_candidate(0.8)
        candidate["id"] = "candidate-keep-me"
        apply_candidate_policy([candidate])
        timeline = build_clef_timeline(base_data(), [candidate], [
            {"staff": 1, "x": 800.0, "kind": "bass", "id": "manual-keep-me"},
        ])
        events = timeline["staves"][0]["events"]
        ids = [event["id"] for event in events]
        self.assertIn("candidate-keep-me", ids)
        self.assertIn("manual-keep-me", ids)
        self.assertEqual(ids, [event["id"] for event in sorted(events, key=lambda e: (e["x"], e["id"]))])
        self.assertEqual(len(ids), len(set(ids)))

    def test_normalize_old_timeline_adds_ids_and_center_y(self):
        old = {"staves": [{"system": 1, "staff": 1, "staffInPart": 0, "events": [
            {"x": 400.0, "kind": "TREBLE", "source": "visual", "active": True},
            {"x": 100.0, "kind": "bass", "source": "engine"},
        ]}]}
        normalized = normalize_timeline(old, base_data())
        self.assertEqual(normalized["schemaVersion"], 1)
        self.assertEqual(normalized["staves"][0]["centerY"], 135.5)
        self.assertEqual([e["x"] for e in normalized["staves"][0]["events"]], [100.0, 400.0])
        self.assertTrue(all(isinstance(e["id"], str) and e["id"] for e in normalized["staves"][0]["events"]))
        self.assertNotIn("id", old["staves"][0]["events"][0])

    def test_missing_start_clef_is_an_issue(self):
        data = base_data()
        data["clefs"] = []
        timeline = build_engine_clef_timeline(data)
        issues = validate_timeline(data, timeline)
        self.assertIn("missing_start_clef", [issue["code"] for issue in issues])

    def test_unsupported_clef_kind_is_an_issue(self):
        data = base_data()
        data["clefs"][0]["shape"] = "BARITONE C_CLEF"
        timeline = build_engine_clef_timeline(data)
        issues = validate_timeline(data, timeline)
        self.assertTrue(any(issue["code"] == "unsupported_clef" for issue in issues))

    def test_same_position_conflicting_clef_kinds_is_an_issue(self):
        data = base_data()
        timeline = build_engine_clef_timeline(data)
        events = timeline["staves"][0]["events"]
        events.append({"x": 110.0, "kind": "treble", "size": "small", "courtesy": False,
                       "active": True, "source": "visual", "confidence": 0.8, "bbox": [0, 0, 0, 0]})
        issues = validate_timeline(data, timeline)
        self.assertIn("clef_conflict", [issue["code"] for issue in issues])

    def test_manual_event_overrides_auto_event_near_same_x(self):
        data = base_data()
        timeline = build_clef_timeline(data, [], [{"staff": 1, "x": 115.0, "kind": "treble"}])
        events = timeline["staves"][0]["events"]
        self.assertEqual([event["source"] for event in events], ["manual"])
        self.assertEqual(events[0]["kind"], "treble")


class PitchResolverTests(unittest.TestCase):
    def test_bass_to_treble_recomputes_g5_sharp(self):
        data = base_data()
        candidate = visual_candidate(0.8)
        apply_candidate_policy([candidate])
        timeline = build_clef_timeline(data, [candidate])
        report = resolve_note_pitches(data, timeline)
        note = data["notes"][0]
        self.assertEqual((note["step"], note["alter"], note["writtenOctave"], note["octave"]), ("G", 1, 5, 5))
        self.assertEqual(note["clefOverride"], 1)
        self.assertEqual(report["changed"], 1)
        self.assertEqual(report["unresolved"], 0)

    def test_same_clef_preserves_written_pitch(self):
        data = base_data()
        timeline = build_clef_timeline(data, [])
        report = resolve_note_pitches(data, timeline)
        note = data["notes"][0]
        self.assertEqual((note["step"], note["alter"], note["writtenOctave"]), ("B", 1, 3))
        self.assertEqual(note["clefOverride"], 0)
        self.assertEqual(report["changed"], 0)

    def test_missing_timeline_clef_skips_note(self):
        data = base_data()
        data["clefs"] = []
        timeline = build_engine_clef_timeline(data)
        report = resolve_note_pitches(data, timeline)
        self.assertTrue(data["notes"][0].get("skipLabel"))
        self.assertEqual(report["unresolved"], 1)
        self.assertEqual(report["issues"][0]["code"], "clef_resolution_failed")

    def test_key_alteration_order(self):
        self.assertEqual(key_alteration(2, "F"), 1)
        self.assertEqual(key_alteration(2, "C"), 1)
        self.assertEqual(key_alteration(-2, "B"), -1)
        self.assertEqual(key_alteration(-2, "E"), -1)
        self.assertEqual(key_alteration(-2, "C"), 0)

    def test_unsupported_target_clef_is_rejected(self):
        note = base_data()["notes"][0]
        result, error = resolve_pitch(note, {"kind": "bass"}, {"kind": "baritone"})
        self.assertIsNone(result)
        self.assertTrue(error is not None and error.startswith("unsupported_clef"))

    def _pitch_note(self, **overrides):
        note = {"interId": 1, "staff": 1, "staffInPart": 0, "measure": 3, "chordX": 500.0,
                "sourceStep": "A", "sourceOctave": 2, "step": "A", "alter": 2,
                "writtenOctave": 2, "octave": 2, "octaveShift": 0, "engineAlter": 2,
                "fifths": 4, "clefOverride": 0, "engineAccidental": 2}
        note.update(overrides)
        return note

    def test_double_sharp_keeps_absolute_alter_after_clef_change(self):
        # 任务 516bc820 第 10 页：低音谱号误读的 A 双升在换高音谱号后是 F 双升，不能叠上 E 大调的升 F 变成三升。
        result, error = resolve_pitch(self._pitch_note(), {"kind": "bass"}, {"kind": "treble"})
        self.assertIsNone(error)
        self.assertEqual(result, {"step": "F", "alter": 2, "writtenOctave": 4})

    def test_explicit_sharp_equal_to_key_stays_sharp_on_target_letter(self):
        # C 在四升调号里本来已是 C#，谱面仍印了临时升号；换读 A 后也是 A#，而不是 A 还原。
        note = self._pitch_note(sourceStep="C", sourceOctave=3, step="C", alter=1, writtenOctave=3,
                                octave=3, engineAlter=1, engineAccidental=1)
        result, error = resolve_pitch(note, {"kind": "bass"}, {"kind": "treble"})
        self.assertIsNone(error)
        self.assertEqual(result, {"step": "A", "alter": 1, "writtenOctave": 4})

    def test_key_sharp_without_printed_accidental_uses_target_key(self):
        note = self._pitch_note(sourceStep="C", sourceOctave=3, step="C", alter=1, writtenOctave=3,
                                octave=3, engineAlter=1, engineAccidental=None)
        result, error = resolve_pitch(note, {"kind": "bass"}, {"kind": "treble"})
        self.assertIsNone(error)
        self.assertEqual(result, {"step": "A", "alter": 0, "writtenOctave": 4})

    def test_explicit_natural_overrides_key_instead_of_subtracting_it(self):
        # F 在四升调号里是 F#；还原号是绝对 0，换读 D 后是 D 还原而不是 D♭。
        natural = self._pitch_note(sourceStep="F", sourceOctave=2, step="F", alter=0, writtenOctave=2,
                                   octave=2, engineAlter=0, engineAccidental=0)
        result, error = resolve_pitch(natural, {"kind": "bass"}, {"kind": "treble"})
        self.assertIsNone(error)
        self.assertEqual(result, {"step": "D", "alter": 0, "writtenOctave": 4})
        key_only = self._pitch_note(sourceStep="F", sourceOctave=2, step="F", alter=1, writtenOctave=2,
                                    octave=2, engineAlter=1, engineAccidental=None)
        result, error = resolve_pitch(key_only, {"kind": "bass"}, {"kind": "treble"})
        self.assertIsNone(error)
        self.assertEqual(result, {"step": "D", "alter": 1, "writtenOctave": 4})

    def test_legacy_raw_without_accidental_field_keeps_double_sharp_in_range(self):
        note = self._pitch_note()
        note.pop("engineAccidental")
        result, error = resolve_pitch(note, {"kind": "bass"}, {"kind": "treble"})
        self.assertIsNone(error)
        self.assertEqual(result, {"step": "F", "alter": 2, "writtenOctave": 4})

    def test_real_page_invalid_pitch_notes_resolve_within_domain_range(self):
        data = base_data()
        data["clefs"][0]["shape"] = "BASS F_CLEF"
        note = self._pitch_note()
        data["notes"] = [note]
        candidate = visual_candidate(0.8)
        apply_candidate_policy([candidate])
        timeline = build_clef_timeline(data, [candidate])
        report = resolve_note_pitches(data, timeline)
        self.assertEqual(report["unresolved"], 0)
        self.assertEqual((note["step"], note["alter"], note["writtenOctave"]), ("F", 2, 4))
        self.assertEqual(note["clefOverride"], 1)
        self.assertTrue(-2 <= note["alter"] <= 2 and 0 <= note["writtenOctave"] <= 9)


class GateTests(unittest.TestCase):
    def test_uncertain_candidate_enters_needs_review(self):
        data = base_data()
        candidate = visual_candidate(0.65)
        apply_candidate_policy([candidate])
        timeline = build_clef_timeline(data, [candidate])
        review = evaluate_clef_review(data, timeline, [candidate])
        self.assertEqual(review["status"], STATUS_NEEDS_REVIEW)
        self.assertEqual(review["pendingCandidates"][0]["score"], 0.65)

    def test_pass_when_only_accepted_candidate(self):
        data = base_data()
        candidate = visual_candidate(0.8)
        apply_candidate_policy([candidate])
        timeline = build_clef_timeline(data, [candidate])
        review = evaluate_clef_review(data, timeline, [candidate])
        self.assertEqual(review["status"], STATUS_PASS)
        self.assertEqual(review["reasons"], [])

    def test_resolution_issue_enters_needs_review(self):
        data = base_data()
        data["clefs"] = []
        timeline = build_engine_clef_timeline(data)
        resolution = resolve_note_pitches(data, timeline)
        review = evaluate_clef_review(data, timeline, [], resolution=resolution)
        self.assertEqual(review["status"], STATUS_NEEDS_REVIEW)
        codes = [reason["code"] for reason in review["reasons"]]
        self.assertIn("missing_start_clef", codes)
        self.assertIn("clef_resolution_failed", codes)

    def test_blocked_reason_is_blocked(self):
        review = evaluate_clef_review(base_data(), build_clef_timeline(base_data(), []), [], blocked_reason="io-error")
        self.assertEqual(review["status"], STATUS_BLOCKED)

    def test_suspicious_evidence_enters_needs_review(self):
        data = base_data()
        timeline = build_clef_timeline(data, [])
        review = evaluate_clef_review(data, timeline, [], suspicious=[{"staff": 1, "measure": 1, "x": 700.0}])
        self.assertEqual(review["status"], STATUS_NEEDS_REVIEW)
        self.assertEqual(review["reasons"][0]["code"], "suspicious_clef_symbol")

    def test_review_warnings_skip_uncertain_candidate_duplicate(self):
        data = base_data()
        data["clefs"] = []
        timeline = build_engine_clef_timeline(data)
        resolution = resolve_note_pitches(data, timeline)
        review = evaluate_clef_review(data, timeline, [], resolution=resolution)
        warnings = review_warnings(review)
        self.assertTrue(any(w.startswith("clef-missing:") for w in warnings))


if __name__ == "__main__":
    unittest.main()
