"""独立字体谱号检测器的对账、合并和复核测试。"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef.font_detector import compare_with_engine, merge_candidates
from clef.gate import is_accepted


def data():
    return {
        "interline": 18,
        "staves": [{"id": 1, "system": 1, "left": 100, "right": 1000, "top": [100, 100], "bottom": [171, 171]}],
        "clefs": [{"staffInPart": 0, "shape": "BASS F_CLEF", "grade": 0.8, "x": 110.0, "y": 135.5, "w": 50, "h": 65}],
        "notes": [{"staff": 1, "staffInPart": 0, "measure": 1, "chordX": 500.0}],
    }


def detection(x, kind, score=0.7):
    return {"staff": 1, "staffInPart": 0, "system": 1, "x": x, "y": 135.5, "w": 36, "h": 94,
            "kind": kind, "score": score, "scale": 0.7, "source": "font"}


class FontDetectorTests(unittest.TestCase):
    def test_known_clef_is_matched_without_conflict(self):
        result = compare_with_engine(data(), [detection(110.5, "bass")])
        self.assertEqual(result["missingCandidates"], [])
        self.assertEqual(result["conflicts"], [])

    def test_missing_clef_becomes_candidate(self):
        result = compare_with_engine(data(), [detection(400.0, "treble", 0.68)])
        self.assertEqual(len(result["missingCandidates"]), 1)
        self.assertEqual(result["missingCandidates"][0]["measure"], 1)
        self.assertEqual(result["missingCandidates"][0]["kind"], "treble")

    def test_known_clef_kind_conflict_becomes_force_review_candidate(self):
        result = compare_with_engine(data(), [detection(112.0, "treble", 0.8)])
        self.assertEqual(len(result["conflicts"]), 1)
        self.assertEqual(result["conflicts"][0]["code"], "clef_conflict")
        self.assertTrue(result["conflictCandidates"][0]["force_review"])

    def test_courtesy_detection_without_following_notes_is_ignored(self):
        result = compare_with_engine(data(), [detection(950.0, "bass", 0.72)])
        self.assertEqual(result["missingCandidates"], [])
        self.assertEqual(result["conflicts"], [])

    def test_merge_keeps_higher_score_and_force_review(self):
        existing = [{"staff": 1, "x": 400.0, "kind": "treble", "score": 0.663, "measure": 1}]
        extra = [{"staff": 1, "x": 401.0, "kind": "treble", "score": 0.687, "measure": 1, "source": "font"},
                 {"staff": 1, "x": 700.0, "kind": "bass", "score": 0.72, "measure": 2, "force_review": True}]
        merged = merge_candidates(existing, extra, 18.0)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["score"], 0.687)
        self.assertTrue(merged[1]["force_review"])

    def test_merge_keeps_supersedes_when_font_detection_wins(self):
        supersedes = [{"reason": "clef-glyph-misread", "chordId": 10070,
                       "interIds": [6290, 6318, 6406],
                       "headGrades": [0.322, 0.18, 0.174],
                       "coverage": [1.0, 0.952, 1.0]}]
        existing = [{"staff": 1, "x": 400.0, "kind": "treble", "score": 0.769,
                     "measure": 1, "supersedes": supersedes}]
        extra = [detection(401.0, "treble", 0.88)]
        merged = merge_candidates(existing, extra, 18.0)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["score"], 0.88)
        self.assertEqual(merged[0]["source"], "font")
        self.assertEqual(merged[0]["supersedes"], supersedes)

    def test_merge_keeps_confirmation_when_font_detection_wins(self):
        # Kaibutsu 第 1 页回归：模板候选 0.654 已被模型 0.99 确认，字体候选 0.684 接管时不能丢 confirmed。
        existing = [{"staff": 1, "x": 1400.0, "kind": "treble", "score": 0.654, "measure": 10,
                     "confirmed": True, "confidence": 0.99, "model": "vision-model"}]
        extra = [detection(1399.0, "treble", 0.684)]
        merged = merge_candidates(existing, extra, 18.0)
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0]["source"], merged[0]["score"]), ("font", 0.684))
        self.assertTrue(merged[0]["confirmed"])
        self.assertEqual((merged[0]["confidence"], merged[0]["model"]), (0.99, "vision-model"))
        self.assertTrue(is_accepted(merged[0]))

    def test_force_review_candidate_is_not_auto_accepted(self):
        self.assertFalse(is_accepted({"score": 0.9, "confirmed": False, "force_review": True}))


if __name__ == "__main__":
    unittest.main()
