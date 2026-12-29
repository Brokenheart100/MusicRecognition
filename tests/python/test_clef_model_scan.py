"""大模型漏认谱号扫描：解析、区域规划、局部疑点、对账、待确认与真实几何回归。"""
import copy
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))
from clef import model_scan
from clef.artifacts import classify_glyph_artifact_overlap, remove_accepted_glyph_artifacts
from clef.gate import (
    apply_candidate_policy,
    evaluate_clef_review,
    is_accepted,
    suppress_uncertain_notes,
    warnings as clef_warnings,
)
from clef.manual import apply_manual_timeline
from clef.pitch_resolver import resolve_note_pitches
from clef.timeline_evidence import build_clef_timeline

# railgun 第 1 页第 8 小节的真实漏认谱号：行中小号高音谱号（x≈1865–1905，y≈1340–1440）。
RAILGUN_BBOX = [1865.0, 1340.0, 1905.0, 1440.0]


def railgun_note(inter_id, chord_id, chord_x, bounds, grade, step, alter, octave, measure=8, voice=1):
    return {
        "interId": inter_id, "system": 2, "staff": 3, "staffInPart": 0, "measure": measure, "part": 1,
        "voice": voice, "chordId": chord_id, "step": step, "alter": alter, "octave": octave,
        "writtenOctave": octave, "octaveShift": 0, "chordX": chord_x, "xmlMeasure": str(measure),
        "xmlX": 0, "xmlExportOccurrences": 0, "fifths": 5, "sourceFifths": 5,
        "sourceAlter": alter, "clefOverride": 0, "sourceStep": step, "sourceOctave": octave,
        "engineAlter": alter, "grade": grade, "nativeOctaveShift": 0, "bounds": list(bounds),
    }


def railgun_data():
    """真实 railgun 几何的最小回归集：小号高音谱号顶部被拆成单个低分符头 4142。"""
    notes = [
        # 谱号前一小节的真实音符；重算后应保持低音谱号音高。
        railgun_note(4037, 9870, 1787, [1777, 1349, 21, 18], 0.730, "D", 1, 4, measure=7),
        # 高音谱号顶部被误拆成的单个低分符头。
        railgun_note(4142, 9871, 1889, [1881, 1349, 17, 18], 0.174, "G", 1, 3),
        # 谱号后的真实和弦：重算后应改按高音谱号读取。
        railgun_note(3711, 9872, 1922, [1912, 1333, 21, 18], 0.742, "B", 0, 3),
        railgun_note(3837, 9872, 1922, [1912, 1359, 21, 18], 0.727, "F", 1, 3),
        railgun_note(3935, 9872, 1922, [1912, 1395, 21, 18], 0.736, "B", -1, 2),
    ]
    return {
        "sheet": 1, "headCount": len(notes), "engine": "Audiveris 5.11.0",
        "width": 2481, "height": 1700, "interline": 18,
        "unsupported": [], "warnings": [],
        "clefs": [
            {"measure": 8, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
             "grade": 0.537, "x": 185.0, "y": 1381.5, "w": 50, "h": 65},
        ],
        "staves": [
            {"id": 3, "system": 2, "left": 150, "right": 2331, "top": [1350, 1350], "bottom": [1421, 1421]},
        ],
        "notes": notes,
    }


def wide_data():
    """目标谱号横跨两枚相邻瓦片，验证去重、紧图坐标回映与小节归属。"""
    def head(inter_id, chord_id, chord_x, bounds, grade, measure=8):
        return {"interId": inter_id, "chordId": chord_id, "chordX": chord_x, "grade": grade,
                "bounds": bounds, "staff": 1, "staffInPart": 0, "measure": measure}
    notes = [
        # 低分单符头伪音，落在谱号框内；原小节号故意设为 7，验证被取代后不会抢走候选的小节号。
        head(101, 50, 2496, [2489, 95, 17, 18], 0.22, measure=7),
        head(201, 51, 2560, [2550, 100, 21, 18], 0.75),
        head(202, 51, 2560, [2550, 160, 21, 18], 0.74),
    ]
    return {
        "width": 3000, "height": 320, "interline": 18, "notes": notes,
        "clefs": [{"measure": 8, "part": 1, "staffInPart": 0, "shape": "BASS F_CLEF",
                   "grade": 0.9, "x": 60.0, "y": 160.5, "w": 50, "h": 65}],
        "staves": [{"id": 1, "system": 1, "left": 40, "right": 2960, "top": [125, 125], "bottom": [196, 196]}],
    }


WIDE_TARGET = [2473.0, 90.0, 2527.0, 229.0]


image_data = {}


def asks_for(image, target, target_kind="treble", confirm=None):
    """按真实瓦片/紧图坐标生成可注入的扫描与确认回调。"""
    data = image_data[id(image)]
    regions = model_scan._regions(data, image.size)
    state = {"scan": 0, "confirm": 0}

    def ask_scan(png):
        tile = regions[state["scan"]]
        state["scan"] += 1
        box = tile["box"]
        width, height = box[2] - box[0], box[3] - box[1]
        x1, y1, x2, y2 = target
        if box[0] <= (x1 + x2) / 2 <= box[2] and box[1] <= (y1 + y2) / 2 <= box[3]:
            return [{"kind": target_kind, "confidence": 0.91,
                     "bbox": [(x1 - box[0]) / width, (y1 - box[1]) / height,
                              (x2 - box[0]) / width, (y2 - box[1]) / height]}]
        return []

    def ask_confirm(png):
        state["confirm"] += 1
        if confirm is not None:
            return confirm
        crop = model_scan._tight_box(target, image.size, 18)
        width, height = crop[2] - crop[0], crop[3] - crop[1]
        x1, y1, x2, y2 = target
        return {"present": True, "clef": target_kind, "confidence": 0.93,
                "bbox": [(x1 - crop[0]) / width, (y1 - crop[1]) / height,
                         (x2 - crop[0]) / width, (y2 - crop[1]) / height]}

    return ask_scan, ask_confirm, state


class ReplyParsingTests(unittest.TestCase):
    def test_scan_reply_parses_clefs_aliases_and_filters_bad_items(self):
        text = (
            "调查结果如下：\n```json\n"
            '{"clefs":[{"kind":"G clef","bbox":[0.1,0.2,0.3,0.8],"confidence":0.9},'
            '{"kind":"alto","box":{"x1":0.1,"y1":0.2,"x2":0.4,"y2":0.5},"confidence":0.8},'
            '{"kind":"percussion","bbox":[0.1,0.1,0.2,0.2],"confidence":0.9},'
            '{"kind":"bass","bbox":[0.8,0.2,0.3,0.8],"confidence":0.9},"bad"]}'
            "\n```"
        )
        self.assertEqual(model_scan.parse_scan_reply(text), [
            {"kind": "treble", "bbox": [0.1, 0.2, 0.3, 0.8], "confidence": 0.9},
            {"kind": "alto", "bbox": [0.1, 0.2, 0.4, 0.5], "confidence": 0.8},
        ])

    def test_scan_reply_accepts_bare_array_and_empty_object(self):
        self.assertEqual(model_scan.parse_scan_reply('[{"kind":"bass","bbox":[0.1,0.1,0.2,0.6],"confidence":0.9}]'), [
            {"kind": "bass", "bbox": [0.1, 0.1, 0.2, 0.6], "confidence": 0.9},
        ])
        self.assertEqual(model_scan.parse_scan_reply('{"clefs":[]}'), [])
        self.assertEqual(model_scan.parse_scan_reply("无法判断"), [])
        self.assertEqual(model_scan.parse_scan_reply('{"clefs":[{"kind":"bass","bbox":[0.1,0.1,0.2,0.6],"confidence":1.2}]}'), [])

    def test_confirm_reply_parses_bbox_absence_and_invalid(self):
        self.assertEqual(
            model_scan.parse_confirm_reply('{"present":true,"clef":"treble","bbox":[0.1,0.2,0.3,0.7],"confidence":0.92}'),
            {"present": True, "clef": "treble", "confidence": 0.92, "bbox": [0.1, 0.2, 0.3, 0.7]},
        )
        self.assertEqual(model_scan.parse_confirm_reply('{"present":false,"clef":"none","confidence":0.88}'),
                         {"present": False, "clef": "none", "confidence": 0.88, "bbox": None})
        self.assertIsNone(model_scan.parse_confirm_reply('{"present":true,"clef":"unknown","confidence":0.9}'))
        self.assertIsNone(model_scan.parse_confirm_reply('{"present":true,"clef":"bass","confidence":2}'))
        self.assertIsNone(model_scan.parse_confirm_reply("看不清"))

    def test_ask_helpers_send_prompt_and_parse(self):
        client = Mock()
        client.chat.completions.create.return_value = Mock(choices=[Mock(message=Mock(
            content='{"clefs":[{"kind":"treble","bbox":[0.1,0.2,0.3,0.8],"confidence":0.9}]}'
        ))])
        reply = model_scan._ask_scan(client, "vision-model", b"png-bytes")
        self.assertEqual(reply[0]["kind"], "treble")
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual((kwargs["model"], kwargs["temperature"], kwargs["max_tokens"]),
                         ("vision-model", 0, model_scan.MAX_TOKENS))
        content = kwargs["messages"][1]["content"]
        self.assertIn("所有印刷的谱号", content[0]["text"])
        self.assertIn("bbox", content[0]["text"])
        self.assertEqual(content[1]["image_url"]["url"], "data:image/png;base64," + "cG5nLWJ5dGVz")
        client.chat.completions.create.return_value = Mock(choices=[])
        self.assertEqual(model_scan._ask_scan(client, "vision-model", b"x"), [])


class ConfigAndRegionTests(unittest.TestCase):
    def test_manifest_version_requires_both_switches_and_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(model_scan.enabled())
            self.assertEqual(model_scan.manifest_version(), 0)
        with patch.dict(os.environ, {model_scan.ENABLE_ENV: "1"}, clear=True):
            self.assertEqual(model_scan.manifest_version(), 0)
        environment = {
            "MUSICRECOGNITION_CLEF_REVIEW": "1",
            "MUSICRECOGNITION_CLEF_REVIEW_BASE_URL": "http://localhost",
            "MUSICRECOGNITION_CLEF_REVIEW_API_KEY": "test",
            "MUSICRECOGNITION_CLEF_REVIEW_MODEL": "vision-model",
            model_scan.ENABLE_ENV: "1",
        }
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(model_scan.manifest_version(),
                             f"{model_scan.VERSION}.{model_scan.PROMPT_VERSION}.vision-model")
        environment[model_scan.ENABLE_ENV] = "0"
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(model_scan.manifest_version(), 0)

    def test_scan_file_disabled_by_default_and_read_error_is_safe(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(model_scan.scan_file(railgun_data(), Path("missing.png")), [])
        environment = {
            "MUSICRECOGNITION_CLEF_REVIEW": "1",
            "MUSICRECOGNITION_CLEF_REVIEW_BASE_URL": "http://localhost",
            "MUSICRECOGNITION_CLEF_REVIEW_API_KEY": "test",
            model_scan.ENABLE_ENV: "1",
        }
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(model_scan.scan_file(railgun_data(), Path("missing.png")), [])

    def test_railgun_page_plans_one_full_system_tile(self):
        image = Image.new("RGB", (2481, 1700), "white")
        regions = model_scan._regions(railgun_data(), image.size)
        self.assertEqual([(region["system"], region["box"]) for region in regions],
                         [(2, (114, 1278, 2367, 1493))])

    def test_reasoning_model_gets_enough_output_tokens_and_timeout(self):
        self.assertGreaterEqual(model_scan.MAX_TOKENS, 2048)
        self.assertGreaterEqual(model_scan.SCAN_TIMEOUT_SECONDS, 40)
        self.assertLess(model_scan.SCAN_RETRIES, 2)


class RailgunModelScanTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (2481, 1700), "white")
        image_data[id(self.image)] = railgun_data()

    def tearDown(self):
        image_data.pop(id(self.image), None)

    def scan(self, data=None, existing=None, confirm=None, local_peaks=None, **kwargs):
        data = data if data is not None else railgun_data()
        ask_scan, ask_confirm, state = asks_for(self.image, RAILGUN_BBOX, confirm=confirm)
        diagnostics, stats = [], {}
        found = model_scan.scan(data, self.image, existing=existing, ask_scan=ask_scan, ask_confirm=ask_confirm,
                                diagnostics=diagnostics, stats=stats, model="vision-model",
                                local_peaks=local_peaks, **kwargs)
        return found, existing, state, diagnostics, stats

    def test_full_scan_detects_small_treble_clef_and_records_single_low_grade_head(self):
        data = railgun_data()
        found, _existing, state, diagnostics, stats = self.scan(data)
        self.assertEqual((state["scan"], state["confirm"]), (1, 1))
        self.assertEqual((stats["scanCalls"], stats["confirmCalls"], stats["newCandidates"]), (1, 1, 1))
        self.assertEqual(len(found), 1)
        candidate = found[0]
        self.assertEqual((candidate["measure"], candidate["staff"], candidate["staffInPart"], candidate["kind"]),
                         (8, 3, 0, "treble"))
        self.assertEqual((candidate["source"], candidate["model"], candidate["force_review"]), ("vlm", "vision-model", True))
        self.assertEqual((candidate["score"], candidate["confidence"], candidate["confirmed"]), (0.0, 0.93, False))
        for key, expected in zip(("x", "y", "w", "h"), (1885.0, 1390.0, 40.0, 100.0)):
            self.assertAlmostEqual(candidate[key], expected, delta=0.2)
        self.assertEqual(len(candidate["supersedes"]), 1)
        evidence = candidate["supersedes"][0]
        self.assertEqual((evidence["chordId"], evidence["interIds"], evidence["headGrades"]),
                         (9871, [4142], [0.174]))
        self.assertEqual(evidence["coverage"], [1.0])
        self.assertEqual(diagnostics[-1]["result"], "accepted")
        self.assertEqual(diagnostics[-1]["supersedes"], [9871])
        # 扫描是纯证据步骤：不改 notes、不写 active、不直接清理伪音。
        self.assertEqual(len(data["notes"]), 5)
        self.assertNotIn("clefTimeline", data)
        apply_candidate_policy(found)
        self.assertFalse(is_accepted(candidate))
        self.assertFalse(candidate["active"])
        self.assertEqual(remove_accepted_glyph_artifacts(data, found), [])
        self.assertEqual(len(data["notes"]), 5)

    def test_local_template_peak_triggers_model_confirmation_when_full_scan_misses(self):
        data = railgun_data()
        peak = {"staff": 3, "staffInPart": 0, "kind": "treble", "score": 0.724,
                "x": 1884.0, "y": 1392.0, "w": 36.0, "h": 94.0, "result": "near_notehead"}
        def no_scan(png):
            return []
        state = {"confirm": 0}
        def ask_confirm(png):
            state["confirm"] += 1
            return {"present": True, "clef": "treble", "confidence": 0.97, "bbox": None}
        diagnostics, stats = [], {}
        found = model_scan.scan(data, self.image, existing=[], ask_scan=no_scan, ask_confirm=ask_confirm,
                                diagnostics=diagnostics, stats=stats, model="vision-model", local_peaks=[peak])
        self.assertEqual(len(found), 1)
        self.assertEqual((state["confirm"], stats["localProposals"], stats["scanCalls"]), (1, 1, 1))
        candidate = found[0]
        self.assertEqual((candidate["measure"], candidate["staff"], candidate["kind"], candidate["source"]),
                         (8, 3, "treble", "vlm"))
        self.assertEqual((candidate["x"], candidate["y"], candidate["w"], candidate["h"]), (1884.0, 1392.0, 36.0, 94.0))
        self.assertEqual(candidate["supersedes"][0]["chordId"], 9871)
        self.assertEqual(candidate["supersedes"][0]["interIds"], [4142])

    def test_local_proposals_skip_accepted_template_peaks(self):
        base = {"staff": 3, "staffInPart": 0, "kind": "treble", "score": 0.724,
                "x": 1884.0, "y": 1392.0, "w": 36.0, "h": 94.0}
        accepted = dict(base, result="accepted")
        rejected = dict(base, result="near_notehead")
        items = model_scan._local_proposals(railgun_data(), [accepted, rejected], 18.0)
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["from"], items[0]["x"], items[0]["y"]), ("local", 1884.0, 1392.0))

    def test_gate_pending_and_manual_confirmation_fix_pitches_and_remove_pseudo_head(self):
        data = railgun_data()
        found, _existing, _state, _diagnostics, _stats = self.scan(data)
        apply_candidate_policy(found)
        timeline = build_clef_timeline(data, found)
        resolution = resolve_note_pitches(data, timeline)
        self.assertEqual(suppress_uncertain_notes(data, found), 4)
        review = evaluate_clef_review(data, timeline, found, resolution=resolution)
        data["clefTimeline"] = timeline
        data["clefReview"] = review
        data["warnings"] = list(data["warnings"]) + clef_warnings(found)
        self.assertEqual(review["status"], "needs_review")
        pending = review["pendingCandidates"][0]
        self.assertEqual((pending["source"], pending["model"], pending["modelConfidence"], pending["skipped"]),
                         ("vlm", "vision-model", 0.93, 4))
        self.assertEqual(pending["supersedes"][0]["interIds"], [4142])
        self.assertIn("clef-missing:measure=8;staff=0;kind=treble;score=0.000;confirmed=0;skipped=4", data["warnings"])
        events = next(staff["events"] for staff in timeline["staves"] if staff["staff"] == 3)
        self.assertEqual([(event["kind"], event["source"], event["active"]) for event in events],
                         [("bass", "engine", True), ("treble", "vlm", False)])
        skipped = {note["interId"] for note in data["notes"] if note.get("skipLabel")}
        self.assertEqual(skipped, {3711, 3837, 3935, 4142})
        # 模拟工作台点“确认此谱号”：事件转 manual active 后重算，清除伪符头并恢复真实音高。
        confirmed = copy.deepcopy(timeline)
        for staff in confirmed["staves"]:
            for event in staff["events"]:
                if event.get("source") == "vlm":
                    event.update({"active": True, "source": "manual", "confidence": 1.0, "size": "normal"})
        updated = apply_manual_timeline(data, confirmed)
        self.assertEqual(updated["clefReview"]["status"], "pass")
        self.assertEqual(updated["clefReview"]["pendingCandidates"], [])
        self.assertEqual(sorted(note["interId"] for note in updated["notes"]), [3711, 3837, 3935, 4037])
        self.assertEqual(updated["headCount"], 4)
        self.assertEqual([(item["chordId"], item["interIds"]) for item in updated["glyphArtifacts"]],
                         [(9871, [4142])])
        pitches = {note["interId"]: (note["step"], note["alter"], note["writtenOctave"], note["clefOverride"])
                   for note in updated["notes"]}
        self.assertEqual(pitches[4037], ("D", 1, 4, 0))
        self.assertEqual(pitches[3711], ("G", 1, 5, 1))
        self.assertEqual(pitches[3837], ("D", 1, 5, 1))
        # 3935 是 B 大调里的 B♭（临时降号 -1）；换读高音谱号后 G 仍带降号，应为 G♭4 而不是 G4。
        self.assertEqual(pitches[3935], ("G", -1, 4, 1))
        self.assertFalse(any(str(warning).startswith("clef-") for warning in updated["warnings"]))

    def test_existing_candidate_is_confirmed_without_duplicate_candidate(self):
        existing = [{"measure": 8, "staff": 3, "staffInPart": 0, "kind": "treble", "score": 0.65,
                     "x": 1885.0, "y": 1390.0, "w": 40.0, "h": 100.0,
                     "confirmed": False, "confidence": 0.0}]
        found, existing, state, diagnostics, stats = self.scan(existing=existing)
        self.assertEqual(found, [])
        self.assertEqual((existing[0]["confirmed"], existing[0]["confidence"], existing[0]["model"]),
                         (True, 0.93, "vision-model"))
        self.assertEqual((state["confirm"], stats["confirmedExisting"]), (1, 1))
        self.assertEqual(diagnostics[-1]["result"], "existing_confirmed")

    def test_recentered_confirm_at_existing_candidate_confirms_instead_of_duplicating(self):
        # 7d97 回归：瓦片初检偏了 20px，没匹配上已接受的模板候选；紧图确认回到同一位置。
        # 回映后必须识别为同一谱号并只补确认证据，不能再产出一条 VLM 待确认候选。
        existing = [{"measure": 8, "staff": 3, "staffInPart": 0, "kind": "treble", "score": 0.72,
                     "x": 1885.0, "y": 1390.0, "w": 40.0, "h": 100.0,
                     "confirmed": False, "confidence": 0.0}]
        shifted = [1845.0, 1340.0, 1885.0, 1440.0]

        def ask_scan(png):
            box = model_scan._regions(railgun_data(), self.image.size)[0]["box"]
            width, height = box[2] - box[0], box[3] - box[1]
            x1, y1, x2, y2 = shifted
            return [{"kind": "treble", "confidence": 0.91,
                     "bbox": [(x1 - box[0]) / width, (y1 - box[1]) / height,
                              (x2 - box[0]) / width, (y2 - box[1]) / height]}]

        def ask_confirm(png):
            crop = model_scan._tight_box(shifted, self.image.size, 18)
            width, height = crop[2] - crop[0], crop[3] - crop[1]
            x1, y1, x2, y2 = RAILGUN_BBOX
            return {"present": True, "clef": "treble", "confidence": 0.95,
                    "bbox": [(x1 - crop[0]) / width, (y1 - crop[1]) / height,
                             (x2 - crop[0]) / width, (y2 - crop[1]) / height]}

        diagnostics, stats = [], {}
        found = model_scan.scan(railgun_data(), self.image, existing=existing, ask_scan=ask_scan,
                                ask_confirm=ask_confirm, diagnostics=diagnostics, stats=stats,
                                model="vision-model")
        self.assertEqual(found, [])
        self.assertEqual((existing[0]["confirmed"], existing[0]["confidence"], existing[0]["model"]),
                         (True, 0.95, "vision-model"))
        self.assertEqual((stats["newCandidates"], stats["confirmedExisting"]), (0, 1))
        self.assertEqual(diagnostics[-1]["result"], "existing_confirmed")

    def test_kind_conflict_forces_review_without_overwriting_local_candidate(self):
        existing = [{"measure": 8, "staff": 3, "staffInPart": 0, "kind": "treble", "score": 0.65,
                     "x": 1885.0, "y": 1390.0, "w": 40.0, "h": 100.0,
                     "confirmed": False, "confidence": 0.0}]
        bass = {"present": True, "clef": "bass", "confidence": 0.93, "bbox": None}
        found, existing, _state, diagnostics, _stats = self.scan(existing=existing, confirm=bass)
        self.assertEqual(found, [])
        self.assertEqual((existing[0]["kind"], existing[0]["score"], existing[0]["force_review"]),
                         ("treble", 0.65, True))
        self.assertEqual(diagnostics[-1]["result"], "existing_kind_conflict")

    def test_high_confidence_tile_confirmation_is_not_starved_by_low_local_peaks(self):
        # Kaibutsu 第 1 页回归：局部误峰分数只有 0.5x，不能先于全行高置信提案耗尽紧图确认预算。
        existing = [{"measure": 8, "staff": 3, "staffInPart": 0, "kind": "treble", "score": 0.65,
                     "x": 1885.0, "y": 1390.0, "w": 40.0, "h": 100.0,
                     "confirmed": False, "confidence": 0.0}]
        ask_scan, _target_confirm, _state = asks_for(self.image, RAILGUN_BBOX)
        peaks = [{"staff": 3, "staffInPart": 0, "kind": "bass", "score": 0.58,
                  "x": 600.0 + 150.0 * i, "y": 1390.0, "w": 36.0, "h": 94.0, "result": "below_score_min"}
                 for i in range(3)]
        calls = {"n": 0}

        def ask_confirm(png):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"present": True, "clef": "treble", "confidence": 0.97, "bbox": None}
            return {"present": False, "clef": "none", "confidence": 0.9, "bbox": None}

        diagnostics, stats = [], {}
        with patch.object(model_scan, "MAX_CONFIRM_CALLS", 2):
            found = model_scan.scan(railgun_data(), self.image, existing=existing, ask_scan=ask_scan,
                                    ask_confirm=ask_confirm, diagnostics=diagnostics, stats=stats,
                                    model="vision-model", local_peaks=peaks)
        self.assertEqual(found, [])
        self.assertEqual((existing[0]["confirmed"], existing[0]["confidence"]), (True, 0.97))
        self.assertEqual((stats["confirmedExisting"], stats["localProposals"]), (1, 3))
        self.assertIn("existing_confirmed", [item["result"] for item in diagnostics])

    def test_wide_row_start_detection_near_engine_clef_does_not_spend_confirmation(self):
        # 模型给行首谱号的框常偏宽（中心可偏约 75px）；它仍是已识别的行首谱号，不应消耗紧图确认。
        ask_scan, ask_confirm, state = asks_for(self.image, [220.0, 1345.0, 300.0, 1418.0], target_kind="bass")
        diagnostics, stats = [], {}
        found = model_scan.scan(railgun_data(), self.image, existing=[], ask_scan=ask_scan,
                                ask_confirm=ask_confirm, diagnostics=diagnostics, stats=stats,
                                model="vision-model")
        self.assertEqual(found, [])
        self.assertEqual((state["confirm"], stats["confirmCalls"], stats["scanCalls"]), (0, 0, 1))
        self.assertIn("near_known_clef", [item["result"] for item in diagnostics])

    def test_row_start_clef_near_engine_clef_is_not_reconfirmed_or_added(self):
        ask_scan, ask_confirm, state = asks_for(self.image, [159.0, 1345.0, 213.0, 1418.0], target_kind="bass")
        diagnostics, stats = [], {}
        data = railgun_data()
        found = model_scan.scan(data, self.image, existing=[], ask_scan=ask_scan, ask_confirm=ask_confirm,
                                diagnostics=diagnostics, stats=stats, model="vision-model")
        self.assertEqual(found, [])
        self.assertEqual((state["scan"], state["confirm"]), (1, 0))
        self.assertIn("near_known_clef", [item["result"] for item in diagnostics])
        self.assertEqual(stats["newCandidates"], 0)

    def test_confirm_rejection_low_confidence_or_network_failure_never_adds_candidate(self):
        for reply in ({"present": False, "clef": "none", "confidence": 0.9, "bbox": None},
                      {"present": True, "clef": "treble", "confidence": 0.6, "bbox": None}):
            with self.subTest(reply=reply):
                found, _existing, _state, diagnostics, _stats = self.scan(confirm=reply)
                self.assertEqual(found, [])
                self.assertIn(diagnostics[-1]["result"], {"confirm_no_clef", "confirm_low_confidence"})
        def boom(png):
            raise OSError("network down")
        data = railgun_data()
        stats, diagnostics = {}, []
        found = model_scan.scan(data, self.image, existing=[], ask_scan=boom, ask_confirm=boom,
                                diagnostics=diagnostics, stats=stats, model="vision-model")
        self.assertEqual(found, [])
        self.assertTrue(stats.get("failed"))
        self.assertEqual(len(data["notes"]), 5)

    def test_injected_scan_runs_even_when_environment_disabled(self):
        # 上面所有 scan 测试都在默认环境变量关闭时运行，证明 ask 注入不会被开关拦住。
        with patch.dict(os.environ, {}, clear=True):
            found, _existing, _state, _diagnostics, _stats = self.scan()
        self.assertEqual(len(found), 1)


class TileDedupeTests(unittest.TestCase):
    def test_overlapping_tiles_dedupe_before_confirm_and_refine_bbox(self):
        image = Image.new("RGB", (3000, 320), "white")
        data = wide_data()
        image_data[id(image)] = data
        try:
            ask_scan, ask_confirm, state = asks_for(image, WIDE_TARGET)
            diagnostics, stats = [], {}
            found = model_scan.scan(data, image, existing=[], ask_scan=ask_scan, ask_confirm=ask_confirm,
                                    diagnostics=diagnostics, stats=stats, model="vision-model")
        finally:
            image_data.pop(id(image), None)
        self.assertEqual((state["scan"], state["confirm"]), (2, 1))
        self.assertEqual((stats["scanCalls"], stats["proposals"], stats["newCandidates"]), (2, 1, 1))
        self.assertEqual(len(found), 1)
        candidate = found[0]
        self.assertEqual((candidate["staff"], candidate["kind"], candidate["measure"], candidate["source"]),
                         (1, "treble", 8, "vlm"))
        for key, expected in zip(("x", "y", "w", "h"), (2500.0, 159.5, 54.0, 139.0)):
            self.assertAlmostEqual(candidate[key], expected, delta=0.2)
        self.assertEqual(candidate["supersedes"][0]["chordId"], 50)
        self.assertEqual(candidate["supersedes"][0]["interIds"], [101])
        # 真实双音和弦在模型框外，不能被当成伪音清掉。
        self.assertEqual(sorted(note["interId"] for note in data["notes"]), [101, 201, 202])


class ModelArtifactRuleTests(unittest.TestCase):
    def test_default_rule_refuses_single_low_grade_head_but_model_path_allows_it(self):
        data = railgun_data()
        self.assertIsNone(classify_glyph_artifact_overlap(data, 3, 1885.0, 1390.0, 40.0, 100.0, 18.0))
        evidence = classify_glyph_artifact_overlap(data, 3, 1885.0, 1390.0, 40.0, 100.0, 18.0,
                                                   allow_single_head=True)
        self.assertEqual((evidence["chordId"], evidence["interIds"], evidence["headGrades"]),
                         (9871, [4142], [0.174]))
        self.assertEqual(evidence["coverage"], [1.0])

    def test_single_high_grade_head_and_real_chords_are_never_superseded(self):
        single = railgun_data()
        single["notes"] = [note for note in single["notes"] if note["interId"] == 3711]
        self.assertIsNone(classify_glyph_artifact_overlap(
            single, 3, 1922.0, 1342.0, 50.0, 100.0, 18.0, allow_single_head=True
        ))
        two_heads = wide_data()
        two_heads["notes"] = [note for note in two_heads["notes"] if note["chordId"] == 51]
        self.assertIsNone(classify_glyph_artifact_overlap(
            two_heads, 1, 2560.0, 140.0, 60.0, 140.0, 18.0, allow_single_head=True
        ))


if __name__ == "__main__":
    unittest.main()
