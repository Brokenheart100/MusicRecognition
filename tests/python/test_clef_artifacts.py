"""谱号字形被误拆成低分伪和弦时的冲突裁决、清除与重算回归。"""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))
from clef.artifacts import (
    GLYPH_ARTIFACT_COVERAGE_MIN,
    GLYPH_ARTIFACT_HEAD_GRADE_MAX,
    remove_accepted_glyph_artifacts,
    remove_recorded_glyph_artifacts,
)
from clef.font_detector import compare_with_engine, merge_candidates
from clef.gate import (
    apply_candidate_policy,
    evaluate_clef_review,
    review_warnings,
    suppress_uncertain_notes,
    warnings as clef_warnings,
)
from clef.manual import apply_manual_timeline
from clef.pitch_resolver import resolve_note_pitches
from clef.scan import _append_candidate
from clef.timeline_evidence import build_clef_timeline

BAND = {"staff": 12, "staffInPart": 1, "system": 6, "left": 150, "right": 2332,
        "top": 3129, "bottom": 3200}


def head(inter_id, chord_id, chord_x, bounds, grade, step="C", octave=3, alter=0, **overrides):
    value = {
        "interId": inter_id, "system": 6, "staff": 12, "staffInPart": 1,
        "part": 1, "measure": 20, "voice": 5, "chordId": chord_id,
        "step": step, "alter": alter, "octave": octave, "writtenOctave": octave,
        "octaveShift": 0, "nativeOctaveShift": 0, "chordX": chord_x,
        "xmlMeasure": "19", "xmlX": 0, "xmlExportOccurrences": 1,
        "fifths": 0, "sourceFifths": 0, "sourceAlter": alter,
        "clefOverride": 0, "sourceStep": step, "sourceOctave": octave,
        "engineAlter": alter, "grade": grade, "bounds": list(bounds),
    }
    value.update(overrides)
    return value


def page_data():
    """Tasks f0b48c7e… p2 staff 12 的真实几何与置信度；只含回归所需的最小子集。"""
    notes = [
        head(6406, 10070, 1541.0, [1536, 3128, 17, 18], 0.174, step="G", octave=3),
        head(6290, 10070, 1541.0, [1524, 3165, 20, 18], 0.322, step="C", octave=3),
        head(6318, 10070, 1541.0, [1538, 3172, 21, 18], 0.180, step="B", alter=-1, octave=2),
        # 下一小节的第一枚真实符头；补检接受后应改按高音谱号读取。
        head(6417, 10071, 1602.0, [1592, 3129, 21, 18], 0.760, step="G", octave=3,
             measure=21, xmlMeasure="20"),
    ]
    return {
        "sheet": 1, "headCount": len(notes), "engine": "Audiveris 5.11.0",
        "width": 2481, "height": 3508, "interline": 18,
        "unsupported": [], "warnings": [],
        "clefs": [{"measure": 19, "part": 1, "staffInPart": 1, "shape": "BASS F_CLEF",
                   "grade": 0.567, "x": 185.0, "y": 3160.5, "w": 50, "h": 65}],
        "staves": [{"id": 12, "system": 6, "left": 150, "right": 2332,
                    "top": [3129, 3129], "bottom": [3200, 3200]}],
        "notes": notes,
    }


def append(data, **overrides):
    params = {"kind": "treble", "score": 0.769, "x": 1540.0, "y": 3171.0,
              "w": 36.0, "h": 94.0, "interline": 18.0}
    params.update(overrides)
    kind = params.pop("kind")
    interline = params.pop("interline")
    found, diagnostics = [], []
    reason = _append_candidate(found, data, BAND, kind, params["score"], params["x"],
                               params["y"], params["w"], params["h"], interline,
                               diagnostics=diagnostics)
    return found, diagnostics, reason


class GlyphArtifactConflictTests(unittest.TestCase):
    def test_strong_clef_candidate_supersedes_fully_covered_low_grade_chord(self):
        data = page_data()
        found, diagnostics, reason = append(data)
        self.assertIsNone(reason)
        self.assertEqual(len(found), 1)
        candidate = found[0]
        # 伪和弦不能再被当成“候选右侧第一枚音”而把谱号归入第 20 小节。
        self.assertEqual(candidate["measure"], 21)
        self.assertEqual(candidate["score"], 0.769)
        self.assertEqual(len(candidate["supersedes"]), 1)
        evidence = candidate["supersedes"][0]
        self.assertEqual(evidence["reason"], "clef-glyph-misread")
        self.assertEqual(evidence["chordId"], 10070)
        self.assertEqual(evidence["interIds"], [6290, 6318, 6406])
        self.assertEqual(evidence["headGrades"], [0.322, 0.18, 0.174])
        self.assertGreaterEqual(min(evidence["coverage"]), GLYPH_ARTIFACT_COVERAGE_MIN)
        self.assertEqual(diagnostics[-1]["result"], "accepted")
        self.assertEqual(diagnostics[-1]["supersedes"], [10070])

    def test_real_high_grade_chord_member_still_vetoes_candidate(self):
        data = page_data()
        data["notes"][1]["grade"] = 0.71
        found, diagnostics, reason = append(data)
        self.assertEqual(reason, "near_notehead")
        self.assertEqual(found, [])
        self.assertEqual(diagnostics[-1]["result"], "near_notehead")

    def test_partially_outside_chord_still_vetoes_candidate(self):
        data = page_data()
        # 第三个符头完全伸到候选右侧之外：不是整枚和弦被包在谱号轮廓里。
        data["notes"][2]["bounds"] = [1560, 3172, 21, 18]
        found, _, reason = append(data)
        self.assertEqual(reason, "near_notehead")
        self.assertEqual(found, [])

    def test_mixed_chords_under_candidate_are_not_superseded(self):
        data = page_data()
        data["notes"].append(head(9999, 10099, 1541.0, [1526, 3135, 18, 18], 0.20,
                                  step="E", octave=3))
        data["headCount"] = len(data["notes"])
        found, _, reason = append(data)
        self.assertEqual(reason, "near_notehead")
        self.assertEqual(found, [])

    def test_single_low_grade_head_is_not_treated_as_glyph_artifact_chord(self):
        data = page_data()
        data["notes"] = data["notes"][:1]
        data["headCount"] = 1
        found, _, reason = append(data)
        self.assertEqual(reason, "near_notehead")
        self.assertEqual(found, [])

    def test_below_auto_accept_score_does_not_supersede_artifact_chord(self):
        data = page_data()
        found, _, reason = append(data, score=0.69)
        self.assertEqual(reason, "near_notehead")
        self.assertEqual(found, [])
        self.assertTrue(0.69 < 0.70)

    def test_exact_auto_accept_score_can_supersede(self):
        data = page_data()
        found, diagnostics, reason = append(data, score=0.70)
        self.assertIsNone(reason)
        self.assertEqual(found[0]["score"], 0.70)
        self.assertEqual(found[0]["measure"], 21)
        self.assertEqual(found[0]["supersedes"][0]["chordId"], 10070)
        self.assertEqual(diagnostics[-1]["result"], "accepted")

    def test_missing_or_invalid_grade_keeps_real_conflict_veto(self):
        for missing in (None, "NaN", True):
            with self.subTest(grade=missing):
                data = page_data()
                if missing is None:
                    data["notes"][1].pop("grade")
                else:
                    data["notes"][1]["grade"] = missing
                found, _, reason = append(data)
                self.assertEqual(reason, "near_notehead")
                self.assertEqual(found, [])

    def test_thresholds_keep_real_notes_with_normal_grade(self):
        # 同页真实低分音约为 0.59–0.62；伪符头为 0.17–0.32，门槛留足间隔。
        self.assertGreater(GLYPH_ARTIFACT_HEAD_GRADE_MAX, 0.322)
        self.assertLess(GLYPH_ARTIFACT_HEAD_GRADE_MAX, 0.59)
        self.assertLess(GLYPH_ARTIFACT_COVERAGE_MIN, 0.952)


class GlyphArtifactCleanupTests(unittest.TestCase):
    def _accepted(self):
        data = page_data()
        found, _, reason = append(data)
        self.assertIsNone(reason)
        apply_candidate_policy(found)
        return data, found

    def test_accepted_candidate_removes_only_its_misread_chord(self):
        data, candidates = self._accepted()
        cleaned_before = copy.deepcopy(data)
        records = remove_accepted_glyph_artifacts(data, candidates)
        self.assertEqual(len(records), 1)
        self.assertEqual([n["interId"] for n in data["notes"]], [6417])
        self.assertEqual(data["headCount"], 1)
        record = data["glyphArtifacts"][0]
        self.assertEqual(record["reason"], "clef-glyph-misread")
        self.assertEqual((record["staff"], record["staffInPart"], record["kind"]),
                         (12, 1, "treble"))
        self.assertEqual((record["candidateX"], record["candidateScore"]), (1540.0, 0.769))
        self.assertEqual(record["chordId"], 10070)
        self.assertEqual(record["interIds"], [6290, 6318, 6406])
        self.assertEqual([n["interId"] for n in record["notes"]], [6406, 6290, 6318])
        self.assertTrue(all(n["chordId"] == 10070 for n in record["notes"]))
        # 原始识别对象保持原样作为审计证据；派生 notes 才做删除。
        self.assertEqual(len(cleaned_before["notes"]), 4)
        self.assertNotIn("glyphArtifacts", cleaned_before)

    def test_failed_cleanup_with_existing_records_leaves_data_untouched(self):
        data, candidates = self._accepted()
        dummy = {"reason": "existing", "staff": 12, "chordId": 1, "interIds": [1], "notes": []}
        data["glyphArtifacts"] = [dummy]
        before = copy.deepcopy(data)
        invalid = copy.deepcopy(candidates[0])
        invalid["supersedes"] = [{"reason": "clef-glyph-misread", "chordId": 777,
                                   "interIds": [4242], "headGrades": [0.2], "coverage": [1.0]}]
        with self.assertRaisesRegex(ValueError, "does not match recognized notes"):
            remove_accepted_glyph_artifacts(data, [candidates[0], invalid])
        self.assertEqual(data, before)
        self.assertEqual([n["interId"] for n in data["notes"]], [6406, 6290, 6318, 6417])
        self.assertEqual(data["headCount"], 4)

    def test_cleanup_drops_stale_warnings_and_unsupported_for_removed_heads_only(self):
        data, candidates = self._accepted()
        data["warnings"] = ["unresolved-rhythm:6406", "duplicate-xml-export:6290:2",
                            "octave-candidate-rejected:7", "unrecognized-head:0"]
        data["unsupported"] = ["conflicting-octave-shift:6318", "unlinked-head:999"]
        remove_accepted_glyph_artifacts(data, candidates)
        self.assertEqual(data["warnings"], ["octave-candidate-rejected:7", "unrecognized-head:0"])
        self.assertEqual(data["unsupported"], ["unlinked-head:999"])

    def test_unaccepted_candidate_leaves_notes_and_head_count_untouched(self):
        data, candidates = self._accepted()
        candidates[0]["force_review"] = True
        apply_candidate_policy(candidates)
        before = copy.deepcopy(data)
        self.assertEqual(remove_accepted_glyph_artifacts(data, candidates), [])
        self.assertEqual(data, before)

    def test_cleanup_then_resolution_uses_new_clef_for_real_notes_only(self):
        data, candidates = self._accepted()
        remove_accepted_glyph_artifacts(data, candidates)
        timeline = build_clef_timeline(data, candidates)
        resolution = resolve_note_pitches(data, timeline)
        self.assertEqual((resolution["resolved"], resolution["changed"],
                          resolution["unresolved"], resolution["issues"]), (1, 1, 0, []))
        real = data["notes"][0]
        self.assertEqual((real["interId"], real["step"], real["alter"],
                          real["writtenOctave"], real["octave"], real["clefOverride"]),
                         (6417, "E", 0, 5, 5, 1))
        self.assertNotIn("skipLabel", real)
        events = timeline["staves"][0]["events"]
        self.assertEqual([(event["kind"], event["source"], event["active"], event["x"]) for event in events],
                         [("bass", "engine", True, 185.0), ("treble", "visual", True, 1540.0)])

    def test_manual_recompute_never_restores_clef_glyph_artifacts(self):
        data, candidates = self._accepted()
        remove_accepted_glyph_artifacts(data, candidates)
        timeline = build_clef_timeline(data, candidates)

        updated = apply_manual_timeline(data, timeline)
        self.assertEqual([n["interId"] for n in updated["notes"]], [6417])
        self.assertEqual(updated["headCount"], 1)
        self.assertEqual(len(updated["glyphArtifacts"]), 1)
        self.assertEqual((updated["notes"][0]["step"], updated["notes"][0]["writtenOctave"],
                          updated["notes"][0]["clefOverride"]), ("E", 5, 1))

        # 即使旧调用方把尚未清理的原始 notes 连同清除记录一起送来，也不能复活伪音。
        resurrected_input = copy.deepcopy(updated)
        resurrected_input["notes"] = copy.deepcopy(page_data()["notes"])
        resurrected_input["headCount"] = len(resurrected_input["notes"])
        again = apply_manual_timeline(resurrected_input, timeline)
        self.assertEqual([n["interId"] for n in again["notes"]], [6417])
        self.assertEqual(again["headCount"], 1)
        self.assertEqual((again["notes"][0]["step"], again["notes"][0]["writtenOctave"]), ("E", 5))
        self.assertEqual(again["clefReview"]["status"], "pass")

    def test_recorded_artifact_removal_is_idempotent_and_ignores_real_heads(self):
        data, candidates = self._accepted()
        remove_accepted_glyph_artifacts(data, candidates)
        record = copy.deepcopy(data["glyphArtifacts"][0])
        restored = copy.deepcopy(data)
        restored["notes"] = copy.deepcopy(page_data()["notes"])
        restored["headCount"] = len(restored["notes"])
        self.assertEqual(remove_recorded_glyph_artifacts(restored), 3)
        self.assertEqual([n["interId"] for n in restored["notes"]], [6417])
        self.assertEqual(restored["headCount"], 1)
        self.assertEqual(remove_recorded_glyph_artifacts(restored), 0)
        self.assertEqual(restored["headCount"], 1)
        self.assertEqual(restored["glyphArtifacts"], [record])


class GlyphArtifactFontEvidenceTests(unittest.TestCase):
    def test_font_only_candidate_records_supersedes_and_uses_next_real_measure(self):
        data = page_data()
        detection = {"staff": 12, "staffInPart": 1, "system": 6, "x": 1540.0,
                     "y": 3171.0, "w": 36, "h": 94, "kind": "treble",
                     "score": 0.82, "source": "font"}
        result = compare_with_engine(data, [detection], 18.0)
        self.assertEqual(len(result["missingCandidates"]), 1)
        candidate = result["missingCandidates"][0]
        self.assertEqual(candidate["measure"], 21)
        self.assertEqual(candidate["supersedes"][0]["chordId"], 10070)
        self.assertEqual(candidate["supersedes"][0]["interIds"], [6290, 6318, 6406])

    def test_gray_font_only_candidate_gets_no_supersedes_evidence(self):
        data = page_data()
        detection = {"staff": 12, "staffInPart": 1, "system": 6, "x": 1540.0,
                     "y": 3171.0, "w": 36, "h": 94, "kind": "treble",
                     "score": 0.65, "source": "font"}
        result = compare_with_engine(data, [detection], 18.0)
        self.assertEqual(len(result["missingCandidates"]), 1)
        self.assertNotIn("supersedes", result["missingCandidates"][0])

    def test_font_winner_keeps_artifact_evidence_and_next_real_measure(self):
        data = page_data()
        found, _, reason = append(data)
        self.assertIsNone(reason)
        template_candidate = found[0]
        self.assertEqual(template_candidate["measure"], 21)
        font_candidate = copy.deepcopy(template_candidate)
        font_candidate.pop("supersedes")
        font_candidate.update({"score": 0.88, "x": 1541.0, "source": "font",
                               "measure": 20, "confirmed": False, "confidence": 0.0})
        merged = merge_candidates([template_candidate], [font_candidate], 18.0)
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0]["score"], merged[0]["source"]), (0.88, "font"))
        self.assertEqual(merged[0]["measure"], 21)
        self.assertEqual(merged[0]["supersedes"], template_candidate["supersedes"])

    def test_conflicting_font_kind_cannot_drop_artifact_evidence_for_auto_accept(self):
        for font_score in (0.65, 0.75, 0.769, 0.92):
            with self.subTest(font_score=font_score):
                data = page_data()
                found, _, reason = append(data)
                self.assertIsNone(reason)
                template_candidate = found[0]
                conflicting = {"staff": 12, "staffInPart": 1, "system": 6, "x": 1541.0,
                               "y": 3171.0, "w": 36, "h": 94, "kind": "bass",
                               "score": font_score, "source": "font", "confirmed": False, "confidence": 0.0}
                merged = merge_candidates([template_candidate], [conflicting], 18.0)
                self.assertEqual(len(merged), 1)
                self.assertEqual((merged[0]["kind"], merged[0]["score"]), ("treble", 0.769))
                self.assertEqual(merged[0]["supersedes"], template_candidate["supersedes"])
                self.assertTrue(merged[0]["force_review"])


def manual_timeline(include_accept=True):
    events = [{
        "x": 185.0, "kind": "bass", "size": "normal", "courtesy": False,
        "active": True, "source": "engine", "confidence": 0.567,
        "bbox": [160.0, 3128.0, 50.0, 65.0],
    }]
    if include_accept:
        events.append({
            "x": 1540.0, "kind": "treble", "size": "small", "courtesy": False,
            "active": True, "source": "manual", "confidence": 1.0,
            "bbox": [1522.0, 3124.0, 36.0, 94.0],
        })
    return {
        "schemaVersion": 1, "ruleVersion": 1, "interline": 18,
        "staves": [{"system": 6, "staff": 12, "staffInPart": 1, "events": events}],
    }


class GlyphArtifactForcedReviewTests(unittest.TestCase):
    def _forced_review_page(self):
        data = page_data()
        found, _, reason = append(data)
        self.assertIsNone(reason)
        candidate = found[0]
        candidate["force_review"] = True
        apply_candidate_policy(found)
        self.assertFalse(candidate["active"])
        self.assertEqual(remove_accepted_glyph_artifacts(data, found), [])
        self.assertEqual(len(data["notes"]), 4)
        timeline = build_clef_timeline(data, found)
        resolution = resolve_note_pitches(data, timeline)
        self.assertEqual(suppress_uncertain_notes(data, found), 4)
        review = evaluate_clef_review(data, timeline, found, resolution=resolution)
        data["clefTimeline"] = timeline
        data["clefReview"] = review
        data["warnings"] = clef_warnings(found) + review_warnings(review)
        return data, found

    def test_forced_review_keeps_supersedes_evidence_and_hides_artifact_heads(self):
        data, candidates = self._forced_review_page()
        review = data["clefReview"]
        self.assertEqual(review["status"], "needs_review")
        pending = review["pendingCandidates"][0]
        self.assertEqual(pending["supersedes"], candidates[0]["supersedes"])
        self.assertEqual(pending["skipped"], 4)
        self.assertNotIn("glyphArtifacts", data)
        # 伪符头虽然位于 candidate.x 右侧不足 0.25 行距，也必须随待确认候选一起隐藏。
        self.assertTrue(all(note.get("skipLabel") for note in data["notes"]))
        self.assertIn(
            "clef-missing:measure=21;staff=1;kind=treble;score=0.769;confirmed=0;skipped=4",
            data["warnings"])

    def test_unresolved_forced_review_keeps_fake_heads_hidden(self):
        data, _ = self._forced_review_page()
        still = apply_manual_timeline(data, manual_timeline(include_accept=False))
        self.assertEqual(still["clefReview"]["status"], "needs_review")
        self.assertEqual([n["interId"] for n in still["notes"]], [6406, 6290, 6318, 6417])
        self.assertEqual(still["headCount"], 4)
        self.assertTrue(all(note.get("skipLabel") for note in still["notes"]))
        self.assertNotIn("glyphArtifacts", still)

    def test_manual_confirmation_cleans_previously_forced_review_artifacts(self):
        data, _ = self._forced_review_page()
        before = copy.deepcopy(data)
        updated = apply_manual_timeline(data, manual_timeline(include_accept=True))
        self.assertEqual(data, before)
        self.assertEqual([n["interId"] for n in updated["notes"]], [6417])
        self.assertEqual(updated["headCount"], 1)
        self.assertEqual(len(updated["glyphArtifacts"]), 1)
        self.assertEqual(updated["glyphArtifacts"][0]["chordId"], 10070)
        self.assertEqual(updated["glyphArtifacts"][0]["candidateScore"], 0.769)
        self.assertEqual(updated["clefReview"]["status"], "pass")
        self.assertEqual(updated["clefReview"]["pendingCandidates"], [])
        self.assertEqual(updated["clefReview"]["reasons"], [])
        real = updated["notes"][0]
        self.assertEqual((real["step"], real["writtenOctave"], real["clefOverride"]), ("E", 5, 1))
        self.assertFalse(any(note.get("skipLabel") for note in updated["notes"]))
        self.assertFalse(any(str(warning).startswith("clef-missing:") for warning in updated["warnings"]))


if __name__ == "__main__":
    unittest.main()
