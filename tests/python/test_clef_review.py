"""LLM 谱号抽查：只提示、不改音高，默认关闭。"""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from clef.review import MAX_TOKENS, _ask, _client, _settings, candidates, parse_reply, review, review_file


def clef(**overrides):
    value = {"measure": 10, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF_SMALL", "grade": 0.5, "x": 100, "y": 100, "w": 20, "h": 30}
    value.update(overrides)
    return value


def data(clefs, width=2000, interline=20):
    return {"width": width, "height": 3000, "interline": interline, "clefs": clefs}


class CandidateTests(unittest.TestCase):
    def test_row_start_high_grade_is_skipped(self):
        self.assertEqual(candidates(data([clef(grade=0.9, x=100)])), [])

    def test_low_grade_row_start_is_kept(self):
        self.assertEqual(len(candidates(data([clef(grade=0.5, x=100)]))), 1)

    def test_midline_clef_is_kept_even_with_high_grade(self):
        self.assertEqual(len(candidates(data([clef(grade=0.9, x=900)]))), 1)

    def test_unknown_shape_is_skipped(self):
        self.assertEqual(candidates(data([clef(shape="PERCUSSION", grade=0.4)])), [])

    def test_calls_are_capped(self):
        self.assertEqual(len(candidates(data([clef(x=100, grade=0.1) for _ in range(10)]))), 6)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (400, 400), "white")

    def test_missing_clef_becomes_structured_warning(self):
        warnings = review(data([clef(grade=0.5)]), self.image,
                          ask=lambda png: {"present": False, "clef": "none", "confidence": 0.91})
        self.assertEqual(warnings, ["clef-review:measure=10;staff=0;engine=bass;verdict=missing;grade=0.500;confidence=0.910"])

    def test_low_confidence_is_ignored(self):
        warnings = review(data([clef()]), self.image,
                          ask=lambda png: {"present": False, "clef": "none", "confidence": 0.5})
        self.assertEqual(warnings, [])

    def test_mismatch_is_reported(self):
        warnings = review(data([clef(shape="BASS F_CLEF", grade=0.5)]), self.image,
                          ask=lambda png: {"present": True, "clef": "treble", "confidence": 0.9})
        self.assertEqual(len(warnings), 1)
        self.assertIn("verdict=mismatch", warnings[0])
        self.assertIn("model=treble", warnings[0])

    def test_matching_clef_is_silent(self):
        warnings = review(data([clef()]), self.image,
                          ask=lambda png: {"present": True, "clef": "bass", "confidence": 0.9})
        self.assertEqual(warnings, [])

    def test_failed_request_does_not_break_recognition(self):
        def boom(png):
            raise OSError("network down")
        self.assertEqual(review(data([clef()]), self.image, ask=boom), [])

    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(review_file(data([clef()]), Path("missing.png")), [])

    def test_read_error_does_not_break_recognition(self):
        environment = {
            "MUSICRECOGNITION_CLEF_REVIEW": "1",
            "MUSICRECOGNITION_CLEF_REVIEW_BASE_URL": "http://localhost",
            "MUSICRECOGNITION_CLEF_REVIEW_API_KEY": "test",
        }
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(review_file(data([clef()]), Path("missing.png")), [])


class ReplyTests(unittest.TestCase):
    def test_code_fence_and_aliases(self):
        text = '\u0060\u0060\u0060json\n{"present": true, "clef": "G clef", "confidence": 0.9}\n\u0060\u0060\u0060'
        self.assertEqual(parse_reply(text), {"present": True, "clef": "treble", "confidence": 0.9})

    def test_invalid_reply(self):
        self.assertIsNone(parse_reply("I cannot tell"))
        self.assertIsNone(parse_reply('{"present": "maybe"}'))

    def test_nested_json_object_is_parsed(self):
        text = 'The result is:\n{"present": true, "clef": "G clef", "confidence": 0.9, "meta": {"score": 1}}'
        self.assertEqual(parse_reply(text), {"present": True, "clef": "treble", "confidence": 0.9})


class RequestTests(unittest.TestCase):
    def test_ask_sends_png_and_parses_reply(self):
        client = Mock()
        client.chat.completions.create.return_value = Mock(
            choices=[Mock(message=Mock(content='{"present": true, "clef": "bass", "confidence": 0.9}'))]
        )
        reply = _ask(client, "deepseek-v4.1-flash", b"png-bytes")
        self.assertEqual(reply, {"present": True, "clef": "bass", "confidence": 0.9})
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "deepseek-v4.1-flash")
        self.assertEqual(kwargs["temperature"], 0)
        self.assertEqual(kwargs["max_tokens"], MAX_TOKENS)
        self.assertEqual(kwargs["messages"][0]["role"], "system")
        content = kwargs["messages"][1]["content"]
        self.assertEqual(content[0]["type"], "text")
        self.assertEqual(
            content[1]["image_url"]["url"],
            "data:image/png;base64," + "cG5nLWJ5dGVz",
        )

    def test_default_model_is_deepseek_flash(self):
        environment = {
            "MUSICRECOGNITION_CLEF_REVIEW": "1",
            "MUSICRECOGNITION_CLEF_REVIEW_BASE_URL": "http://localhost",
            "MUSICRECOGNITION_CLEF_REVIEW_API_KEY": "test",
        }
        with patch.dict(os.environ, environment, clear=True):
            settings = _settings()
        assert settings is not None
        self.assertEqual(settings[2], "deepseek-v4.1-flash")

    def test_ask_without_choices_returns_none(self):
        client = Mock()
        client.chat.completions.create.return_value = Mock(choices=[])
        self.assertIsNone(_ask(client, "model", b"png"))

    def test_client_requires_openai_package(self):
        with patch("clef.review.OpenAI", None):
            with self.assertRaisesRegex(RuntimeError, "openai package"):
                _client(("http://localhost", "key", "model", "session"))

    def test_client_uses_gateway_settings(self):
        with patch("clef.review.OpenAI") as sdk:
            client = _client(("http://localhost/v1", "secret", "model", "session-7"))
        self.assertIs(client, sdk.return_value)
        kwargs = sdk.call_args.kwargs
        self.assertEqual(kwargs["base_url"], "http://localhost/v1")
        self.assertEqual(kwargs["api_key"], "secret")
        self.assertEqual(kwargs["timeout"], 20)
        self.assertEqual(kwargs["max_retries"], 2)
        self.assertEqual(kwargs["default_headers"]["x-opencode-session"], "session-7")
        self.assertEqual(kwargs["default_headers"]["Accept"], "application/json")

    def test_review_closes_page_client(self):
        client = Mock()
        with patch("clef.review._settings", return_value=("http://localhost", "key", "model", "session")), \
             patch("clef.review._client", return_value=client), \
             patch("clef.review._ask", return_value={"present": True, "clef": "bass", "confidence": 0.9}):
            review(data([clef()]), Image.new("RGB", (400, 400), "white"))
        client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
