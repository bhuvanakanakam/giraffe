"""
tests/test_load_test.py - checks for load_test.py

Author:  Bhuvana Kanakam (bkanakam)
Run from the project folder:  python -m unittest discover tests

AI use: I used Claude to help write these tests. I reviewed and ran all of
them and can explain each one. Cited in the README.
"""

import contextlib
import io
import os
import shutil
import socket
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import load_test  # noqa: E402
from load_test import Outcome, TestResult, check_board_rules, connection_note  # noqa: E402
from server import BoardStore, RequestHandler  # noqa: E402


def board(stages, items, users=("ana", "ben")):
    return {"name": "B", "users": [{"user_id": u, "name": u} for u in users],
            "stages": [{"name": n, "limit": l} for n, l in stages],
            "items": [{"item_id": i, "stage": s, "owner": o} for i, s, o in items]}


class TestOutcomes(unittest.TestCase):
    def test_ok_and_error_names(self):
        ok = Outcome(0, {}, reply={"ok": True, "data": {}})
        full = Outcome(1, {}, reply={"ok": False, "error": "StageFullError"})
        lost = Outcome(2, {}, connection_error="Server closed the connection")
        self.assertTrue(ok.ok)
        self.assertEqual(full.error_name, "StageFullError")
        self.assertFalse(lost.ok)
        self.assertEqual(lost.error_name, "ConnectionError")

    def test_summary_and_pass(self):
        result = TestResult("t", [
            Outcome(0, {}, reply={"ok": True}),
            Outcome(1, {}, reply={"ok": False, "error": "AlreadyClaimedError"}),
            Outcome(2, {}, reply={"ok": False, "error": "AlreadyClaimedError"}),
        ])
        self.assertEqual(result.summary(),
                         "succeeded 1, rejected 2 (AlreadyClaimedError 2)")
        result.check(True, "fine")
        self.assertTrue(result.passed)
        result.check(False, "broken")
        self.assertFalse(result.passed)

    def test_connection_note_only_when_needed(self):
        fine = TestResult("t", [Outcome(0, {}, reply={"ok": True})])
        self.assertIsNone(connection_note(fine))
        stuck = TestResult("t", [Outcome(0, {}, connection_error="timed out")])
        self.assertIn("one client at a time", connection_note(stuck))


class TestBoardRules(unittest.TestCase):
    def test_board_within_rules_passes(self):
        result = TestResult("t", [])
        check_board_rules(result, board([("Slots", 2), ("Done", None)],
                                         [("a", "Slots", "ana"), ("b", "Done", None)]))
        self.assertTrue(result.passed)

    def test_over_limit_fails(self):
        result = TestResult("t", [])
        check_board_rules(result, board([("Slots", 1)],
                                         [("a", "Slots", None), ("b", "Slots", None)]))
        self.assertFalse(result.passed)

    def test_owner_not_a_member_fails(self):
        result = TestResult("t", [])
        check_board_rules(result, board([("Slots", None)], [("a", "Slots", "mallory")]))
        self.assertFalse(result.passed)


class TestCommandLine(unittest.TestCase):
    def test_needs_at_least_20_clients(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            load_test.main(["--clients", "5"])

    def test_server_not_running(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            free_port = probe.getsockname()[1]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = load_test.main(["--port", str(free_port)])
        self.assertEqual(code, 2)
        self.assertIn("Start the server first", out.getvalue())


class LockedStore(BoardStore):
    """Test scaffolding: the M2 BoardStore with one lock per board."""

    def __init__(self, directory):
        super().__init__(directory)
        self.locks = {name: threading.Lock() for name in self.boards}

    def handle_request(self, message):
        lock = self.locks.get(message.get("board")) if isinstance(message, dict) else None
        if lock is None:
            return super().handle_request(message)
        with lock:
            return super().handle_request(message)


class ThreadedTestServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, store):
        self.store = store
        super().__init__(("127.0.0.1", 0), RequestHandler)


class TestAgainstLockedThreadedServer(unittest.TestCase):
    """End to end: 25 real clients against a threaded server with locks must PASS."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        shutil.copy(ROOT / "data" / "load_test_board.json", self.folder)
        self.server = ThreadedTestServer(LockedStore(Path(self.folder)))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.folder)

    def test_two_runs_pass(self):
        port = self.server.server_address[1]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = load_test.main(["--port", str(port), "--runs", "2"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("Invariant held in 2 of 2 runs", out.getvalue())
        self.assertFalse(any(name.endswith(".tmp") for name in os.listdir(self.folder)))


if __name__ == "__main__":
    unittest.main()
