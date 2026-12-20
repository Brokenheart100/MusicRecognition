from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/runtime"))
from recognition.recognition_validation import blocking_unsupported, drop_heads, record_unrecognized


class PartialRecognitionTests(unittest.TestCase):
    def test_missing_unlinked_and_unpitched_heads_are_allowed(self):
        self.assertEqual(blocking_unsupported(["unlinked-head:12", "unpitched-head:7"]), [])

    def test_other_unsupported_structures_still_block(self):
        self.assertEqual(blocking_unsupported(["conflicting-octave-shift::3"]), ["conflicting-octave-shift::3"])

    def test_missing_heads_add_one_deduplicated_warning(self):
        data = {"headCount": 5, "notes": [{}, {}, {}], "warnings": ["unresolved-rhythm:2"]}
        self.assertEqual(record_unrecognized(data), 2)
        self.assertEqual(record_unrecognized(data), 2)
        self.assertEqual(data["warnings"], ["unresolved-rhythm:2", "unrecognized-head:2"])

    def test_note_count_above_head_count_is_rejected(self):
        with self.assertRaises(ValueError):
            record_unrecognized({"headCount": 1, "notes": [{}, {}]})

    def test_unrecognized_warning_is_replaced_when_count_changes(self):
        data = {"headCount": 5, "notes": [{}, {}], "warnings": ["unresolved-rhythm:2", "unrecognized-head:1"]}
        record_unrecognized(data)
        self.assertEqual(data["warnings"], ["unresolved-rhythm:2", "unrecognized-head:3"])

    def test_drop_heads_removes_only_requested_ids(self):
        data = {"headCount": 3, "notes": [{"interId": 1}, {"interId": 2}, {"interId": 3}]}
        self.assertEqual(drop_heads(data, [2]), 1)
        self.assertEqual([note["interId"] for note in data["notes"]], [1, 3])


if __name__ == "__main__":
    unittest.main()
