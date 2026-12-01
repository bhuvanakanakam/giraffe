# Concept map: load_test.py

**Author:** Bhuvana Kanakam (bkanakam)
**Team:** 404NotFound
**Milestone:** M3 Concurrent
**File:** `load_test.py` (332 lines), with `data/load_test_board.json`; tested by `tests/test_load_test.py` (127 lines)
**AI assistance:** Claude helped structure this file, its tests and this concept map. I reviewed and ran all of it and can explain every line.

`load_test.py` is the M3 load and correctness script. It starts 25 clients at the same moment, all doing conflicting operations, counts how many succeeded and how many were rejected, then reads the board back from the server and checks that the saved state matches those replies and that our invariant still holds. It prints PASS or FAIL. With `--runs N` it repeats the tests and reports in how many runs the invariant broke, which is how we show the race when the server's lock is turned off.

Requirement numbers (M3-R1 to M3-R6) follow the M3 section of the project guide. Line numbers match the version submitted with M3.

---

## Summary table

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| M3-R4 · 20+ clients at the same time | load_test.py: 47-48, 116-146 | Every client runs in its own thread with its own TCP connection. Each one connects first and waits at a `threading.Barrier`; when the last client has connected, they all send at once. Without the barrier, clients would start one after another and a race could hide. |
| M3-R4 · Conflicting operations, test 1: same item | load_test.py: 170-199 | All 25 clients claim one fresh item. Our invariant says an item has at most one owner, so exactly one claim may succeed and every other client must get `AlreadyClaimedError`. |
| M3-R4 · Conflicting operations, test 2: limited column | load_test.py: 202-239 | 25 clients each move a different item into "Slots", which has a limit of 5. Exactly 5 moves may succeed and the rest must get `StageFullError`. This tests our second invariant: no column holds more than its limit. |
| M3-R4 · Saved state matches the replies | load_test.py: 191-197, 230-237 | After the clients finish, the script reads the board back with `get_board` and compares it to what each client was told. A claim's saved owner must be the one winner, and every move reported as successful must be in "Slots". A lost update, where a client was told "ok" but its change was overwritten, fails here. |
| M3-R4 · Invariant still holds | load_test.py: 153-163 | `check_board_rules()` checks the whole saved board: no column with a limit holds more than its limit, and every owner is a board member. |
| M3-R4 · Counts and a clear PASS or FAIL | load_test.py: 56-95, 256-289, 328 | Each client's request and reply is kept as an `Outcome`. The script prints how many succeeded and how many were rejected, by error name, then every check with PASS or FAIL. It exits with 0 only if everything passed, so it can be used in scripts. |
| M3-R5 · Depth: reproducing the race | load_test.py: 266-267, 292-328 | `--runs N` repeats both tests with fresh item IDs and reports "Invariant held in X of N runs". Run against the server started with `--no-lock` to show the race, and without it to show the fix. Races aren't guaranteed to appear, which is why we count runs. |
| M2-R7 · Reuses the client layer | load_test.py: 42-43, 102-113 | Every request goes through Prithvi's `GiraffeClient` and `protocol.py`. The script never imports `Board` or opens a data file, so it tests the server exactly the way a real client would. |
| Own board, repeatable runs | data/load_test_board.json; load_test.py: 45, 205-216, 267 | The test uses its own board (30 test users, a 5-slot column), so it never changes the real chores and referral boards. Each run uses fresh item IDs and first empties "Slots", so it can be run any number of times. |

## Optional depth

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Dataclasses for results | load_test.py: 55-95 | `Outcome` and `TestResult` hold facts about a run with no rules of their own, the same reason `User` and `WorkflowStage` are dataclasses. |
| Clear message for a one-client server | load_test.py: 246-253 | Against the M2 server, which serves one client at a time, the first client holds the only connection while waiting for the others, so they time out. The script says so instead of only printing "ConnectionError". |
| Tests for the load test | tests/test_load_test.py: 1-127 | Unit tests for the counting and rule checks, the command-line limits, a "server not running" case, and an end-to-end run of 25 real clients against the real `GiraffeServer` with its locks, which must PASS twice and leave no `.tmp` files. |

---

## Results on the final server

`python server.py` (and `--no-lock`) in one terminal, `python load_test.py --runs 10` in another, Dec 1:

| Server | Result |
|---|---|
| Locks on | Invariant held in 10 of 10 runs: 1 claim and 5 moves succeeded every run |
| Locks off (`--no-lock`) | Invariant broken in 10 of 10 runs |

`m3-demo.py` (Ayush) is a one-command version of this test that starts its own server; it uses the same board and the same two conflicts.

## What the results looked like while building it

Measured on Nov 28 against test servers built on `server.py`'s `BoardStore`, 25 clients, 10 runs each.

| Server | Result | What went wrong |
|---|---|---|
| M2 server, one client at a time | FAIL | 25 connection errors. The first client waited at the barrier holding the only connection, so the others timed out. This is why M3 needs a thread per connection. |
| Threads, no lock | Broken in 10 of 10 runs | Up to 5 clients told they won the same claim. Successful moves lost from the saved board. Many `InvalidBoardError` replies, because two threads wrote the same `.tmp` save file at once. |
| Threads, one lock per board | Held in 10 of 10 runs | Exactly 1 claim and exactly 5 moves succeeded, and the saved board matched every reply. |

---

## Check-in and presentation talking points

1. **Why a barrier?** It makes all 25 requests leave at the same moment, so the server really has to handle them at the same time.
2. **Why check the saved board, not just the replies?** A race can tell two clients "ok" and then keep only one change. Comparing replies with the saved board catches that lost update.
3. **Why its own board?** So the test never changes the real boards, and can run again and again with fresh IDs.
4. **Why `--runs`?** A race depends on timing and doesn't happen every time, so we report how often it happened.
5. **What did the lock fix?** Without it, double claims, lost moves and broken saves in every run. With it, all 10 runs passed.
