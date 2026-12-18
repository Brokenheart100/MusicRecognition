"""谱号基准评估脚本的指标测试。"""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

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

    def test_evaluate_annotation_requires_reviewed_pages(self):
        draft = dict(page(), id="draft", reviewed=False)
        with self.assertRaises(ValueError) as ctx:
            clef_benchmark.evaluate_annotation([dict(page(), reviewed=True), draft], "product")
        self.assertIn("reviewed=true", str(ctx.exception))
        self.assertIn("draft", str(ctx.exception))
        missing = {key: value for key, value in page().items() if key != "reviewed"}
        with self.assertRaises(ValueError):
            clef_benchmark.evaluate_annotation([missing], "product")
        with self.assertRaises(ValueError):
            clef_benchmark.evaluate_annotation([dict(page(), reviewed="true")], "product")
        result = clef_benchmark.evaluate_page(page(), predictions(), "pass", {})
        self.assertEqual(result["matched"], 3)

    def test_evaluate_annotation_multi_page_with_reviewed_pages(self):
        first = dict(page(), id="p1", reviewed=True, notes=[])
        second = dict(page(), id="p2", reviewed=True, notes=[])
        second["clefs"] = [
            {"staff": 4, "x": 603.0, "kind": "treble", "role": "inline"},
            {"staff": 4, "x": 900.0, "kind": "bass", "role": "inline"},
        ]
        first_events = [
            {"staff": 8, "x": 1690.0, "kind": "treble"},
            {"staff": 8, "x": 2303.0, "kind": "bass"},
            {"staff": 4, "x": 603.0, "kind": "treble"},
        ]
        second_events = [
            {"staff": 4, "x": 603.0, "kind": "treble"},
            {"staff": 4, "x": 900.0, "kind": "treble"},
        ]
        with patch.object(clef_benchmark, "load_prediction", side_effect=[
            (first_events, "pass", {}),
            (second_events, "needs_review", {}),
        ]) as load:
            report = clef_benchmark.evaluate_annotation([first, second], "product")
        self.assertEqual(load.call_count, 2)
        self.assertEqual(report["mode"], "product")
        aggregate = report["aggregate"]
        self.assertEqual(aggregate["pages"], 2)
        self.assertEqual(aggregate["expectedClefs"], 5)
        self.assertEqual(aggregate["matched"], 5)
        self.assertEqual(aggregate["recall"], 1.0)
        self.assertEqual(aggregate["kindAccuracy"], 4 / 5)
        self.assertEqual(aggregate["needsReviewRate"], 0.5)
        self.assertEqual(aggregate["silentErrorRate"], 0.0)
        self.assertEqual([item["id"] for item in report["pages"]], ["p1", "p2"])

    def test_cli_rejects_unreviewed_annotation_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.json"
            path.write_text(json.dumps({
                "schemaVersion": 1,
                "pages": [dict(page(), id="draft", reviewed=False, clefs=[])],
            }), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                clef_benchmark.main(["--annotations", str(path), "--mode", "product"])
        self.assertIn("draft", str(ctx.exception))
        self.assertIn("reviewed=true", str(ctx.exception))

    def test_annotation_loader_requires_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text(json.dumps({"pages": []}), encoding="utf-8")
            with self.assertRaises(ValueError):
                clef_benchmark.load_annotation(path)


if __name__ == "__main__":
    unittest.main()
