"""
m3-demo.py - one hard-coded M3 correctness and race demonstration.

Run the safe version:
    python m3-demo.py

Run the intentionally unsafe depth demonstration:
    python m3-demo.py --no-lock

The script starts the real Giraffe TCP server on a temporary copy of the
load-test board. It launches 25 clients concurrently for two conflicts:
everyone claims one item, then everyone moves a different item into a stage
with a limit of five. It prints success/rejection counts, checks that the
saved state matches successful replies, checks the M0 invariants, and prints
PASS or FAIL.
"""

from __future__ import annotations

import argparse
import contextlib
import shutil
import tempfile
import threading
import uuid
from pathlib import Path

from client import GiraffeClient, ServerConnectionError
from server import BoardStore, GiraffeServer


CLIENTS = 25
BOARD = "Load Test Board"
WAITING = "Waiting"
SLOTS = "Slots"
DONE = "Done"
DATA_DIRECTORY = Path(__file__).resolve().parent / "data"


def request(host: str, port: int, action: str, **fields) -> dict:
    client = GiraffeClient(host, port, timeout=10)
    client.connect()
    try:
        return client.request(action, **fields)
    finally:
        client.close()


def fire(host: str, port: int, requests: list[dict]) -> list[dict | None]:
    """Send every request from its own client thread at the same moment."""
    gate = threading.Barrier(len(requests))
    replies: list[dict | None] = [None] * len(requests)

    def one(number: int, message: dict) -> None:
        client = GiraffeClient(host, port, timeout=10)
        try:
            client.connect()
            gate.wait(timeout=10)
            fields = {key: value for key, value in message.items()
                      if key != "action"}
            replies[number] = client.request(message["action"], **fields)
        except (ServerConnectionError, threading.BrokenBarrierError) as error:
            replies[number] = {
                "ok": False,
                "error": type(error).__name__,
                "message": str(error),
            }
            gate.abort()
        finally:
            client.close()

    threads = [threading.Thread(target=one, args=(number, message))
               for number, message in enumerate(requests)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    return replies


def setup(host: str, port: int, action: str, **fields) -> dict:
    reply = request(host, port, action, **fields)
    if not reply.get("ok"):
        raise RuntimeError(f"setup {action} failed: {reply}")
    return reply["data"]


def check_invariant(board: dict) -> list[str]:
    problems: list[str] = []
    members = {user["user_id"] for user in board["users"]}
    for stage in board["stages"]:
        count = sum(item["stage"] == stage["name"] for item in board["items"])
        if stage["limit"] is not None and count > stage["limit"]:
            problems.append(f"{stage['name']} has {count}; limit is {stage['limit']}")
    for item in board["items"]:
        if item["owner"] is not None and item["owner"] not in members:
            problems.append(f"{item['item_id']} has invalid owner {item['owner']!r}")
    return problems


def run_demo(no_lock: bool) -> bool:
    mode = "NO LOCKS (unsafe race demo)" if no_lock else "LOCKS ON"
    run_id = uuid.uuid4().hex[:8]
    tempdir = tempfile.TemporaryDirectory(prefix="giraffe-m3-demo-")
    folder = Path(tempdir.name)
    shutil.copy2(DATA_DIRECTORY / "load_test_board.json",
                 folder / "load_test_board.json")
    store = BoardStore(folder)
    if no_lock:
        store.locks = {name: contextlib.nullcontext()
                       for name in store.boards}
    server = GiraffeServer(("127.0.0.1", 0), store)
    server_thread = threading.Thread(target=server.serve_forever,
                                     name="m3-demo-server", daemon=True)
    server_thread.start()
    host, port = server.server_address

    try:
        board = setup(host, port, "get_board", board=BOARD)
        users = [user["user_id"] for user in board["users"]]
        print(f"M3 demo: {mode}")
        print(f"Concurrent server: {CLIENTS} client threads on {host}:{port}")

        claim_id = f"m3-claim-{run_id}"
        setup(host, port, "add_item", board=BOARD, item={
            "kind": "task", "item_id": claim_id,
            "title": "Everyone claims this item", "points": 1,
            "stage": WAITING,
        })
        claim_requests = [{
            "action": "claim", "board": BOARD, "item_id": claim_id,
            "user_id": users[number % len(users)],
        } for number in range(CLIENTS)]
        claim_replies = fire(host, port, claim_requests)
        claim_successes = [reply for reply in claim_replies
                           if reply and reply.get("ok")]
        claim_rejected = [reply for reply in claim_replies
                          if not reply or not reply.get("ok")]
        print(f"\nConflict 1: same claim")
        print(f"  succeeded: {len(claim_successes)}")
        print(f"  rejected:  {len(claim_rejected)}")

        move_ids = [f"m3-slot-{run_id}-{number:02d}"
                    for number in range(CLIENTS)]
        for item_id in move_ids:
            setup(host, port, "add_item", board=BOARD, item={
                "kind": "task", "item_id": item_id,
                "title": "Competing for a slot", "points": 1,
                "stage": WAITING,
            })
        move_requests = [{
            "action": "move", "board": BOARD, "item_id": item_id,
            "stage": SLOTS,
        } for item_id in move_ids]
        move_replies = fire(host, port, move_requests)
        move_successes = [reply for reply in move_replies
                          if reply and reply.get("ok")]
        move_rejected = [reply for reply in move_replies
                         if not reply or not reply.get("ok")]
        print(f"\nConflict 2: stage limit of five")
        print(f"  succeeded: {len(move_successes)}")
        print(f"  rejected:  {len(move_rejected)}")

        final_board = setup(host, port, "get_board", board=BOARD)
        by_id = {item["item_id"]: item for item in final_board["items"]}
        winner_ids = {claim_requests[number]["user_id"]
                      for number, reply in enumerate(claim_replies)
                      if reply and reply.get("ok")}
        claim_item = by_id[claim_id]
        slots = {item_id for item_id in move_ids
                 if by_id[item_id]["stage"] == SLOTS}
        successful_move_ids = {move_ids[number]
                               for number, reply in enumerate(move_replies)
                               if reply and reply.get("ok")}
        problems = check_invariant(final_board)
        checks = [
            (len(claim_successes) == 1,
             f"same claim has exactly one winner (got {len(claim_successes)})"),
            (claim_item["owner"] in winner_ids,
             "saved owner matches the client told it won"),
            (len(slots) <= 5, f"Slots contains {len(slots)} items (limit 5)"),
            (successful_move_ids <= slots,
             "every successful move is present in the saved board"),
            (not problems, "M0 invariant holds"),
        ]
        print("\nCorrectness checks:")
        for passed, message in checks:
            print(f"  [{'PASS' if passed else 'FAIL'}] {message}")
        passed = all(ok for ok, _ in checks)
        print(f"\nResult: {'PASS' if passed else 'FAIL'}")
        if no_lock:
            print("Note: a FAIL here is the expected unsafe-race demonstration;")
            print("      timing determines whether the race appears on a run.")
        return passed
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)
        tempdir.cleanup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the hard-coded M3 demo")
    parser.add_argument("--no-lock", action="store_true",
                        help="disable board locks for the race demonstration")
    args = parser.parse_args(argv)
    try:
        passed = run_demo(args.no_lock)
    except (RuntimeError, ServerConnectionError, KeyError, StopIteration) as error:
        print(f"M3 demo error: {error}")
        return 2
    return 0 if passed or args.no_lock else 1


if __name__ == "__main__":
    raise SystemExit(main())
