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
        self.assertEqual(meta["name"], "font-detector")

    def test_unknown_adapter_is_rejected(self):
        with self.assertRaises(ValueError):
            clef_adapters.predict_page({"taskDir": str(self.task)}, "unknown")


if __name__ == "__main__":
    unittest.main()
