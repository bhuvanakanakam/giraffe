"""Tests for the consolidated m3-demo.py invariant checker."""

import importlib.util
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("m3_demo", ROOT / "m3-demo.py")
m3_demo = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(m3_demo)


def board_with(*, over_limit: bool = False, bad_owner: bool = False) -> dict:
    items = [
        {"item_id": "c1", "stage": "Slots", "owner": "ana"},
        {"item_id": "c2", "stage": "Slots", "owner": "ana"},
    ]
    if over_limit:
        items.extend([
            {"item_id": "c3", "stage": "Slots", "owner": "ana"},
            {"item_id": "c4", "stage": "Slots", "owner": "ana"},
        ])
    if bad_owner:
        items[0]["owner"] = "not-a-member"
    return {
        "users": [{"user_id": "ana", "name": "Ana"}],
        "stages": [{"name": "Slots", "limit": 3}],
        "items": items,
    }


class TestM3Invariant(unittest.TestCase):
    def test_valid_board_has_no_problems(self):
        self.assertEqual(m3_demo.check_invariant(board_with()), [])

    def test_over_limit_is_reported(self):
        problems = m3_demo.check_invariant(board_with(over_limit=True))
        self.assertTrue(any("limit is 3" in problem for problem in problems))

    def test_non_member_owner_is_reported(self):
        problems = m3_demo.check_invariant(board_with(bad_owner=True))
        self.assertTrue(any("invalid owner" in problem for problem in problems))


class TestM3Runs(unittest.TestCase):
    # Author: Prithvi Sunilkumar. Lecture 9: one PASS proves nothing.
    def test_summary_counts_passes_and_fails(self):
        self.assertEqual(m3_demo.summarize([True, False, True]),
                         "PASS 2 of 3 runs, FAIL 1 of 3")

    def test_runs_must_be_positive(self):
        with self.assertRaises(SystemExit):
            m3_demo.main(["--runs", "0"])


if __name__ == "__main__":
    unittest.main()
