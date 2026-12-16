"""视觉补检漏认谱号的决策规则：能可靠修正就修，证据不足就拦。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef_scan import (AUTO_FIX_SCORE, CORRECTED_PREFIX, PREFIX, SCALES, _append_candidate,
    _has_notes_after, _near_known, _near_notehead, _next_system_has_clef, confirm, describe,
    fixable, override_spec, scan, should_correct, should_fail, templates, uncorrectable, warnings)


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
        self.assertTrue(fixable(kept[0]))
        self.assertFalse(should_fail(kept))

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
        self.assertFalse(should_fail(kept))

    def test_model_confirmation_can_correct_gray_candidate(self):
        def ask(_png):
            return {"present": True, "clef": "treble", "confidence": 0.95}
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertTrue(kept[0]["confirmed"])
        self.assertTrue(should_correct(kept))
        self.assertFalse(should_fail(kept))

    def test_model_rejection_keeps_candidate_and_blocks(self):
        def ask(_png):
            return {"present": False}
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertEqual(len(kept), 1)
        self.assertFalse(fixable(kept[0]))
        self.assertTrue(should_fail(kept))

    def test_wrong_kind_is_not_confirmed(self):
        def ask(_png):
            return {"present": True, "clef": "bass", "confidence": 0.95}
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertEqual(len(kept), 1)
        self.assertFalse(kept[0]["confirmed"])
        self.assertTrue(should_fail(kept))

    def test_model_failure_keeps_candidate_and_blocks(self):
        def ask(_png):
            raise TimeoutError("model timeout")
        kept = confirm([candidate(score=0.65, x=300, y=300)], self.data, self.image, ask)
        self.assertEqual(len(kept), 1)
        self.assertFalse(fixable(kept[0]))
        self.assertTrue(should_fail(kept))


class PolicyTests(unittest.TestCase):
    def test_score_above_threshold_is_fixable(self):
        self.assertTrue(fixable(candidate(score=AUTO_FIX_SCORE + 0.01)))

    def test_score_below_threshold_is_not_fixable(self):
        self.assertFalse(fixable(candidate(score=AUTO_FIX_SCORE - 0.01)))

    def test_model_confirmation_overrides_low_score(self):
        self.assertTrue(fixable(candidate(score=0.61, confirmed=True, confidence=0.95)))

    def test_all_fixable_pages_are_corrected_not_blocked(self):
        items = [candidate(), candidate(x=1595.0)]
        self.assertTrue(should_correct(items))
        self.assertFalse(should_fail(items))

    def test_mixed_candidates_block_the_page(self):
        items = [candidate(), candidate(score=0.65)]
        self.assertTrue(should_correct(items))
        self.assertTrue(should_fail(items))
        self.assertEqual(len(uncorrectable(items)), 1)

    def test_low_confidence_page_is_blocked(self):
        items = [candidate(score=0.61)]
        self.assertFalse(should_correct(items))
        self.assertTrue(should_fail(items))

    def test_override_spec_uses_audiveris_staff_id(self):
        items = [candidate(), candidate(x=1595.06)]
        self.assertEqual(override_spec(items), "8:603.0:treble;8:1595.1:treble")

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
        with patch("clef_scan.available", return_value=True), \
             patch("clef_scan._match", return_value=[candidate()]), \
             patch("clef_scan._settings", return_value=("http://localhost", "key", "model", "session")), \
             patch("clef_scan._client", return_value=client) as factory, \
             patch("clef_scan.confirm", return_value=[candidate(confirmed=True)]) as confirm_call:
            result = scan({}, Image.new("L", (100, 100)), confirm_candidates=True)
        factory.assert_called_once()
        client.close.assert_called_once()
        confirm_call.assert_called_once()
        self.assertTrue(result[0]["confirmed"])

    def test_scan_keeps_visual_candidates_when_sdk_missing(self):
        with patch("clef_scan.available", return_value=True), \
             patch("clef_scan._match", return_value=[candidate()]), \
             patch("clef_scan._settings", return_value=("http://localhost", "key", "model", "session")), \
             patch("clef_scan._client", side_effect=RuntimeError("requires openai")):
            result = scan({}, Image.new("L", (100, 100)), confirm_candidates=True)
        self.assertEqual(result, [candidate()])
        self.assertFalse(result[0]["confirmed"])


if __name__ == "__main__":
    unittest.main()
