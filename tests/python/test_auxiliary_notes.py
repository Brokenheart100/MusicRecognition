"""辅助漏音扫描：空间对账、字段映射与结构化候选 warning。"""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "runtime"))
from recognition import auxiliary_notes


def note(inter_id, staff, system, measure, x, y, step="C", alter=0, octave=4, voice=5, part=1, staff_in_part=1,
         confidence=None, staff_position=None, detector_candidate=False):
    item = {"interId": inter_id, "staff": staff, "system": system, "measure": measure,
            "part": part, "voice": voice, "staffInPart": staff_in_part,
            "step": step, "alter": alter, "octave": octave, "bounds": [x, y, 22.0, 20.0]}
    if confidence is not None:
        item["confidence"] = confidence
    if staff_position is not None:
        item["staffPositionConfidence"] = staff_position
    if detector_candidate:
        item["detectorCandidate"] = True
    return item


class AuxiliaryCandidateTests(unittest.TestCase):
    def test_only_copisteria_notes_not_covered_by_audiveris_become_candidates(self):
        # Copisteria 的 staff/system 从 0 开始；Audiveris 是 1 开始；从已匹配音符学习 +1 偏移。
        # note(x, y) 的 bounds 是左上角，实际中心为 (x+11, y+10)。
        audiveris = {"interline": 18.0, "staves": [{"id": 8}], "notes": [
            note(1, 8, 4, 13, 901.5, 2602.0, "D", 1, 5),
            note(2, 8, 4, 13, 1130.0, 2602.0, "D", 1, 5),
            note(3, 8, 4, 14, 1418.0, 2602.0, "D", 1, 5),
        ]}
        copisteria = [
            note(10, 7, 3, 13, 900.0, 2600.0, "D", 1, 5),   # 覆盖第 1 个 Audiveris 音（中心差约 2px）
            note(11, 7, 3, 13, 1128.0, 2600.0, "D", 1, 5),  # 覆盖第 2 个
            note(12, 7, 3, 13, 795.7, 2655.9, "C", 1, 4),   # 缺：m13 低音 C#4（中心 806.7,2665.9）
            note(13, 7, 3, 13, 795.1, 2673.7, "A", 1, 3),   # 缺：m13 低音 A#3
            note(14, 7, 3, 14, 1416.0, 2600.0, "D", 1, 5),  # 覆盖第 3 个（中心差约 3px）
            note(15, 7, 3, 13, 795.3, 2691.3, "F", 1, 3),   # 缺：m13 低音 F#3
            note(16, 7, 3, 13, 815.2, 2647.1, "D", 1, 4),   # 缺：m13 顶音 D#4
            note(17, 7, 3, 14, 1800.0, 2690.0, "F", 2, 3),  # 缺：m14 重升 F
        ]
        candidates, diagnostics = auxiliary_notes.build_candidates(audiveris, copisteria)
        self.assertEqual(auxiliary_notes.TOLERANCE_INTERLINE, 1.25)
        self.assertEqual(diagnostics["tolerance"], 22.5)
        self.assertEqual(diagnostics["offsets"]["staff"], 1)
        self.assertEqual(diagnostics["offsets"]["system"], 1)
        self.assertEqual((diagnostics["audiverisNoteCount"], diagnostics["copisteriaNoteCount"], diagnostics["matchedCount"]), (3, 8, 3))
        self.assertEqual([(c["measure"], c["staff"], c["system"], c["part"], c["voice"], c["staffInPart"], c["pitch"]["step"], c["pitch"]["alter"], c["pitch"]["octave"]) for c in candidates], [
            (13, 8, 4, 1, 5, 1, "D", 1, 4),
            (13, 8, 4, 1, 5, 1, "C", 1, 4),
            (13, 8, 4, 1, 5, 1, "A", 1, 3),
            (13, 8, 4, 1, 5, 1, "F", 1, 3),
            (14, 8, 4, 1, 5, 1, "F", 2, 3),
        ])
        self.assertEqual([c["id"] for c in candidates], ["aux-1", "aux-2", "aux-3", "aux-4", "aux-5"])
        self.assertEqual([(c["x"], c["y"]) for c in candidates], [(826.2, 2657.1), (806.7, 2665.9), (806.1, 2683.7), (806.3, 2701.3), (1811.0, 2700.0)])

    def test_local_measure_offset_follows_staff_group_instead_of_page_global_mode(self):
        # Guren 第 2 页实测：前 3 组 measure 偏移 0，后 3 组偏移 +1；全页众数会漏改后几组候选的小节。
        audiveris = {"interline": 18.0, "notes": [
            note(1, 1, 1, 1, 100.0, 2600.0, "C", 1, 5, 1, 1, 0),
            note(2, 1, 1, 2, 300.0, 2600.0, "C", 1, 5, 1, 1, 0),
            note(3, 1, 1, 3, 500.0, 2600.0, "C", 1, 5, 1, 1, 0),
            note(4, 8, 4, 14, 900.0, 2000.0, "D", 1, 5, 5, 1, 1),
            note(5, 8, 4, 16, 1300.0, 2000.0, "D", 1, 5, 5, 1, 1),
        ]}
        copisteria = [
            note(11, 0, 0, 1, 100.0, 2600.0, "C", 1, 5, 1, 1, 0),
            note(12, 0, 0, 2, 300.0, 2600.0, "C", 1, 5, 1, 1, 0),
            note(13, 0, 0, 3, 500.0, 2600.0, "C", 1, 5, 1, 1, 0),
            note(14, 7, 3, 13, 900.0, 2000.0, "D", 1, 5, 5, 1, 1),
            note(15, 7, 3, 15, 1300.0, 2000.0, "D", 1, 5, 5, 1, 1),
            note(16, 7, 3, 13, 1100.0, 2000.0, "B", 0, 4, 5, 1, 1),  # 缺：应映射到第 14 小节
        ]
        candidates, diagnostics = auxiliary_notes.build_candidates(audiveris, copisteria)
        self.assertEqual(diagnostics["offsets"]["measure"], 0)
        self.assertEqual(diagnostics["localOffsets"]["3:7"]["measure"], 1)
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual((candidate["measure"], candidate["staff"], candidate["system"], candidate["voice"], candidate["pitch"]), (14, 8, 4, 5, {"step": "B", "alter": 0, "octave": 4}))
    def test_structured_warning_round_trip_carries_coordinates_context_and_pitch(self):
        candidate = {"id": "aux-1", "x": 806.7, "y": 2665.9, "w": 22.2, "h": 19.2,
                     "staff": 8, "staffInPart": 1, "system": 4, "measure": 13, "part": 1, "voice": 5,
                     "pitch": {"step": "C", "alter": 1, "octave": 4}}
        line = auxiliary_notes.warning_line(candidate)
        self.assertTrue(line.startswith("auxiliary-note:"))
        fields = dict(part.split("=", 1) for part in line[len("auxiliary-note:"):].split(";"))
        self.assertEqual((fields["id"], fields["x"], fields["y"], fields["staff"], fields["staffInPart"], fields["system"], fields["measure"], fields["part"], fields["voice"], fields["step"], fields["alter"], fields["octave"]), ("aux-1", "806.7", "2665.9", "8", "1", "4", "13", "1", "5", "C", "1", "4"))

    def test_high_confidence_candidates_auto_adopt_and_low_confidence_need_review(self):
        audiveris = {"interline": 18.0, "notes": [note(1, 8, 4, 13, 901.5, 2602.0)]}
        copisteria = [
            note(10, 7, 3, 13, 1300.0, 2590.0, "F", 1, 3, confidence=0.994, staff_position=0.9991),
            note(11, 7, 3, 13, 1400.0, 2590.0, "G", 1, 3, confidence=0.8999, staff_position=0.999),
            note(12, 7, 3, 13, 1500.0, 2590.0, "A", 1, 3, confidence=0.99, staff_position=0.8999),
            note(13, 7, 3, 13, 1600.0, 2590.0, "B", 0, 3),
            note(14, 7, 3, 13, 1700.0, 2590.0, "C", 1, 4, confidence=0.998, staff_position=0.999, detector_candidate=True),
            note(15, 7, 3, 13, 1800.0, 2590.0, "D", 1, 4, confidence=0.90, staff_position=0.90),
        ]
        candidates, diagnostics = auxiliary_notes.build_candidates(audiveris, copisteria)
        decisions = [(c["autoAdopted"], c["reviewReasons"], c["confidence"], c["staffPositionConfidence"]) for c in candidates]
        self.assertEqual(decisions, [
            (True, [], 0.994, 0.9991),
            (False, ["low-confidence"], 0.8999, 0.999),
            (False, ["low-pitch-confidence"], 0.99, 0.8999),
            (False, ["missing-confidence", "missing-pitch-confidence"], None, None),
            (False, ["subthreshold-detection"], 0.998, 0.999),
            (True, [], 0.9, 0.9),
        ])
        self.assertEqual((diagnostics["autoAdoptedCount"], diagnostics["reviewCount"]), (2, 4))
        self.assertEqual(diagnostics["autoAdoptThresholds"], {"confidence": 0.9, "staffPositionConfidence": 0.9})

    def test_warning_carries_confidence_and_auto_flag_for_low_confidence_review(self):
        candidate = {"id": "aux-3", "x": 806.7, "y": 2665.9, "w": 22.2, "h": 19.2,
                     "staff": 8, "staffInPart": 1, "system": 4, "measure": 13, "part": 1, "voice": 5,
                     "pitch": {"step": "C", "alter": 1, "octave": 4},
                     "confidence": 0.83, "staffPositionConfidence": 0.92, "autoAdopted": False}
        line = auxiliary_notes.warning_line(candidate)
        fields = dict(part.split("=", 1) for part in line[len("auxiliary-note:"):].split(";"))
        self.assertEqual((fields["confidence"], fields["staffPositionConfidence"], fields["auto"]), ("0.83", "0.92", "0"))
        candidate.update({"confidence": 0.994, "staffPositionConfidence": 0.999, "autoAdopted": True})
        fields = dict(part.split("=", 1) for part in auxiliary_notes.warning_line(candidate)[len("auxiliary-note:"):].split(";"))
        self.assertEqual((fields["confidence"], fields["staffPositionConfidence"], fields["auto"]), ("0.994", "0.999", "1"))

    def test_flag_controls_manifest_version_and_candidates_cannot_change_notes(self):
        with patch.dict(os.environ, {"MUSICRECOGNITION_AUXILIARY_NOTE_SCAN": "0"}, clear=False):
            self.assertEqual(auxiliary_notes.manifest_version(), 0)
        with patch.dict(os.environ, {"MUSICRECOGNITION_AUXILIARY_NOTE_SCAN": "1"}, clear=False):
            self.assertRegex(auxiliary_notes.manifest_version(), r"^3\.copisteria-")
        audiveris = {"interline": 18.0, "notes": [note(1, 8, 4, 13, 901.5, 2602.0)]}
        before = repr(audiveris)
        candidates, _ = auxiliary_notes.build_candidates(audiveris, [note(2, 7, 3, 13, 1300.0, 2590.0, "F", 1, 3)])
        self.assertEqual(repr(audiveris), before)
        self.assertFalse(candidates[0]["autoAdopted"])
        failure = auxiliary_notes.failure_payload(RuntimeError("copisteria unavailable"))
        self.assertEqual((failure["status"], failure["errorCode"], failure["candidates"]), ("failed", "RuntimeError", []))


if __name__ == "__main__":
    unittest.main()