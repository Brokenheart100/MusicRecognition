"""谱号预测适配器和对比运行器测试。"""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "evaluation"))
import clef_adapters
import clef_compare


def engine_data():
    return {
        "interline": 18,
        "staves": [{"id": 1, "system": 1, "left": 100, "right": 900, "top": [100, 100], "bottom": [171, 171]}],
        "clefs": [{"staffInPart": 0, "shape": "BASS F_CLEF", "grade": 0.8, "x": 115.0, "y": 135.5,
                   "w": 50, "h": 65}],
        "notes": [{"interId": 1, "staff": 1, "staffInPart": 0, "measure": 1, "chordX": 500.0,
                   "step": "A", "alter": 0, "octave": 4, "writtenOctave": 4, "voice": 1,
                   "xmlX": 100, "xmlMeasure": "1", "part": 1}],
    }


def product_data():
    data = engine_data()
    data["clefTimeline"] = {
        "schemaVersion": 1,
        "staves": [{
            "system": 1, "staff": 1, "staffInPart": 0,
            "events": [{
                "x": 115.0, "kind": "treble", "size": "normal",
                "courtesy": False, "active": True,
                "source": "visual", "confidence": 0.9,
            }],
        }],
    }
    data["clefReview"] = {"status": "needs_review"}
    return data


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.task = Path(self.temp.name)
        self.raw = self.task / "raw"
        self.raw.mkdir()

    def test_audiveris_adapter_reads_engine_clefs(self):
        (self.raw / "engine-notes-1.json").write_text(json.dumps(engine_data()), encoding="utf-8")
        page = {"id": "p1", "taskDir": str(self.task), "interline": 18, "clef": [], "clefs": []}
        events, status, notes, meta = clef_adapters.predict_page(page, "audiveris")
        self.assertEqual(status, "pass")
        self.assertEqual([event["kind"] for event in events], ["bass"])
        self.assertEqual(meta["name"], "audiveris")

    def test_external_adapter_and_comparison(self):
        external = self.task / "external.json"
        external.write_text(json.dumps({"events": [{"staff": 1, "x": 115.0, "kind": "bass"}],
                                         "status": "pass", "meta": {"name": "demo", "version": "1"}}), encoding="utf-8")
        page = {
            "id": "p1", "taskDir": str(self.task), "interline": 18, "fontFamily": "Bravura",
            "reviewed": True,
            "clefs": [{"staff": 1, "x": 115.0, "kind": "bass"}], "notes": [],
            "externalPredictions": {"demo": str(external)},
        }
        events, status, notes, meta = clef_adapters.predict_page(page, "external:demo")
        self.assertEqual(status, "pass")
        self.assertEqual(meta["name"], "demo")
        report = clef_compare.compare_pages([page], ["external:demo"])
        self.assertEqual(report["adapters"][0]["aggregate"]["recall"], 1.0)
        self.assertEqual(report["adapters"][0]["meta"]["version"], "1")

    def test_font_detector_adapter_builds_events(self):
        (self.raw / "notes-1.json").write_text(json.dumps(engine_data()), encoding="utf-8")
        page = {"id": "p1", "taskDir": str(self.task), "interline": 18}
        detection = {"staff": 1, "staffInPart": 0, "system": 1, "x": 115.0,
                     "kind": "bass", "size": "normal", "score": 0.8}
        with patch.object(clef_adapters, "detect_clefs", return_value=[detection]):
            events, status, notes, meta = clef_adapters.predict_page(page, "font-detector")
        self.assertEqual(status, "pass")
        self.assertEqual(events[0]["kind"], "bass")
        self.assertFalse(events[0]["courtesy"])
        self.assertTrue(events[0]["active"])
        self.assertEqual(events[0]["confidence"], 0.8)
        self.assertEqual(meta["name"], "font-detector")

    def test_font_detector_maps_courtesy_and_confidence(self):
        (self.raw / "notes-1.json").write_text(json.dumps(engine_data()), encoding="utf-8")
        page = {"id": "p1", "taskDir": str(self.task), "interline": 18}
        detections = [
            {"staff": 1, "staffInPart": 0, "system": 1, "x": 115.0, "kind": "treble",
             "size": "normal", "score": 0.8},
            {"staff": 1, "staffInPart": 0, "system": 1, "x": 700.0, "kind": "bass",
             "size": "small", "score": 0.66},
        ]
        with patch.object(clef_adapters, "detect_clefs", return_value=detections):
            events, status, notes, meta = clef_adapters.predict_page(page, "font-detector")
        self.assertFalse(events[0]["courtesy"])
        self.assertTrue(events[0]["active"])
        self.assertEqual(events[0]["confidence"], 0.8)
        self.assertTrue(events[1]["courtesy"])
        self.assertFalse(events[1]["active"])
        self.assertEqual(events[1]["confidence"], 0.66)

    def test_product_adapter_uses_timeline_and_review_without_engine_fallback(self):
        (self.raw / "notes-1.json").write_text(json.dumps(product_data()), encoding="utf-8")
        page = {"id": "p1", "taskDir": str(self.task), "interline": 18, "reviewed": True,
                "clefs": [{"staff": 1, "x": 115.0, "kind": "treble"}]}
        events, status, notes, meta = clef_adapters.predict_page(page, "product")
        self.assertEqual(status, "needs_review")
        self.assertEqual([event["kind"] for event in events], ["treble"])
        self.assertEqual(events[0]["source"], "visual")
        self.assertEqual(notes[1]["step"], "A")
        self.assertEqual(meta["name"], "product")

    def test_product_adapter_does_not_fall_back_for_empty_timeline(self):
        data = engine_data()
        data["clefTimeline"] = {"schemaVersion": 1, "staves": []}
        data["clefReview"] = {"status": "pass"}
        (self.raw / "notes-1.json").write_text(json.dumps(data), encoding="utf-8")
        page = {"id": "p1", "taskDir": str(self.task), "interline": 18, "reviewed": True,
                "clefs": [{"staff": 1, "x": 115.0, "kind": "bass"}]}
        events, status, notes, meta = clef_adapters.predict_page(page, "product")
        self.assertEqual(events, [])
        self.assertEqual(status, "pass")
        self.assertEqual(meta["name"], "product")

    def test_external_predictions_accept_object_and_directory_path(self):
        directory = self.task / "external"
        directory.mkdir()
        (directory / "p1.json").write_text(json.dumps({
            "events": [{"staff": 1, "x": 115.0, "kind": "bass"}],
            "status": "pass", "meta": {"version": "dir-1"},
        }), encoding="utf-8")
        page = {
            "id": "p1", "taskDir": str(self.task), "interline": 18, "reviewed": True,
            "clefs": [{"staff": 1, "x": 115.0, "kind": "bass"}],
            "externalPredictions": {
                "inline": {"events": [{"staff": 1, "x": 115.0, "kind": "bass"}],
                           "status": "pass", "meta": {"version": "obj-1"}},
                "dir": str(directory),
            },
        }
        events, status, notes, meta = clef_adapters.predict_page(page, "external:inline")
        self.assertEqual(meta, {"version": "obj-1", "name": "inline"})
        self.assertEqual(events[0]["kind"], "bass")
        events, status, notes, meta = clef_adapters.predict_page(page, "external:dir")
        self.assertEqual(meta, {"version": "dir-1", "name": "dir"})
        self.assertEqual(len(events), 1)

    def test_external_predictions_malformed_inputs_raise_clear_errors(self):
        page = {"id": "p1", "taskDir": str(self.task), "interline": 18, "clefs": []}
        with self.assertRaises(KeyError) as ctx:
            clef_adapters.predict_page(page, "external:missing")
        self.assertIn("missing external predictions", str(ctx.exception))
        bad_json = self.task / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        page["externalPredictions"] = {"badjson": str(bad_json)}
        with self.assertRaises(ValueError) as ctx:
            clef_adapters.predict_page(page, "external:badjson")
        self.assertIn("invalid JSON", str(ctx.exception))
        page["externalPredictions"] = {"nonobject": []}
        with self.assertRaises(ValueError) as ctx:
            clef_adapters.predict_page(page, "external:nonobject")
        self.assertIn("must be an object or path", str(ctx.exception))
        page["externalPredictions"] = {"badevents": {"events": "not-a-list"}}
        with self.assertRaises(ValueError) as ctx:
            clef_adapters.predict_page(page, "external:badevents")
        self.assertIn("events list", str(ctx.exception))
        page["externalPredictions"] = {"missingfile": str(self.task / "missing.json")}
        with self.assertRaises(FileNotFoundError):
            clef_adapters.predict_page(page, "external:missingfile")

    def test_compare_pages_multi_page_and_error_isolation(self):
        pages = []
        for page_id, x in (("p1", 115.0), ("p2", 250.0)):
            pages.append({
                "id": page_id, "taskDir": str(self.task), "interline": 18, "fontFamily": "Bravura",
                "reviewed": True,
                "clefs": [{"staff": 1, "x": x, "kind": "bass"}], "notes": [],
                "externalPredictions": {"demo": {"events": [{"staff": 1, "x": x, "kind": "bass"}]}},
            })
        report = clef_compare.compare_pages(pages, ["external:demo"])
        adapter = report["adapters"][0]
        self.assertEqual(adapter["aggregate"]["pages"], 2)
        self.assertEqual(adapter["aggregate"]["expectedClefs"], 2)
        self.assertEqual(adapter["aggregate"]["recall"], 1.0)
        self.assertEqual(len(adapter["pages"]), 2)
        self.assertEqual(adapter["errors"], [])
        broken_pages = [dict(pages[0]), dict(pages[1], id="p3", externalPredictions={})]
        report = clef_compare.compare_pages(broken_pages, ["external:demo"])
        adapter = report["adapters"][0]
        self.assertEqual(adapter["aggregate"]["pages"], 1)
        self.assertEqual([item["id"] for item in adapter["pages"]], ["p1"])
        self.assertEqual(adapter["errors"][0]["id"], "p3")
        self.assertIn("missing external predictions", adapter["errors"][0]["error"])

    def test_compare_pages_rejects_unreviewed_pages(self):
        page = {"id": "draft", "taskDir": str(self.task), "interline": 18,
                "reviewed": False, "clefs": [],
                "externalPredictions": {"demo": {"events": []}}}
        with self.assertRaises(ValueError) as ctx:
            clef_compare.compare_pages([page], ["external:demo"])
        self.assertIn("reviewed=true", str(ctx.exception))
        self.assertIn("draft", str(ctx.exception))
        missing = {key: value for key, value in page.items() if key != "reviewed"}
        with self.assertRaises(ValueError):
            clef_compare.compare_pages([missing], ["external:demo"])

    def test_compare_cli_rejects_unreviewed_annotation_file(self):
        path = self.task / "draft.json"
        path.write_text(json.dumps({
            "schemaVersion": 1,
            "pages": [{"id": "draft", "reviewed": False, "clefs": []}],
        }), encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            clef_compare.main(["--annotations", str(path), "--adapters", "external:demo"])
        self.assertIn("draft", str(ctx.exception))
        self.assertIn("reviewed=true", str(ctx.exception))

    def test_unknown_adapter_is_rejected(self):
        with self.assertRaises(ValueError):
            clef_adapters.predict_page({"taskDir": str(self.task)}, "unknown")


if __name__ == "__main__":
    unittest.main()
