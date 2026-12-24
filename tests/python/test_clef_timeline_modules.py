"""clef.timeline 拆分后公共入口重导出与模块边界测试。"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "scripts" / "runtime"
sys.path.insert(0, str(RUNTIME))

import clef.timeline
import clef.timeline_evidence
import clef.timeline_model


class ClefTimelineSplitTests(unittest.TestCase):
    def test_facade_keeps_public_api(self):
        for name in (
            "CLEF_TIMELINE_SCHEMA_VERSION",
            "CLEF_RULE_VERSION",
            "build_engine_clef_timeline",
            "build_clef_timeline",
            "effective_clef",
            "validate_timeline",
            "normalize_timeline",
        ):
            self.assertTrue(hasattr(clef.timeline, name), name)

    def test_facade_reexports_split_module_objects(self):
        self.assertIs(clef.timeline.CLEF_TIMELINE_SCHEMA_VERSION, clef.timeline_model.CLEF_TIMELINE_SCHEMA_VERSION)
        self.assertIs(clef.timeline.CLEF_RULE_VERSION, clef.timeline_model.CLEF_RULE_VERSION)
        self.assertIs(clef.timeline.normalize_timeline, clef.timeline_model.normalize_timeline)
        self.assertIs(clef.timeline.validate_timeline, clef.timeline_model.validate_timeline)
        self.assertIs(clef.timeline.effective_clef, clef.timeline_model.effective_clef)
        self.assertIs(clef.timeline.build_engine_clef_timeline, clef.timeline_evidence.build_engine_clef_timeline)
        self.assertIs(clef.timeline.build_clef_timeline, clef.timeline_evidence.build_clef_timeline)

    def test_split_modules_do_not_import_facade(self):
        for name in ("timeline_model.py", "timeline_evidence.py"):
            source = (RUNTIME / "clef" / name).read_text(encoding="utf-8")
            self.assertNotIn("from clef.timeline import", source, name)
            self.assertNotIn("import clef.timeline\n", source, name)

    def test_runtime_modules_import_without_cycles(self):
        result = subprocess.run([
            sys.executable, "-c",
            "import sys; sys.path.insert(0, 'scripts/runtime'); "
            "import clef.artifacts, clef.gate, clef.manual, clef.pitch_resolver, clef.timeline, "
            "clef.timeline_model, clef.timeline_evidence, pipeline; print('ok')",
        ], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
