"""
load_test.py - many clients at once, then check the board is still correct

Author:  Bhuvana Kanakam (bkanakam)
Team:    404NotFound (Ayush Jain, Bhuvana Kanakam, Prithvi Sunilkumar)
Course:  95-895 Python Systems Fundamentals, Fall 2026, Mini 2
Part of: M3 Concurrent

Start the server first, then run:   python load_test.py
Options:  --clients 25   --runs 1   --host 127.0.0.1   --port 5050

What it does, on the "Load Test Board" (data/load_test_board.json):
  Test 1  Every client claims the SAME item at the same moment.
          Our invariant says an item has at most one owner, so exactly one
          claim may succeed and every other client must get AlreadyClaimedError.
  Test 2  Every client moves a DIFFERENT item into "Slots" (limit 5) at the
          same moment. Exactly 5 moves may succeed; the rest must get
          StageFullError, and Slots must never hold more than 5 items.

After each test it reads the board back from the server and checks that the
saved state matches the replies the clients got: no claim or move that was
reported as successful may be missing, and no rule may be broken. It prints
the counts and PASS or FAIL, and exits with 0 only if every run passed.

Like client.py, this file only talks to the server through protocol.py
requests. It never imports Board or opens the data files.

AI use: I used Claude to help structure this file. I reviewed and ran it
and can explain all of it. Cited in the README.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field

import protocol
from client import GiraffeClient, ServerConnectionError

BOARD = "Load Test Board"
WAITING, SLOTS, DONE = "Waiting", "Slots", "Done"
MIN_CLIENTS = 20          # the project guide asks for at least 20
START_TIMEOUT = 15        # seconds to wait for every client to connect


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

@dataclass
class Outcome:
    """What one client asked for and what the server answered."""
    client: int
    request: dict
    reply: dict | None = None
    connection_error: str | None = None

    @property
    def ok(self) -> bool:
        return self.reply is not None and self.reply.get("ok") is True

    @property
    def error_name(self) -> str:
        if self.connection_error is not None:
            return "ConnectionError"
        return "" if self.ok else self.reply.get("error", "?")


@dataclass
class TestResult:
    title: str
    outcomes: list[Outcome]
    checks: list[tuple[bool, str]] = field(default_factory=list)

    def check(self, passed: bool, text: str) -> None:
        self.checks.append((passed, text))

    @property
    def passed(self) -> bool:
        return all(ok for ok, _ in self.checks)

    @property
    def succeeded(self) -> list[Outcome]:
        return [o for o in self.outcomes if o.ok]

    def summary(self) -> str:
        rejected = Counter(o.error_name for o in self.outcomes if not o.ok)
        detail = ", ".join(f"{name} {count}" for name, count in sorted(rejected.items()))
        return (f"succeeded {len(self.succeeded)}, rejected "
                f"{sum(rejected.values())}" + (f" ({detail})" if detail else ""))


# ---------------------------------------------------------------------------
# Talking to the server
# ---------------------------------------------------------------------------

def setup_request(host: str, port: int, action: str, **fields) -> dict:
    """One request on its own connection, for setup and checking. Must succeed."""
    client = GiraffeClient(host, port)
    client.connect()
    try:
        reply = client.request(action, **fields)
    finally:
        client.close()
    if not reply.get("ok"):
        raise RuntimeError(f"setup step {action} failed: "
                           f"{reply.get('error')}: {reply.get('message')}")
    return reply["data"]


def fire_together(host: str, port: int, requests: list[dict]) -> list[Outcome]:
    """Send every request from its own client thread at (almost) the same moment.

    Each thread connects first and then waits at a Barrier. When the last
    client has connected, the barrier opens and they all send at once, which
    is what makes a race possible on a server without locks.
    """
    outcomes = [Outcome(client=i, request=req) for i, req in enumerate(requests)]
    barrier = threading.Barrier(len(requests))

    def run_client(outcome: Outcome) -> None:
        client = GiraffeClient(host, port, timeout=START_TIMEOUT)
        try:
            client.connect()
            barrier.wait(timeout=START_TIMEOUT)
            fields = {k: v for k, v in outcome.request.items() if k != "action"}
            outcome.reply = client.request(outcome.request["action"], **fields)
        except threading.BrokenBarrierError:
            outcome.connection_error = "another client never connected"
        except ServerConnectionError as e:
            outcome.connection_error = str(e)
            barrier.abort()  # don't leave the others waiting forever
        finally:
            client.close()

    threads = [threading.Thread(target=run_client, args=(o,)) for o in outcomes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return outcomes


def items_by_id(board: dict) -> dict[str, dict]:
    return {item["item_id"]: item for item in board["items"]}


def check_board_rules(result: TestResult, board: dict) -> None:
    """The invariant on the whole saved board, after the clients are done."""
    members = {user["user_id"] for user in board["users"]}
    for stage in board["stages"]:
        count = sum(item["stage"] == stage["name"] for item in board["items"])
        if stage["limit"] is not None:
            result.check(count <= stage["limit"],
                         f'"{stage["name"]}" holds {count}, limit {stage["limit"]}')
    owners_ok = all(item["owner"] is None or item["owner"] in members
                    for item in board["items"])
    result.check(owners_ok, "every owner is a board member")


# ---------------------------------------------------------------------------
# The two tests
# ---------------------------------------------------------------------------

def test_double_claim(host: str, port: int, clients: int, run_id: str,
                      users: list[str]) -> TestResult:
    item_id = f"claim-{run_id}"
    setup_request(host, port, "add_item", board=BOARD, item={
        "kind": "task", "item_id": item_id, "title": "Everyone wants this",
        "points": 1, "stage": WAITING})

    requests = [protocol.make_request("claim", board=BOARD, item_id=item_id,
                                      user_id=users[i % len(users)])
                for i in range(clients)]
    result = TestResult(f'{clients} clients claim the same item ({item_id})',
                        fire_together(host, port, requests))

    winners = result.succeeded
    result.check(len(winners) == 1,
                 f"exactly one claim succeeded (got {len(winners)})")
    others_ok = all(o.error_name == "AlreadyClaimedError"
                    for o in result.outcomes if not o.ok)
    result.check(others_ok, "every other client got AlreadyClaimedError")

    board = setup_request(host, port, "get_board", board=BOARD)
    saved = items_by_id(board)[item_id]
    winner_ids = {o.request["user_id"] for o in winners}
    result.check(saved["owner"] in winner_ids and len(winners) == 1,
                 f"saved owner {saved['owner']!r} is the client that was told it won")
    owner_changes = sum(entry.startswith("owner set to") for entry in saved["history"])
    result.check(owner_changes == 1,
                 f"history shows the owner set once (got {owner_changes})")
    check_board_rules(result, board)
    return result


def test_stage_limit(host: str, port: int, clients: int, run_id: str) -> TestResult:
    board = setup_request(host, port, "get_board", board=BOARD)
    limit = next(s["limit"] for s in board["stages"] if s["name"] == SLOTS)

    # Empty "Slots" from earlier runs, so every run starts with `limit` free places.
    for item in board["items"]:
        if item["stage"] == SLOTS:
            setup_request(host, port, "move", board=BOARD,
                          item_id=item["item_id"], stage=DONE)

    item_ids = [f"slot-{run_id}-{i:02d}" for i in range(clients)]
    for item_id in item_ids:
        setup_request(host, port, "add_item", board=BOARD, item={
            "kind": "task", "item_id": item_id, "title": "Wants a slot",
            "points": 1, "stage": WAITING})

    requests = [protocol.make_request("move", board=BOARD, item_id=item_id, stage=SLOTS)
                for item_id in item_ids]
    result = TestResult(f'{clients} clients move different items into "{SLOTS}" '
                        f"(limit {limit})", fire_together(host, port, requests))

    expected = min(limit, clients)
    result.check(len(result.succeeded) == expected,
                 f"{expected} moves succeeded (got {len(result.succeeded)})")
    others_ok = all(o.error_name == "StageFullError"
                    for o in result.outcomes if not o.ok)
    result.check(others_ok, "every other client got StageFullError")

    board = setup_request(host, port, "get_board", board=BOARD)
    in_slots = {item["item_id"] for item in board["items"] if item["stage"] == SLOTS}
    told_ok = {o.request["item_id"] for o in result.succeeded}
    lost = told_ok - in_slots
    result.check(not lost, "every move reported as successful is saved"
                 + (f" (lost: {', '.join(sorted(lost))})" if lost else ""))
    result.check(in_slots <= told_ok,
                 f'"{SLOTS}" only holds items whose move succeeded')
    check_board_rules(result, board)
    return result


# ---------------------------------------------------------------------------
# Running and reporting
# ---------------------------------------------------------------------------

def connection_note(result: TestResult) -> str | None:
    """Explain connection errors, which usually mean the server isn't threaded."""
    failed = [o for o in result.outcomes if o.connection_error is not None]
    if not failed:
        return None
    return (f"{len(failed)} clients could not connect or got no answer "
            f"(first: {failed[0].connection_error}). A server that handles one "
            f"client at a time can't serve them all at once.")


def print_result(number: int, result: TestResult) -> None:
    print(f"\nTest {number}: {result.title}")
    print(f"  {result.summary()}")
    note = connection_note(result)
    if note:
        print(f"  note: {note}")
    for passed, text in result.checks:
        print(f"  [{'PASS' if passed else 'FAIL'}] {text}")


def run_once(host: str, port: int, clients: int, verbose: bool) -> bool:
    run_id = uuid.uuid4().hex[:6]   # fresh item IDs, so runs never collide
    board = setup_request(host, port, "get_board", board=BOARD)
    users = [user["user_id"] for user in board["users"]]

    started = time.perf_counter()
    results = [test_double_claim(host, port, clients, run_id, users),
               test_stage_limit(host, port, clients, run_id)]
    elapsed = time.perf_counter() - started

    if verbose:
        for number, result in enumerate(results, start=1):
            print_result(number, result)
    passed = all(r.passed for r in results)
    if verbose:
        print(f"\nResult: {'PASS' if passed else 'FAIL'} "
              f"({2 * clients} concurrent requests in {elapsed:.2f}s)")
    else:
        print(f"  {'PASS' if passed else 'FAIL'}  claim: {results[0].summary()} | "
              f"slots: {results[1].summary()}")
        notes = {n for n in map(connection_note, results) if n}
        for note in notes:
            print(f"        note: {note}")
    return passed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Giraffe load and correctness test")
    parser.add_argument("--host", default=protocol.DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=protocol.DEFAULT_PORT)
    parser.add_argument("--clients", type=int, default=25,
                        help=f"clients per test (at least {MIN_CLIENTS})")
    parser.add_argument("--runs", type=int, default=1,
                        help="repeat the tests, e.g. to count how often a race shows up")
    args = parser.parse_args(argv)
    if args.clients < MIN_CLIENTS:
        parser.error(f"--clients must be at least {MIN_CLIENTS}")
    if args.runs < 1:
        parser.error("--runs must be at least 1")

    print(f"Giraffe load test: {args.clients} clients against "
          f"{args.host}:{args.port}, {args.runs} run(s)")
    try:
        passes = []
        for run in range(1, args.runs + 1):
            if args.runs > 1:
                print(f"Run {run}:", end="")
            passes.append(run_once(args.host, args.port, args.clients,
                                   verbose=args.runs == 1))
    except ServerConnectionError as e:
        print(f"Error: {e}. Start the server first: python server.py")
        return 2
    except (RuntimeError, KeyError, StopIteration) as e:
        print(f"Error: the load test board is not set up as expected ({e}). "
              f"Check data/load_test_board.json.")
        return 2

    if args.runs > 1:
        failed = passes.count(False)
        print(f"\nInvariant held in {passes.count(True)} of {args.runs} runs; "
              f"broken in {failed}.")
        print(f"Result: {'PASS' if failed == 0 else 'FAIL'}")
    return 0 if all(passes) else 1


if __name__ == "__main__":
    sys.exit(main())
