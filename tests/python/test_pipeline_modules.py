"""流水线入口拆分后的导入、参数与分派错误行为测试。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))

import pipeline
from operations.common import PipelineError, error_code


class ParserTests(unittest.TestCase):
    def test_recognize_defaults_preserved(self):
        parser = pipeline.build_parser()
        args = parser.parse_args(["recognize", "--root", str(ROOT), "--job", "job", "--extension", ".pdf"])
        self.assertEqual(args.operation, "recognize")
        self.assertEqual(args.root, ROOT)
        self.assertEqual(args.job, Path("job"))
        self.assertEqual(args.extension, ".pdf")
        self.assertEqual(args.preprocess, "none")
        self.assertEqual(args.engine, "audiveris")
        self.assertEqual(args.music_family, "auto")
        for name in ("version", "labels", "timeline", "output", "style", "font",
                     "audiveris_root", "adapter_classes", "raw", "removed"):
            self.assertIsNone(getattr(args, name), name)

    def test_all_operations_and_optional_arguments_parse(self):
        parser = pipeline.build_parser()
        for operation in ("recognize", "render", "recompute"):
            args = parser.parse_args([operation, "--root", "root", "--job", "job"])
            self.assertEqual(args.operation, operation)
        args = parser.parse_args([
            "recompute", "--root", "root", "--job", "job", "--extension", ".jpg",
            "--version", "3", "--timeline", "timeline.json", "--output", "out.json",
            "--style", "style.json", "--font", "font.otf", "--preprocess", "adaptive",
            "--engine", "audiveris", "--music-family", "leland",
            "--audiveris-root", "audiveris", "--adapter-classes", "classes",
            "--raw", "raw", "--removed", "removed.json", "--labels", "labels.json",
        ])
        self.assertEqual(args.extension, ".jpg")
        self.assertEqual(args.version, 3)
        self.assertEqual(args.preprocess, "adaptive")
        self.assertEqual(args.music_family, "leland")
        self.assertEqual(args.timeline, Path("timeline.json"))
        self.assertEqual(args.output, Path("out.json"))
        self.assertEqual(args.removed, Path("removed.json"))


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.job = Path(self.temp.name) / "job"
        self.job.mkdir()

    def dispatch(self, argv) -> PipelineError:
        args = pipeline.build_parser().parse_args(argv)
        with self.assertRaises(Exception) as caught:
            pipeline.dispatch(args)
        return cast(PipelineError, caught.exception)

    def error(self):
        return json.loads((self.job / "error.json").read_text(encoding="utf-8"))

    def test_dispatch_requires_extension_for_recognize(self):
        (self.job / "error.json").write_text('{"code":"stale"}', encoding="utf-8")
        error = self.dispatch(["recognize", "--root", str(ROOT), "--job", str(self.job)])
        self.assertIsInstance(error, PipelineError)
        self.assertEqual(error.code, "invalid-recognize-request")
        self.assertEqual(str(error), "--extension is required for recognize")
        self.assertEqual(self.error(), {"code": "invalid-recognize-request",
                                        "message": "--extension is required for recognize"})

    def test_dispatch_requires_extension_for_render(self):
        error = self.dispatch(["render", "--root", str(ROOT), "--job", str(self.job)])
        self.assertEqual(error.code, "invalid-render-request")
        self.assertEqual(str(error), "--extension is required for render")

    def test_dispatch_validates_render_request_fields(self):
        error = self.dispatch(["render", "--root", str(ROOT), "--job", str(self.job),
                               "--extension", ".pdf"])
        self.assertEqual(error.code, "invalid-render-request")
        self.assertEqual(str(error), "Version, labels and font are required")

    def test_dispatch_validates_recompute_request_fields(self):
        error = self.dispatch(["recompute", "--root", str(ROOT), "--job", str(self.job)])
        self.assertEqual(error.code, "invalid-recompute-request")
        self.assertEqual(str(error), "Version, timeline and output are required")
        self.assertEqual(self.error()["code"], "invalid-recompute-request")


class CompatibilityTests(unittest.TestCase):
    def test_pipeline_import_does_not_require_cli_arguments(self):
        result = subprocess.run([
            sys.executable, "-c",
            "import sys; sys.path.insert(0, 'scripts/runtime'); import pipeline; print(pipeline.build_parser.__name__)",
        ], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "build_parser")

    def test_pipeline_reexports_legacy_helpers(self):
        self.assertIs(pipeline.PipelineError, PipelineError)
        self.assertEqual(pipeline.PipelineError("code", "message").code, "code")
        self.assertTrue(callable(pipeline.validate))
        self.assertTrue(callable(pipeline.run))
        self.assertTrue(callable(pipeline.rebuild_engine_musicxml))

    def test_error_code_mapping(self):
        self.assertEqual(error_code(PipelineError("custom", "message")), "custom")
        self.assertEqual(error_code(ValueError("bad input")), "invalid-source")
        self.assertEqual(error_code(RuntimeError("tool crashed")), "tool-failed")


if __name__ == "__main__":
    unittest.main()
