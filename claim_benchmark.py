"""Reproducible claims-only correctness benchmark using real TCP clients.

This supplemental benchmark uses a fresh temporary board and the existing
GiraffeServer. It does not touch data/ or replace the original M3 load test.
The default workload is 50 persistent clients, 20 synchronized rounds, and
five fresh items per round, with ten clients contending for each item.

Added with Codex assistance as a new validation run; not a recovered historical
benchmark. Results describe this workload, not a proof of all thread schedules.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import protocol
from board import Board, load_board
from client import GiraffeClient
from items import Task, User, WorkflowStage
from server import BoardStore, GiraffeServer

BOARD = "Claims Benchmark"
STAGE = "Waiting"
TIMEOUT = 15


def validate_config(clients: int, rounds: int, contenders: int) -> None:
    if clients < 2 or rounds < 1 or contenders < 2:
        raise ValueError("need at least 2 clients, 1 round, and 2 contenders")
    if clients % contenders:
        raise ValueError("clients must be divisible by contenders")


def item_id(round_index: int, group: int) -> str:
    return f"r{round_index:04d}-g{group:03d}"


def write_fixture(folder: Path, clients: int, rounds: int,
                  contenders: int) -> Path:
    board = Board(BOARD)
    board.add_stage(WorkflowStage(STAGE))
    for index in range(clients):
        board.add_user(User(f"u{index:03d}", f"Client {index}"))
    for round_index in range(rounds):
        for group in range(clients // contenders):
            ident = item_id(round_index, group)
            board.add_item(Task(ident, ident, points=1, stage=STAGE))
    # Validate that a final board snapshot fits the protocol before running.
    # One owner and one history entry will be added per item on a correct run.
    snapshot = protocol.board_to_dict(board)
    for item in snapshot["items"]:
        item["owner"] = f"u{clients - 1:03d}"
        item["history"] = [f"owner set to u{clients - 1:03d}"]
    protocol.encode(protocol.ok_response(snapshot))
    path = folder / "claims.json"
    board.save(str(path))
    return path


def fire_claims(host: str, port: int, clients: int, rounds: int,
                contenders: int) -> tuple[list[dict], list[str]]:
    """Keep one connection per client; synchronize the start of every round."""
    barrier = threading.Barrier(clients, timeout=TIMEOUT)
    records: list[list[dict]] = [[] for _ in range(clients)]
    errors: list[list[str]] = [[] for _ in range(clients)]

    def worker(index: int) -> None:
        client = GiraffeClient(host, port, timeout=TIMEOUT)
        try:
            client.connect()
            for round_index in range(rounds):
                barrier.wait()
                ident = item_id(round_index, index // contenders)
                record = {"client": index, "user_id": f"u{index:03d}",
                          "item_id": ident, "reply": None}
                records[index].append(record)
                record["reply"] = client.request(
                    "claim", board=BOARD, item_id=ident,
                    user_id=record["user_id"])
        except Exception as error:
            # Abort peers so connection/protocol failures cannot hang a round
            # or silently count as expected business rejections.
            errors[index].append(f"client {index}: {type(error).__name__}: {error}")
            barrier.abort()
        finally:
            client.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(clients)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return [r for group in records for r in group], [e for group in errors for e in group]


def assess(records: list[dict], errors: list[str], snapshot: dict,
           disk_snapshot: dict, clients: int, rounds: int,
           contenders: int) -> dict:
    """Check per-item winners AND state; aggregate totals alone can hide loss."""
    checks: list[dict] = []

    def check(name: str, passed: bool) -> None:
        checks.append({"name": name, "passed": bool(passed)})

    expected_items = {item_id(r, g) for r in range(rounds)
                      for g in range(clients // contenders)}
    attempted = clients * rounds
    accepted = [r for r in records if (r["reply"] or {}).get("ok") is True]
    rejected = Counter((r["reply"] or {}).get("error", "MissingReply")
                       for r in records if (r["reply"] or {}).get("ok") is not True)
    check("all claim attempts completed", len(records) == attempted and
          all(r["reply"] is not None for r in records))
    check("no client or transport errors", not errors)
    check("one accepted claim per item in total", len(accepted) == len(expected_items))
    check("only expected business rejections", rejected ==
          Counter({"AlreadyClaimedError": attempted - len(expected_items)}))
    check("only scheduled item IDs requested",
          {r["item_id"] for r in records} == expected_items)
    saved = {item["item_id"]: item for item in snapshot["items"]}
    check("snapshot contains each expected item once",
          set(saved) == expected_items and len(saved) == len(snapshot["items"]))
    members = {u["user_id"] for u in snapshot["users"]}
    check("all owners are board members",
          all(item["owner"] in members for item in saved.values()))
    check("disk reload matches server snapshot", disk_snapshot == snapshot)
    item_results = []
    for ident in sorted(expected_items):
        requests = [r for r in records if r["item_id"] == ident]
        winners = [r for r in requests if (r["reply"] or {}).get("ok") is True]
        item = saved.get(ident, {})
        check(f"{ident}: all contenders attempted once",
              len(requests) == contenders and
              len({r["user_id"] for r in requests}) == contenders)
        check(f"{ident}: exactly one winner", len(winners) == 1)
        check(f"{ident}: saved owner matches successful reply",
              len(winners) == 1 and item.get("owner") == winners[0]["user_id"])
        check(f"{ident}: owner recorded exactly once",
              len(winners) == 1 and item.get("history") ==
              [f"owner set to {winners[0]['user_id']}"])
        check(f"{ident}: successful payload matches saved item",
              len(winners) == 1 and winners[0]["reply"].get("data") == item)
        item_results.append({
            "item_id": ident, "attempts": len(requests),
            "accepted_users": [r["user_id"] for r in winners],
            "rejections": dict(Counter((r["reply"] or {}).get("error", "MissingReply")
                               for r in requests if (r["reply"] or {}).get("ok") is not True)),
            "saved_owner": item.get("owner"),
            "saved_history": item.get("history"),
        })
    failed = [c["name"] for c in checks if not c["passed"]]
    return {"passed": not failed, "claims_attempted": len(records),
            "accepted": len(accepted), "rejected": dict(rejected),
            "checks_total": len(checks), "failed_checks": failed,
            "client_errors": errors, "items": item_results}


def run_once(clients: int, rounds: int, contenders: int,
             no_lock: bool = False) -> dict:
    validate_config(clients, rounds, contenders)
    with tempfile.TemporaryDirectory(prefix="giraffe-claims-") as folder:
        path = write_fixture(Path(folder), clients, rounds, contenders)
        store = BoardStore(Path(folder))
        if no_lock:
            # Match server.py --no-lock for this isolated comparison only.
            store.locks = {name: contextlib.nullcontext() for name in store.boards}
        with GiraffeServer(("127.0.0.1", 0), store) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                started = time.perf_counter()
                records, errors = fire_claims(host, port, clients, rounds, contenders)
                elapsed = time.perf_counter() - started
                observer = GiraffeClient(host, port, timeout=TIMEOUT)
                try:
                    observer.connect()
                    reply = observer.request("get_board", board=BOARD)
                    if reply.get("ok") is not True:
                        raise RuntimeError(f"snapshot request failed: {reply}")
                    snapshot = reply["data"]
                finally:
                    observer.close()
                disk_snapshot = protocol.board_to_dict(load_board(str(path)))
                result = assess(records, errors, snapshot, disk_snapshot,
                                clients, rounds, contenders)
                result["elapsed_seconds"] = round(elapsed, 6)
                return result
            finally:
                server.shutdown()
                thread.join(timeout=TIMEOUT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, default=50)
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--contenders", type=int, default=10,
                        help="clients competing for each item in a round")
    parser.add_argument("--repeats", type=int, default=1,
                        help="independent runs, each with a fresh temporary board")
    parser.add_argument("--no-lock", action="store_true",
                        help="isolated negative control; a detected race exits 1")
    parser.add_argument("--output", type=Path, help="save machine-readable results")
    args = parser.parse_args(argv)
    try:
        validate_config(args.clients, args.rounds, args.contenders)
        if args.repeats < 1:
            raise ValueError("repeats must be at least 1")
    except ValueError as error:
        parser.error(str(error))
    root = Path(__file__).resolve().parent
    report = {
        "schema_version": 1,
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "provenance": "New validation run; not a recovered historical result.",
        "environment": {"python": platform.python_version(),
                        "system": platform.system(), "release": platform.release(),
                        "machine": platform.machine(), "cpu_count": os.cpu_count()},
        "source_sha256": {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                          for name in ("claim_benchmark.py", "server.py", "board.py",
                                       "items.py", "errors.py", "client.py", "protocol.py")},
        "configuration": {"clients": args.clients, "rounds": args.rounds,
                          "contenders_per_item": args.contenders,
                          "items": args.rounds * (args.clients // args.contenders),
                          "claims_per_run": args.clients * args.rounds,
                          "repeats": args.repeats, "locks_enabled": not args.no_lock,
                          "transport": "TCP loopback; one persistent connection per client"},
        "runs": [],
    }
    exit_code = 0
    try:
        for index in range(args.repeats):
            result = run_once(args.clients, args.rounds, args.contenders, args.no_lock)
            report["runs"].append(result)
            print(f"Run {index + 1}: {'PASS' if result['passed'] else 'FAIL'} | "
                  f"claims {result['claims_attempted']} | accepted {result['accepted']} | "
                  f"rejected {sum(result['rejected'].values())} | "
                  f"failed checks {len(result['failed_checks'])}", flush=True)
            if not result["passed"]:
                exit_code = 1
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
        print(report["error"], file=sys.stderr)
        exit_code = 2
    report["passed"] = exit_code == 0
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
