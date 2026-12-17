"""谱号注解预填和本地复核页测试。"""
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "evaluation"))
from clef_annotate import build_page, render_html


def timeline_data():
    return {
        "interline": 18,
        "staves": [{"id": 1, "system": 1, "left": 100, "right": 900, "top": [100, 100], "bottom": [171, 171]}],
        "clefTimeline": {"staves": [{"system": 1, "staff": 1, "staffInPart": 0, "events": [
            {"x": 115.0, "kind": "treble", "size": "normal", "courtesy": False, "active": True,
             "source": "engine", "confidence": 0.8, "bbox": [90, 81, 50, 121]},
            {"x": 900.0, "kind": "bass", "size": "small", "courtesy": True, "active": False,
             "source": "visual", "confidence": 0.6, "bbox": [880, 100, 40, 45]},
        ]}]},
    }


class AnnotationToolTests(unittest.TestCase):
    def test_build_page_assigns_roles_and_y(self):
        page = build_page(timeline_data(), Path("task-1"), "Bravura")
        self.assertEqual(page["id"], "task-1")
        self.assertEqual(page["fontFamily"], "Bravura")
        self.assertFalse(page["reviewed"])
        self.assertEqual([event["role"] for event in page["clefs"]], ["system_start", "courtesy"])
        self.assertEqual(page["clefs"][0]["y"], 141.5)
        self.assertEqual(page["clefs"][1]["provenance"], "visual")
        self.assertEqual(page["notes"], [])

    def test_build_page_falls_back_to_engine_timeline(self):
        data = {
            "interline": 18,
            "staves": [{"id": 1, "system": 1, "left": 100, "right": 900, "top": [100, 100], "bottom": [171, 171]}],
            "clefs": [{"staffInPart": 0, "shape": "BASS F_CLEF", "grade": 0.8, "x": 115.0, "y": 135.5,
                       "w": 50, "h": 65}],
            "notes": [{"staff": 1, "staffInPart": 0, "chordX": 500.0}],
        }
        page = build_page(data, Path("task-2"), "unknown")
        self.assertEqual(len(page["clefs"]), 1)
        self.assertEqual(page["clefs"][0]["kind"], "bass")
        self.assertEqual(page["clefs"][0]["role"], "system_start")

    def test_render_html_embeds_crop_and_json(self):
        with tempfile.TemporaryDirectory() as directory:
            task_dir = Path(directory)
            (task_dir / "raw").mkdir()
            Image.new("L", (240, 220), 255).save(task_dir / "raw" / "recognition.png")
            page = build_page(timeline_data(), task_dir, "Bravura")
            output = render_html(page, task_dir)
        self.assertIn("data:image/png;base64,", output)
        self.assertIn("clef-annotation.json", output)
        self.assertIn("谱号注解复核", output)
        self.assertIn("system_start", output)


if __name__ == "__main__":
    unittest.main()
