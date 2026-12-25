"""视觉补检漏认谱号的决策规则：能可靠修正就修，证据不足就拦。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef.scan import (SCALES, _append_candidate,
    _has_notes_after, _near_known, _near_notehead, _next_system_has_clef, confirm, describe,
    scan, templates)
from clef.gate import (AUTO_ACCEPT_SCORE, CORRECTED_PREFIX, PREFIX, accepted_candidates,
    apply_candidate_policy, is_accepted, pending_candidates, suppress_uncertain_notes, warnings)


def candidate(**overrides):
    value = {"measure": 14, "staff": 8, "staffInPart": 1, "kind": "treble",
             "score": 0.752, "x": 603.04, "y": 2643.0, "w": 36.0, "h": 94.0,
             "confirmed": False, "confidence": 0.0}
    value.update(overrides)
    return value


class TemplateQualityTests(unittest.TestCase):
    class _Patch:
        shape = (20, 20)

    class _Gray:
        shape = (200, 200)

        def __getitem__(self, key):
            return TemplateQualityTests._Patch()

    def test_low_grade_clef_is_not_used_as_template(self):
        data = {"clefs": [
            {"shape": "BASS F_CLEF", "grade": 0.571, "x": 50, "y": 50, "w": 20, "h": 20},
            {"shape": "TREBLE G_CLEF", "grade": 0.799, "x": 100, "y": 100, "w": 20, "h": 20},
        ]}
        result = templates(data, self._Gray())
        self.assertEqual([item["kind"] for item in result], ["treble"])

    def test_low_grade_clefs_fallback_when_page_has_no_reliable_template(self):
        # 某些字体页的引擎谱号 grade 整体低于 0.65（如 Animenz 任务 7d9708 的整页最高 0.623）；
        # 没有高把握模板时必须回退，否则模板补检整页静默失效，行中换谱号全部漏掉。
        data = {"clefs": [
            {"shape": "BASS F_CLEF", "grade": 0.623, "x": 50, "y": 50, "w": 20, "h": 20},
            {"shape": "TREBLE G_CLEF", "grade": 0.592, "x": 100, "y": 100, "w": 20, "h": 20},
        ]}
        result = templates(data, self._Gray())
        self.assertEqual(sorted(item["kind"] for item in result), ["bass", "treble"])

    def test_fallback_still_excludes_very_low_grade_clefs(self):
        data = {"clefs": [
            {"shape": "BASS F_CLEF", "grade": 0.45, "x": 50, "y": 50, "w": 20, "h": 20},
        ]}
        self.assertEqual(templates(data, self._Gray()), [])

    def test_duplicate_templates_keep_only_highest_grade(self):
        data = {"interline": 17, "clefs": [
            {"shape": "BASS F_CLEF", "grade": 0.79, "x": 50, "y": 50, "w": 20, "h": 20},
            {"shape": "BASS F_CLEF", "grade": 0.80, "x": 100, "y": 100, "w": 20, "h": 20},
        ]}
        result = templates(data, self._Gray())
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["kind"], "bass")
        self.assertAlmostEqual(result[0]["grade"], 0.80)

    def test_low_grade_template_is_pruned_when_same_kind_is_more_reliable(self):
        class SizedGray:
            shape = (300, 300)

            def __getitem__(self, key):
                rows, cols = key
                shape = (rows.stop - rows.start, cols.stop - cols.start)
                return type("Patch", (), {"shape": shape})()

        data = {"interline": 17, "clefs": [
            {"shape": "BASS F_CLEF", "grade": 0.789, "x": 100, "y": 100, "w": 47, "h": 61},
            {"shape": "BASS F_CLEF", "grade": 0.659, "x": 200, "y": 200, "w": 50, "h": 54},
            {"shape": "TREBLE G_CLEF", "grade": 0.70, "x": 150, "y": 150, "w": 46, "h": 119},
        ]}
        result = templates(data, SizedGray())
        self.assertEqual(
            sorted((item["kind"], round(item["grade"], 3)) for item in result),
            [("bass", 0.789), ("treble", 0.7)])

    def test_native_scale_is_available(self):
        self.assertIn(1.0, SCALES)


class NearKnownTests(unittest.TestCase):
    def test_same_staff_position_is_known(self):
        clefs = [{"staffInPart": 1, "x": 600.0, "y": 2640.0, "w": 30.0}]
        self.assertTrue(_near_known(clefs, 1, 603.0, 2643.0, 18.0))

    def test_other_system_at_same_x_is_not_known(self):
        clefs = [{"staffInPart": 1, "x": 600.0, "y": 520.0, "w": 30.0}]
        self.assertFalse(_near_known(clefs, 1, 603.0, 2643.0, 18.0))


class NoteheadProximityTests(unittest.TestCase):
    def test_candidate_centered_on_notehead_is_rejected(self):
        self.assertTrue(_near_notehead({"interline": 19, "notes": [
            {"staff": 6, "chordX": 384.0},
        ]}, 6, 370.5, 19.0))

    def test_candidate_bbox_overlapping_notehead_is_rejected(self):
        self.assertTrue(_near_notehead({"interline": 19, "notes": [
            {"staff": 6, "chordX": 400.0, "bounds": [380, 2358, 30, 20]},
        ]}, 6, 370.5, 19.0, y=2365.5, w=43.0, h=47.0))

    def test_edge_overlap_with_tall_clef_is_kept(self):
        # 真实高音谱号会从符头边缘擦过；只有一小块重叠，不能当成符杠误报。
        self.assertFalse(_near_notehead({"interline": 18, "notes": [
            {"staff": 6, "chordX": 580.5, "bounds": [570, 1568, 21, 18]},
        ]}, 6, 597.0, 18.0, y=1629.0, w=36.0, h=94.0))

    @staticmethod
    def _task_3267a9_data():
        # 任务 3267a905a63c4771aefcee0403251e60 的真实几何：前音 D4(x=1675) 在
        # 五线谱上方，行中高音谱号候选在 x=1690、y=2627、h=94，二者纵向不重叠。
        return {
            "interline": 18,
            "notes": [
                {"staff": 8, "staffInPart": 1, "measure": 8, "chordX": 1675.0,
                 "bounds": [1665, 2548, 21, 18]},
                {"staff": 8, "staffInPart": 1, "measure": 8, "chordX": 1722.0,
                 "bounds": [1712, 2645, 21, 18]},
            ],
            "clefs": [],
            "staves": [{"id": 8, "system": 4, "left": 153, "right": 2329,
                        "top": [2584, 2584], "bottom": [2655, 2655]}],
        }

    def test_previous_high_note_does_not_reject_inline_clef(self):
        data = self._task_3267a9_data()
        self.assertFalse(_near_notehead(data, 8, 1690.0, 18.0, y=2627.0, w=36.0, h=94.0))

    def test_task_inline_clef_candidate_is_kept_by_append(self):
        data = self._task_3267a9_data()
        band = {"staff": 8, "staffInPart": 1, "system": 4, "left": 153, "right": 2329,
                "top": 2584, "bottom": 2655}
        found = []
        diagnostics = []
        reason = _append_candidate(found, data, band, "treble", 0.694,
                                   1690.0, 2627.0, 36.0, 94.0, 18.0,
                                   diagnostics=diagnostics)
        self.assertIsNone(reason)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["measure"], 8)
        self.assertEqual(found[0]["kind"], "treble")
        self.assertEqual(found[0]["x"], 1690.0)
        self.assertEqual(found[0]["score"], 0.694)
        self.assertEqual(diagnostics[-1]["result"], "accepted")

    def test_rejection_records_reason(self):
        data = {
            "interline": 19,
            "notes": [{"staff": 6, "staffInPart": 1, "measure": 8, "chordX": 384.0,
                       "bounds": [374, 2358, 20, 20]}],
            "clefs": [],
            "staves": [{"id": 6, "system": 3, "left": 225, "right": 2279,
                        "top": [2322], "bottom": [2399]}],
        }
        band = {"staff": 6, "staffInPart": 1, "system": 3, "left": 225, "right": 2279,
                "top": 2322, "bottom": 2399}
        found = []
        diagnostics = []
        reason = _append_candidate(found, data, band, "bass", 0.611,
                                   384.0, 2369.5, 43.0, 47.0, 19.0,
                                   diagnostics=diagnostics)
        self.assertEqual(found, [])
        self.assertEqual(reason, "near_notehead")
        self.assertEqual(diagnostics[-1]["result"], "near_notehead")

    def test_candidate_with_clef_spacing_is_kept(self):
        found = []
        data = {
            "interline": 19,
            "notes": [{"staff": 6, "staffInPart": 1, "measure": 8, "chordX": 400.0}],
            "clefs": [],
            "staves": [{"id": 6, "system": 3, "left": 225, "right": 2279,
                        "top": [2322], "bottom": [2399]}],
        }
        band = {"staff": 6, "staffInPart": 1, "system": 3, "left": 225, "right": 2279,
                "top": 2322, "bottom": 2399}
        _append_candidate(found, data, band, "bass", 0.611, 300.0, 2369.5, 43.0, 47.0, 19.0)
        self.assertEqual(len(found), 1)

    def test_candidate_on_notehead_is_dropped_by_append(self):
        found = []
        data = {
            "interline": 19,
            "notes": [{"staff": 6, "staffInPart": 1, "measure": 8, "chordX": 384.0}],
            "clefs": [],
            "staves": [{"id": 6, "system": 3, "left": 225, "right": 2279,
                        "top": [2322], "bottom": [2399]}],
        }
        band = {"staff": 6, "staffInPart": 1, "system": 3, "left": 225, "right": 2279,
                "top": 2322, "bottom": 2399}
        _append_candidate(found, data, band, "bass", 0.611, 370.5, 2369.5, 43.0, 47.0, 19.0)
        self.assertEqual(found, [])


class VerticalAlignmentTests(unittest.TestCase):
    def _data(self):
        return {
            "interline": 24,
            "notes": [{"staff": 10, "staffInPart": 1, "measure": 21, "chordX": 503.0,
                       "bounds": [502, 3940, 30, 24]}],
            "clefs": [],
            "staves": [{"id": 10, "system": 5, "left": 239, "right": 3161,
                        "top": [3904, 3904], "bottom": [3998, 3998]}],
        }

    def _band(self):
        return {"staff": 10, "staffInPart": 1, "system": 5, "left": 239, "right": 3161,
                "top": 3904, "bottom": 3998}

    def test_candidate_shifted_one_interline_is_rejected(self):
        # 模板自带谱线；下移一个行距后会重新对齐谱线，装饰线可能被误判成谱号。
        found = []
        _append_candidate(found, self._data(), self._band(), "bass", 0.611,
                          446.0, 3967.5, 64.0, 83.0, 24.0)
        self.assertEqual(found, [])

    def test_candidate_centered_on_staff_is_kept(self):
        found = []
        _append_candidate(found, self._data(), self._band(), "bass", 0.611,
                          446.0, 3943.5, 64.0, 83.0, 24.0)
        self.assertEqual(len(found), 1)


class CandidateHeightTests(unittest.TestCase):
    def _data(self):
        return {
            "interline": 18,
            "notes": [{"staff": 8, "staffInPart": 1, "measure": 8, "chordX": 2000.0,
                       "bounds": [1990, 2600, 21, 18]}],
            "clefs": [],
            "staves": [{"id": 8, "system": 4, "left": 153, "right": 2329,
                        "top": [2584, 2584], "bottom": [2655, 2655]}],
        }

    def _band(self):
        return {"staff": 8, "staffInPart": 1, "system": 4, "left": 153, "right": 2329,
                "top": 2584, "bottom": 2655}

    def test_full_size_treble_height_is_kept(self):
        found = []
        _append_candidate(found, self._data(), self._band(), "treble", 0.72,
                          1000.0, 2619.5, 48.0, 126.0, 18.0)
        self.assertEqual(len(found), 1)

    def test_oversized_clef_height_is_rejected_with_reason(self):
        found = []
        diagnostics = []
        reason = _append_candidate(found, self._data(), self._band(), "treble", 0.72,
                                   1000.0, 2619.5, 53.0, 140.0, 18.0,
                                   diagnostics=diagnostics)
        self.assertEqual(found, [])
        self.assertEqual(reason, "height_out_of_range")
        self.assertEqual(diagnostics[-1]["result"], "height_out_of_range")

    def test_narrow_small_treble_candidate_is_kept(self):
        # 7d9708 页面同款窄体小号高音谱号：模板 34x101，宽高比 0.337，旧下限 0.35 会误杀。
        found = []
        diagnostics = []
        reason = _append_candidate(found, self._data(), self._band(), "treble", 0.789,
                                   1000.0, 2619.5, 34.0, 101.0, 18.0,
                                   diagnostics=diagnostics)
        self.assertIsNone(reason)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["score"], 0.789)
        self.assertEqual(diagnostics[-1]["result"], "accepted")

    def test_pathologically_narrow_candidate_is_rejected(self):
        found = []
        diagnostics = []
        reason = _append_candidate(found, self._data(), self._band(), "treble", 0.789,
                                   1000.0, 2619.5, 20.0, 101.0, 18.0,
                                   diagnostics=diagnostics)
        self.assertEqual(found, [])
        self.assertEqual(reason, "width_out_of_range")
        self.assertEqual(diagnostics[-1]["result"], "width_out_of_range")


class CourtesyClefTests(unittest.TestCase):
    def test_notes_after_is_detected_on_the_same_staff(self):
        data = {"interline": 18, "notes": [
            {"staff": 8, "chordX": 700.0},
            {"staff": 9, "chordX": 900.0},
        ]}
        self.assertTrue(_has_notes_after(data, 8, 603.0, 18.0))
        self.assertFalse(_has_notes_after(data, 8, 800.0, 18.0))

    def test_next_system_clef_makes_courtesy_safe_to_skip(self):
        # staff9 是另一条谱表，夹在中间；必须跳过它，才能找到 staff10 的谱号。
        data = {
            "interline": 18,
            "staves": [
                {"id": 8, "system": 4, "left": 239, "right": 3161, "top": [2555], "bottom": [2646]},
                {"id": 9, "system": 5, "left": 239, "right": 3161, "top": [2950], "bottom": [3042]},
                {"id": 10, "system": 5, "left": 239, "right": 3161, "top": [3218], "bottom": [3309]},
            ],
            "notes": [
                {"staff": 8, "staffInPart": 1, "chordX": 600.0},
                {"staff": 9, "staffInPart": 0, "chordX": 600.0},
                {"staff": 10, "staffInPart": 1, "chordX": 500.0},
            ],
            "clefs": [{"staffInPart": 1, "x": 288.5, "y": 3257.5, "w": 63}],
        }
        band = {"staff": 8, "staffInPart": 1, "system": 4, "left": 239, "right": 3161,
                "top": 2555, "bottom": 2646}
        self.assertTrue(_next_system_has_clef(data, band, 18.0))

    def test_missing_next_clef_keeps_candidate_conservative(self):
        data = {
            "interline": 18,
            "staves": [
                {"id": 8, "system": 4, "left": 239, "right": 3161, "top": [2555], "bottom": [2646]},
                {"id": 9, "system": 5, "left": 239, "right": 3161, "top": [2950], "bottom": [3042]},
                {"id": 10, "system": 5, "left": 239, "right": 3161, "top": [3218], "bottom": [3309]},
            ],
            "notes": [
                {"staff": 8, "staffInPart": 1, "chordX": 600.0},
                {"staff": 10, "staffInPart": 1, "chordX": 500.0},
            ],
            "clefs": [],
        }
        band = {"staff": 8, "staffInPart": 1, "system": 4, "left": 239, "right": 3161,
                "top": 2555, "bottom": 2646}
        self.assertFalse(_next_system_has_clef(data, band, 18.0))


class ConfirmTests(unittest.TestCase):
    def setUp(self):
        self.data = {"interline": 18}
        self.image = Image.new("RGB", (1000, 600), "white")

    def test_high_confidence_candidate_skips_model(self):
        calls = []
        def ask(_png):
            calls.append(1)
            return {"present": True, "clef": "treble", "confidence": 0.95}
        kept = confirm([candidate(score=0.80, x=300, y=300)], self.data, self.image, ask)
        self.assertEqual(calls, [])
        self.assertTrue(is_accepted(kept[0]))
        self.assertEqual(pending_candidates(kept), [])

    def test_model_is_only_called_for_gray_zone(self):
        calls = []
        def ask(_png):
            calls.append(1)
            return {"present": True, "clef": "treble", "confidence": 0.95}
        items = [candidate(score=0.80, x=300, y=300), candidate(score=0.65, x=700, y=300)]
        kept = confirm(items, self.data, self.image, ask)
        self.assertEqual(len(calls), 1)
        self.assertFalse(kept[0]["confirmed"])
        self.assertTrue(kept[1]["confirmed"])
        self.assertEqual(pending_candidates(kept), [])

    def test_model_confirmation_can_correct_gray_candidate(self):
        def ask(_png):
            return {"present": True, "clef": "treble", "confidence": 0.95}
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertTrue(kept[0]["confirmed"])
        self.assertEqual(len(accepted_candidates(kept)), 1)
        self.assertEqual(pending_candidates(kept), [])

    def test_model_rejection_keeps_candidate_and_blocks(self):
        def ask(_png):
            return {"present": False}
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertEqual(len(kept), 1)
        self.assertFalse(is_accepted(kept[0]))
        self.assertEqual(len(pending_candidates(kept)), 1)

    def test_wrong_kind_is_not_confirmed(self):
        def ask(_png):
            return {"present": True, "clef": "bass", "confidence": 0.95}
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertEqual(len(kept), 1)
        self.assertFalse(kept[0]["confirmed"])
        self.assertEqual(len(pending_candidates(kept)), 1)

    def test_model_failure_keeps_candidate_and_blocks(self):
        def ask(_png):
            raise TimeoutError("model timeout")
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertEqual(len(kept), 1)
        self.assertFalse(is_accepted(kept[0]))
        self.assertEqual(len(pending_candidates(kept)), 1)


class UncertainNoteTests(unittest.TestCase):
    def _data(self):
        return {
            "interline": 24,
            "staves": [{"id": 10, "system": 5, "left": 239, "right": 3161,
                        "top": [3904, 3904], "bottom": [3998, 3998]}],
            "clefs": [
                {"measure": 21, "staffInPart": 1, "y": 3943.5, "x": 290},
                {"measure": 21, "staffInPart": 1, "y": 3943.5, "x": 900},
            ],
            "notes": [
                {"interId": 1, "staff": 10, "staffInPart": 1, "measure": 21, "chordX": 280.0},
                {"interId": 2, "staff": 10, "staffInPart": 1, "measure": 21, "chordX": 503.0},
                {"interId": 3, "staff": 10, "staffInPart": 1, "measure": 21, "chordX": 700.0},
                {"interId": 4, "staff": 10, "staffInPart": 1, "measure": 21, "chordX": 1000.0},
            ],
        }

    def test_uncertain_clef_skips_notes_until_next_known_clef(self):
        data = self._data()
        items = [candidate(measure=21, staff=10, staffInPart=1, kind="bass",
                           score=0.611, x=446.0, y=3967.5)]
        self.assertEqual(suppress_uncertain_notes(data, items), 2)
        self.assertEqual([bool(note.get("skipLabel")) for note in data["notes"]],
                         [False, True, True, False])
        self.assertEqual(items[0]["skipped"], 2)
        self.assertIn("skipped=2", warnings(items)[0])

    def test_confident_clef_does_not_skip_notes(self):
        data = self._data()
        items = [candidate(measure=21, staff=10, staffInPart=1, kind="bass",
                           score=0.8, x=446.0, y=3943.5)]
        self.assertEqual(suppress_uncertain_notes(data, items), 0)
        self.assertFalse(any(note.get("skipLabel") for note in data["notes"]))
        self.assertNotIn("skipped", items[0])

    def test_task_inline_clef_candidate_skips_following_notes(self):
        # 任务 3267a905a63c4771aefcee0403251e60：x=1690 的低置信候选应跳过
        # x=1722..2175 的 12 个音，直到下一个已知谱号 x=2303 之前。
        xs = [1722.0, 1758.0, 1795.0, 1868.0, 1905.0, 1941.0, 1978.0,
              2014.0, 2050.0, 2087.0, 2131.0, 2175.0]
        data = {
            "interline": 18,
            "staves": [{"id": 8, "system": 4, "left": 153, "right": 2329,
                        "top": [2584, 2584], "bottom": [2655, 2655]}],
            "clefs": [{"measure": 8, "staffInPart": 1, "x": 2303.0,
                       "y": 2610.5, "w": 38}],
            "notes": [{"interId": 0, "staff": 8, "staffInPart": 1, "measure": 8,
                       "chordX": 1675.0}]
                     + [{"interId": i + 1, "staff": 8, "staffInPart": 1, "measure": 8,
                         "chordX": value} for i, value in enumerate(xs)],
        }
        items = [candidate(measure=8, staff=8, staffInPart=1, kind="treble",
                           score=0.694, x=1690.0, y=2627.0, w=36.0, h=94.0)]
        self.assertEqual(suppress_uncertain_notes(data, items), 12)
        self.assertFalse(data["notes"][0].get("skipLabel"))
        self.assertTrue(all(note.get("skipLabel") for note in data["notes"][1:]))
        self.assertEqual(items[0]["skipped"], 12)
        self.assertIn("skipped=12", warnings(items)[0])


class PolicyTests(unittest.TestCase):
    def test_score_above_threshold_is_accepted(self):
        self.assertTrue(is_accepted(candidate(score=AUTO_ACCEPT_SCORE + 0.01)))

    def test_score_below_threshold_is_not_accepted(self):
        self.assertFalse(is_accepted(candidate(score=AUTO_ACCEPT_SCORE - 0.01)))

    def test_model_confirmation_overrides_low_score(self):
        self.assertTrue(is_accepted(candidate(score=0.61, confirmed=True, confidence=0.95)))

    def test_force_review_is_never_auto_accepted(self):
        self.assertFalse(is_accepted(candidate(score=0.99, force_review=True)))

    def test_accepted_and_pending_candidates_are_split(self):
        items = [candidate(), candidate(score=0.65), candidate(x=1595.0)]
        self.assertEqual(len(accepted_candidates(items)), 2)
        self.assertEqual(len(pending_candidates(items)), 1)

    def test_low_confidence_candidate_is_pending(self):
        items = [candidate(score=0.61)]
        self.assertEqual(accepted_candidates(items), [])
        self.assertEqual(len(pending_candidates(items)), 1)

    def test_apply_candidate_policy_sets_explicit_active_flags(self):
        items = [candidate(), candidate(score=0.65)]
        apply_candidate_policy(items)
        self.assertEqual([item["active"] for item in items], [True, False])

    def test_warnings_split_corrected_and_missing(self):
        items = [candidate(score=0.80), candidate(measure=18, score=0.65)]
        result = warnings(items)
        self.assertTrue(result[0].startswith(CORRECTED_PREFIX))
        self.assertIn("measure=14;staff=1;kind=treble", result[0])
        self.assertTrue(result[1].startswith(PREFIX))
        self.assertIn("measure=18", result[1])

    def test_describe_points_at_measure_and_staff(self):
        message = describe([candidate(score=0.62)])
        self.assertIn("第14小节第2谱表", message)
        self.assertIn("高音谱号", message)
        self.assertIn("暂不生成简谱", message)

    def test_describe_without_candidates_is_actionable(self):
        self.assertIn("证据不足", describe([]))

class ScanClientTests(unittest.TestCase):
    def test_scan_closes_page_client(self):
        client = Mock()
        with patch("clef.scan.available", return_value=True), \
             patch("clef.scan._match", return_value=[candidate()]), \
             patch("clef.scan._settings", return_value=("http://localhost", "key", "model", "session")), \
             patch("clef.scan._client", return_value=client) as factory, \
             patch("clef.scan.confirm", return_value=[candidate(confirmed=True)]) as confirm_call:
            result = scan({}, Image.new("L", (100, 100)), confirm_candidates=True)
        factory.assert_called_once()
        client.close.assert_called_once()
        confirm_call.assert_called_once()
        self.assertTrue(result[0]["confirmed"])

    def test_scan_keeps_visual_candidates_when_sdk_missing(self):
        with patch("clef.scan.available", return_value=True), \
             patch("clef.scan._match", return_value=[candidate()]), \
             patch("clef.scan._settings", return_value=("http://localhost", "key", "model", "session")), \
             patch("clef.scan._client", side_effect=RuntimeError("requires openai")):
            result = scan({}, Image.new("L", (100, 100)), confirm_candidates=True)
        self.assertEqual(result, [candidate()])
        self.assertFalse(result[0]["confirmed"])


if __name__ == "__main__":
    unittest.main()
