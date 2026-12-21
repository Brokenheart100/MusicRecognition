"""音乐字体族选择：显式优先、PDF 线索、图像分类和低置信回落。"""
from pathlib import Path
from typing import cast
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from recognition import music_font
from recognition.music_font import (SUPPORTED_FAMILIES, TREBLE_CLEF_CODES, WHOLE_NOTE_CODES, choose_detected_family,
    choose_family, family_for_setting, normalize_setting, pdf_family_hint, resolve_font)


ROOT = Path(__file__).resolve().parents[2]
AUDIVERIS_ROOT = ROOT / ".tools" / "audiveris" / "Audiveris"


class SettingTests(unittest.TestCase):
    def test_normalizes_family_settings(self):
        self.assertEqual(normalize_setting(" LELAND "), "leland")
        self.assertEqual(family_for_setting("bravura"), "Bravura")
        self.assertEqual(family_for_setting("primus"), "Primus")
        self.assertIsNone(family_for_setting("auto"))

    def test_rejects_unknown_setting(self):
        with self.assertRaises(ValueError):
            normalize_setting("opus")

    def test_explicit_family_does_not_read_source(self):
        result = resolve_font("missing.pdf", None, None, "leland")
        self.assertEqual(result, {"family": "Leland", "requested": "leland", "source": "explicit"})
        primus = resolve_font("missing.pdf", None, None, "primus")
        self.assertEqual(primus, {"family": "Primus", "requested": "primus", "source": "explicit"})


class ConfidenceTests(unittest.TestCase):
    def test_requires_minimum_score(self):
        self.assertIsNone(choose_family({"Bravura": 0.61, "Leland": 0.40}))

    def test_requires_margin_over_runner_up(self):
        self.assertIsNone(choose_family({"Bravura": 0.80, "Leland": 0.78}))
        self.assertEqual(choose_family({"Bravura": 0.80, "Leland": 0.74}), "Bravura")

    def test_missing_scores_returns_none(self):
        self.assertIsNone(choose_family({}))

    def test_primus_must_win_clearly_and_does_not_change_existing_families(self):
        self.assertEqual(
            choose_detected_family({"Bravura": 0.62, "Leland": 0.5882, "Primus": 0.6036}),
            "Bravura",
        )
        self.assertEqual(
            choose_detected_family({"Bravura": 0.5858, "Leland": 0.6651, "Primus": 0.6137},
                                   minimum=music_font.TREBLE_CLEF_MIN_CONFIDENCE,
                                   margin=music_font.TREBLE_CLEF_MIN_MARGIN),
            "Leland",
        )
        self.assertEqual(
            choose_detected_family({"Bravura": 0.70, "Leland": 0.69, "Primus": 0.80}),
            "Primus",
        )
        self.assertIsNone(choose_detected_family({"Bravura": 0.70, "Leland": 0.69, "Primus": 0.72}))

    def test_low_confidence_whole_notes_need_treble_clef_confirmation(self):
        self.assertIsNone(choose_family({"Bravura": 0.7225, "Leland": 0.7166}))
        self.assertEqual(
            choose_family({"Bravura": 0.5858, "Leland": 0.6651},
                          minimum=music_font.TREBLE_CLEF_MIN_CONFIDENCE,
                          margin=music_font.TREBLE_CLEF_MIN_MARGIN),
            "Leland",
        )


class PdfHintTests(unittest.TestCase):
    def _write_pdf(self, path, base_fonts):
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject
        writer = PdfWriter()
        page = writer.add_blank_page(width=100, height=100)
        fonts = DictionaryObject()
        for index, name in enumerate(base_fonts):
            fonts[NameObject(f"/F{index}")] = DictionaryObject({
                NameObject("/BaseFont"): NameObject(f"/{name}"),
            })
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        with Path(path).open("wb") as stream:
            writer.write(stream)

    def test_embedded_font_name_is_a_hint(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.pdf"
            self._write_pdf(path, ["ABCDEF+Leland", "OpusStd"])
            self.assertEqual(pdf_family_hint(path), "Leland")
            primus = Path(directory) / "primus.pdf"
            self._write_pdf(primus, ["Primus"])
            self.assertEqual(pdf_family_hint(primus), "Primus")

    def test_conflicting_music_fonts_give_no_hint(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.pdf"
            self._write_pdf(path, ["Bravura", "Leland"])
            self.assertIsNone(pdf_family_hint(path))

    def test_pdf_hint_is_used_before_image_detection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.pdf"
            self._write_pdf(path, ["Bravura"])
            result = resolve_font(path, Path(directory) / "missing.png", None, "auto")
            self.assertEqual(result["family"], "Bravura")
            self.assertEqual(result["source"], "pdf")


class ImageClassificationTests(unittest.TestCase):
    def _page(self, fonts, family):
        image = Image.new("L", (900, 320), 255)
        draw = ImageDraw.Draw(image)
        interline = 16
        for staff in range(3):
            top = 30 + staff * 90
            for line in range(5):
                y = top + line * interline
                draw.line([(20, y), (880, y)], fill=0, width=1)
            for column in range(4):
                template = music_font._render_glyph(fonts[family], WHOLE_NOTE_CODES[family], interline * 4)
                x = 120 + column * 180
                ink = template < 128
                region = np.asarray(image.crop((x, top + interline, x + template.shape[1], top + interline + template.shape[0]))).copy()
                region[ink] = 0
                image.paste(Image.fromarray(region), (x, top + interline))
        return image

    def _clef_page(self, fonts, family):
        image = Image.new("L", (900, 220), 255)
        draw = ImageDraw.Draw(image)
        interline = 16
        for staff in range(2):
            top = 30 + staff * 90
            for line in range(5):
                y = top + line * interline
                draw.line([(20, y), (880, y)], fill=0, width=1)
            for column in range(2):
                template = music_font._render_glyph(fonts[family], TREBLE_CLEF_CODES[family], interline * 4)
                x = 120 + column * 360
                y = top - 10
                ink = template < 128
                region = np.asarray(image.crop((x, y, x + template.shape[1], y + template.shape[0]))).copy()
                region[ink] = 0
                image.paste(Image.fromarray(region), (x, y))
        return image

    def test_classifies_synthetic_staves_for_all_families(self):
        if music_font.cv2 is None or music_font.np is None:
            self.skipTest("OpenCV runtime unavailable")
        if not music_font.font_resource_path(AUDIVERIS_ROOT, "Bravura").exists():
            self.skipTest("Audiveris font resources unavailable")
        fonts = music_font.load_font_bytes(AUDIVERIS_ROOT)
        with tempfile.TemporaryDirectory() as directory:
            for expected in SUPPORTED_FAMILIES:
                path = Path(directory) / f"{expected}.png"
                self._page(fonts, expected).save(path)
                result = resolve_font(path, path, AUDIVERIS_ROOT, "auto")
                self.assertEqual(result["family"], expected, result)
                self.assertEqual(result["source"], "image")
                self.assertGreaterEqual(cast(dict[str, float], result["scores"])[expected], 0.8)

    def test_treble_clefs_decide_when_whole_notes_are_inconclusive(self):
        if music_font.cv2 is None or music_font.np is None:
            self.skipTest("OpenCV runtime unavailable")
        if not music_font.font_resource_path(AUDIVERIS_ROOT, "Bravura").exists():
            self.skipTest("Audiveris font resources unavailable")
        fonts = music_font.load_font_bytes(AUDIVERIS_ROOT)
        with tempfile.TemporaryDirectory() as directory:
            for expected in SUPPORTED_FAMILIES:
                path = Path(directory) / f"clefs-{expected}.png"
                self._clef_page(fonts, expected).save(path)
                result = resolve_font(path, path, AUDIVERIS_ROOT, "auto")
                self.assertEqual(result["family"], expected, result)
                self.assertEqual(result["source"], "image")
                self.assertEqual(result["basis"], "treble-clef")
                self.assertGreaterEqual(cast(dict[str, float], result["scores"])[expected], 0.7)

    def test_low_confidence_whole_notes_use_treble_clef_result(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "page.png"
            Image.new("L", (100, 100), 255).save(path)
            with mock.patch.object(music_font, "_font_scores",
                                   return_value={"Bravura": 0.7225, "Leland": 0.7166}), \
                 mock.patch.object(music_font, "_treble_clef_scores",
                                   return_value={"Bravura": 0.5858, "Leland": 0.6651}), \
                 mock.patch.object(music_font, "load_font_bytes", return_value={}):
                result = resolve_font(path, path, AUDIVERIS_ROOT, "auto")
        self.assertEqual(result["family"], "Leland")
        self.assertEqual(result["basis"], "treble-clef")

    def test_missing_image_falls_back_to_bravura(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.png"
            result = resolve_font(path, path, AUDIVERIS_ROOT, "auto")
            self.assertEqual(result["family"], "Bravura")
            self.assertEqual(result["source"], "default")
            self.assertTrue(result["reason"])


if __name__ == "__main__":
    unittest.main()
