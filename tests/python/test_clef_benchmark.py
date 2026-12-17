"""谱号基准评估脚本的指标测试。"""
from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "evaluation"))
import clef_benchmark


def page():
    return {
        "id": "p1",
        "interline": 18,
        "fontFamily": "Bravura",
        "clefs": [
            {"staff": 8, "x": 1690.0, "kind": "treble", "size": "small", "role": "inline"},
            {"staff": 8, "x": 2303.0, "kind": "bass", "size": "small", "courtesy": True},
            {"staff": 4, "x": 603.0, "kind": "treble", "size": "small", "role": "inline"},
        ],
        "notes": [{"interId": 1, "step": "E", "alter": 0, "octave": 4}],
    }


def predictions():
    return [
        {"staff": 8, "x": 1690.0, "kind": "treble", "size": "small", "courtesy": False},
        {"staff": 8, "x": 2303.0, "kind": "treble", "size": "small", "courtesy": True},
        {"staff": 4, "x": 603.0, "kind": "treble", "size": "small", "courtesy": False},
        {"staff": 4, "x": 800.0, "kind": "bass", "size": "small", "courtesy": False},
    ]


class BenchmarkMetricTests(unittest.TestCase):
    def test_matched_kind_and_false_positive_metrics(self):
        result = clef_benchmark.evaluate_page(page(), predictions(), "pass", {1: {"step": "E", "alter": 0, "octave": 4}})
        self.assertEqual(result["expectedClefs"], 3)
        self.assertEqual(result["matched"], 3)
        self.assertEqual(result["kindCorrect"], 2)
        self.assertEqual(result["falsePositives"], 1)
        self.assertEqual(result["pitchCorrect"], 1)
        self.assertTrue(result["silentClefError"])
        self.assertEqual(result["categories"]["inline"]["expected"], 2)
        self.assertEqual(result["categories"]["courtesy"]["expected"], 1)

    def test_aggregate_rates(self):
        result = clef_benchmark.evaluate_page(page(), predictions(), "pass", {})
        summary = clef_benchmark.aggregate([result])
        self.assertEqual(summary["recall"], 1.0)
        self.assertEqual(summary["precision"], 0.75)
        self.assertEqual(summary["kindAccuracy"], 2 / 3)
        self.assertEqual(summary["silentErrorRate"], 1.0)
        self.assertEqual(summary["needsReviewRate"], 0.0)

    def test_missing_clef_on_review_page_is_not_silent(self):
        result = clef_benchmark.evaluate_page(page(), predictions()[:2], "needs_review", {})
        self.assertEqual(result["missing"], 1)
        self.assertFalse(result["silentClefError"])
        summary = clef_benchmark.aggregate([result])
        self.assertEqual(summary["needsReviewRate"], 1.0)
        self.assertEqual(summary["silentErrorRate"], 0.0)

    def test_annotation_loader_requires_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text(json.dumps({"pages": []}), encoding="utf-8")
            with self.assertRaises(ValueError):
                clef_benchmark.load_annotation(path)


if __name__ == "__main__":
    unittest.main()
