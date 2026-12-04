"""Checks that the new benchmark detects bad state, not just good counts."""

import contextlib
import copy
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import claim_benchmark as benchmark


class TestClaimBenchmark(unittest.TestCase):
    def fixture(self):
        item = {"item_id": "r0000-g000", "owner": "u000",
                "history": ["owner set to u000"]}
        snapshot = {"items": [item], "users": [{"user_id": "u000"}, {"user_id": "u001"}]}
        records = [
            {"user_id": "u000", "item_id": item["item_id"],
             "reply": {"ok": True, "data": copy.deepcopy(item)}},
            {"user_id": "u001", "item_id": item["item_id"],
             "reply": {"ok": False, "error": "AlreadyClaimedError"}},
        ]
        return records, snapshot

    def test_correct_counts_and_state_pass(self):
        records, snapshot = self.fixture()
        result = benchmark.assess(records, [], snapshot, snapshot, 2, 1, 2)
        self.assertTrue(result["passed"], result["failed_checks"])

    def test_matching_totals_do_not_hide_lost_owner(self):
        records, snapshot = self.fixture()
        snapshot["items"][0]["owner"] = "u001"
        result = benchmark.assess(records, [], snapshot, snapshot, 2, 1, 2)
        self.assertEqual(result["accepted"], 1)
        self.assertFalse(result["passed"])
        self.assertIn("r0000-g000: saved owner matches successful reply",
                      result["failed_checks"])

    def test_disk_mismatch_and_transport_errors_fail(self):
        records, snapshot = self.fixture()
        disk = copy.deepcopy(snapshot)
        disk["items"][0]["owner"] = None
        result = benchmark.assess(records, ["timeout"], snapshot, disk, 2, 1, 2)
        self.assertIn("disk reload matches server snapshot", result["failed_checks"])
        self.assertIn("no client or transport errors", result["failed_checks"])

    def test_duplicate_success_is_detected(self):
        records, snapshot = self.fixture()
        records[1]["reply"] = copy.deepcopy(records[0]["reply"])
        result = benchmark.assess(records, [], snapshot, snapshot, 2, 1, 2)
        self.assertFalse(result["passed"])
        self.assertIn("r0000-g000: exactly one winner", result["failed_checks"])

    def test_unexpected_rejection_is_not_an_expected_conflict(self):
        records, snapshot = self.fixture()
        records[1]["reply"]["error"] = "InvalidBoardError"
        result = benchmark.assess(records, [], snapshot, snapshot, 2, 1, 2)
        self.assertIn("only expected business rejections", result["failed_checks"])

    def test_real_tcp_server_and_fresh_board_on_repeated_invocation(self):
        for _ in range(2):
            result = benchmark.run_once(clients=4, rounds=3, contenders=2)
            self.assertTrue(result["passed"], result["failed_checks"])
            self.assertEqual(result["claims_attempted"], 12)
            self.assertEqual(result["accepted"], 6)
            self.assertEqual(result["rejected"], {"AlreadyClaimedError": 6})

    def test_invalid_workload_is_rejected_before_running(self):
        for args in (["--clients", "51"], ["--rounds", "0"], ["--repeats", "0"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    benchmark.main(args)
                self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
