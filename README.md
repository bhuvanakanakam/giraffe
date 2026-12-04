# Giraffe

**Drive Link:** https://drive.google.com/drive/folders/19V1I15gNIKboDcfWgObn3jEGL1Yr4Cc8?usp=drive_link 

Giraffe is a customizable board system for organizing software sprints, shared household chores, and referral requests. Members define workflow columns (stages), add items, claim ownership, move items between columns, and comment on items. The board checks its rules before applying any change: **each item has at most one owner, and no column ever holds more items than its limit.**

The project was built in three milestones:

- **M1, domain model:** tasks, chores and referral requests share one abstract interface, a `Board` enforces the rules, and boards save to and load from JSON.
- **M2, networked:** the boards live on a TCP server. Clients send JSON requests, and only the server changes the boards.
- **M3, concurrent:** the server handles many clients at once, and one lock per board protects each check-then-change operation. A load test with 25 clients checks this under contention.

| | |
|---|---|
| **Team** | 404NotFound: Ayush Jain, Bhuvana Kanakam, Prithvi Sunilkumar |
| **Course** | 95-895 Python Systems Fundamentals, Fall 2026, Mini 2 |
| **Milestone** | M3 Concurrent System (builds on M1 and M2) |
| **Requires** | Python 3.9 or newer, standard library only, nothing to install |

## Contents

1. [How to run](#how-to-run)
2. [Design overview](#design-overview)
3. [Load test results](#load-test-results)
4. [Depth concept: reproducing the race](#depth-concept-reproducing-the-race)
5. [Protocol](#protocol)
6. [M3 concept map](#m3-concept-map)
7. [M2 concept map](#m2-concept-map)
8. [M1 concept map](#m1-concept-map)
9. [Class diagram](#class-diagram)
10. [Files](#files)
11. [Who built what](#who-built-what)
12. [AI use](#ai-use)

## How to run

All commands run from the `giraffe` folder.

### 1. Server and client

```
python server.py          # terminal 1
python client.py          # terminal 2 (open as many as you like)
```

The server loads every board in `data/` and listens on `127.0.0.1:5050`. The client lists the server's boards, then lets you claim, move and comment. Every action is a request to the server. A rejected action prints `Rejected: ...` and you keep going. If the server is not running, is too slow (5 seconds) or closes the connection, the client prints one `Error: ...` line and exits. Both programs accept `--host` and `--port`.

### 2. M3 load and correctness test

```
python server.py                         # terminal 1
python load_test.py --runs 10            # terminal 2
```

`load_test.py` is the M3 load and correctness script. Start `server.py` first, then it launches 25 clients at the same moment for two conflicts:

1. **Same item:** all 25 clients claim one item. Exactly 1 may win.
2. **Full column:** 25 clients move different items into `Slots`, which holds 5. At most 5 may succeed.

It prints the success and rejection counts, reads the board back, checks that it matches every successful reply, checks the invariant, and prints `Result: PASS` or `FAIL`. Races depend on timing and don't appear on every run, so `--runs N` repeats the test and reports how many runs passed.

### 3. Race demonstration

```
python server.py --no-lock              # terminal 1
python load_test.py --runs 10            # terminal 2
```

With locks on, the command should report `Invariant held in 10 of 10 runs` and `Result: PASS`. With `--no-lock`, it reports how many runs broke the invariant. Options: `--clients N` (at least 20, default 25), `--runs N`, `--host`, and `--port`. It exits with 0 only if every run passes.

### 4. M1 demo (no server)

```
python demo.py
```

Choose **1** for interactive mode or **2** for the prepared story (**0** exits).

- **Interactive:** pick a board (1 chores, 2 referrals), then claim, move or comment. Enter an item ID (such as `c1`), a user ID, a stage or a comment. Broken rules print as rejected actions. **0** goes back a menu. Changes stay in memory and are not saved.
- **Prepared story:** builds a chores board and a referral board, claims and moves items, adds a comment, and shows two rejected operations caught by name (`AlreadyClaimedError` for a double claim, `StageFullError` for a full "Accepted" column). It then saves each board to JSON, loads it back, and prints `loaded == original -> True`.

`python items.py` runs a small self-check of the item classes.

### 5. Browser view (optional)

```
python server.py          # terminal 1
python web_demo.py        # terminal 2, then open http://127.0.0.1:8000
```

`web_demo.py` is a Python-rendered page that shows a board as columns and sends normal requests (claim, move, comment, add) to the running `server.py`, so its changes go to the real JSON files. It needs no browser JavaScript. `--port` picks another web port. It is a convenience view; the race demo stays in `load_test.py`.

The page's look (in `web/styles.css`) was redesigned by Bhuvana to match the Giraffe brand: the Nunito font, the giraffe logo and wordmark in the header, a colored header for each column (Unclaimed, To Do, In Progress, Done), the four actions laid out as cards, and light and dark themes. Columns show `items/limit` when a column has a limit, and just the item count when it has none. The redesign is CSS only and changes no behavior.

### 6. Tests

```
python -m unittest discover tests
```

45 tests: protocol (21), client and safe save (8), server (3), load test (9) and web view (4). The load test's tests include 25 real clients against the real threaded server.

## Design overview

```
client.py / load_test.py / web_demo.py
        |  one JSON object per line over TCP (protocol.py)
        v
GiraffeServer  (ThreadingMixIn: one thread per client connection)
        |
        v
BoardStore.handle_request
        |  with self.locks[board_name]:      <- one lock per board
        |      read board -> copy -> apply Board rule -> save to disk -> swap in copy
        v
Board (board.py) -> BoardItem subclasses (items.py) -> GiraffeError family (errors.py)
```

The server owns a `BoardStore`, which loads each JSON board in `data/` at startup and remembers its file. `GiraffeServer` uses `ThreadingMixIn`, so every client connection gets its own handler thread. The store keeps **one lock per board**. A request that changes a board holds that board's lock for the whole read, copy, change, save and swap, so two clients can never both pass a rule check against the same old board. Clients on different boards never wait for each other. A change is saved to disk before the new board is published and before the client is told "ok", so a successful reply is always backed by the file.

Saving writes the JSON to a temporary file with its own unique name and swaps it in with `os.replace`, which happens in one step. A crash mid-save leaves the old board file whole.

### Critical sections

| Locked block | Why it needs protection |
|---|---|
| `server.py: 74-77` (`get_board`) | A read must not overlap another request swapping in its updated board. Holding the board's lock makes every reply a complete, consistent snapshot. |
| `server.py: 79-115` (copy, apply the change, check the reply size, save, swap in) | This is one read-modify-write. Without the lock, two threads copy the same old board, both pass the check (the item is free, the column has room), both are told "ok", and the later save overwrites the earlier one. Keeping it together gives exactly one winner and no lost updates. As a second safeguard, `Board.save()` gives every save its own temp file (`board.py: 336-343`), so two saves can never write into the same temp file. |

`list_boards` needs no lock, because the set of boards never changes while the server runs. Deadlock is not possible: each request takes exactly one lock and never waits for a second.

### Known limitations

- Boards load only when the server starts, so a new JSON file needs a restart.
- Clients on the same board take turns because of the lock. Clients on different boards don't.
- There is no unclaim, delete or edit over the network yet. `Board` supports delete and edit, but the protocol does not expose them.
- `--no-lock` turns correctness off on purpose and exists only for the race demonstration.
- The server keeps no login, so any client can act as any board member.

## Load test results

Run against the final threaded server with 25 clients per conflict.

| Server | Command | Result |
|---|---|---|
| Locks on | `python server.py`, then `python load_test.py --runs 10` | **PASS.** Invariant held in 10 of 10 runs; every run had 1 claim success and 5 move successes, with the remaining requests rejected. |
| Locks off | `python server.py --no-lock`, then `python load_test.py --runs 10` | **FAIL.** The race broke the invariant during the repeated runs; successful replies were lost or rejected with save errors. |

With the lock, the same claim has exactly one winner and the saved board matches every successful reply. Without it, threads read the same old board, all pass the rule check, and later saves overwrite earlier ones. Checking the saved board, not only the replies, is what catches those lost updates.

### Supplemental 50-client claims benchmark

`claim_benchmark.py` adds a reproducible claims-only workload. It starts the existing TCP server on loopback with a fresh temporary board, so no separate server is needed and the files in `data/` are untouched.

```bash
python claim_benchmark.py --clients 50 --rounds 20 --contenders 10 --repeats 3 --output claims_locks_on.json
python claim_benchmark.py --clients 50 --rounds 20 --contenders 10 --repeats 3 --no-lock --output claims_locks_off.json
```

The 50 clients keep separate TCP connections open across 20 rounds. A barrier releases the clients at the start of each round. Five fresh items are contested per round, with ten distinct clients competing for each item. This gives **1,000 claim attempts across 100 items per run**, with **100 accepted and 900 `AlreadyClaimedError` rejections expected**. The 1,000 requests are spread across rounds; they are not all simultaneous. Fixture creation and the final observation request are excluded from the claim count.

The checker verifies each item's winner, successful reply payload, saved owner, and single ownership-history entry. It also reloads the JSON file and compares it with the final server snapshot. Transport errors and other rejection types fail the run. Reloading the file checks saved-state consistency; this does not simulate a process crash or power loss. Stage-capacity contention remains covered by the original `load_test.py` scenario.

Fresh results recorded December 3, 2026 in US Eastern time (December 4 UTC), using Python 3.12.14 on macOS arm64:

| Mode | Runs | Accepted claims per run | Rejected claims per run | Failed checks per run |
|---|---:|---|---|---|
| Locks on | 3 | 100, 100, 100 | 900, 900, 900 | 0, 0, 0 of 508 |
| Locks off | 3 | 959, 960, 947 | 41, 40, 53 | 403, 403, 403 of 508 |

All six runs completed 1,000 claim attempts with no client or transport errors. The lock-disabled comparison accepted multiple claims for an item and lost acknowledged state, which the per-item checks detected. A race's precise outcome depends on scheduling; these are observations for the recorded runs, not a proof over all possible schedules.

Machine-readable evidence includes timestamps, environment, workload configuration, source SHA-256 hashes, per-item outcomes, and failed-check names:

- [Locks enabled results](Files/benchmarks/claims_2026-12-03_locks_on.json)
- [Locks disabled results](Files/benchmarks/claims_2026-12-03_locks_off.json)

This supplemental scenario was newly implemented and run against the server and domain code from commit `90f160e4359845d5498a275b0dc29ce06f6cad4a`. It does not reconstruct an earlier unrecorded command or replace the original 25-client claim-and-move results above. The new harness, checker tests, and documentation were developed with Codex assistance; the original team contribution records below still describe the original project work.

The command exits 0 when all checks pass, 1 when an invariant/check fails, and 2 for configuration or execution errors. The recorded lock-disabled run exited 1 as expected. All **52 tests** passed with `python -m unittest discover tests`, including checks that detect mismatched saved owners, duplicate successes, unexpected rejection types, and disk/state differences.

## Depth concept: reproducing the race

We chose the guide's fourth depth option: **a flag that disables the lock, and runs showing the invariant breaking.**

**What it is.** `python server.py --no-lock` replaces every board lock with `contextlib.nullcontext()` (server.py: 195-205). Nothing else changes: the same `load_test.py` clients, the same `Board` rules, and the same save with a temp file and `os.replace`. The server logs a warning that it is unsafe on purpose, and the flag exists only for this demonstration.

**Why it fits Giraffe.** Our invariant is about two kinds of check-then-change: "is this item still unclaimed?" before a claim, and "does this column still have room?" before a move. Each check is correct on its own, and every rule in `Board` passes its unit tests. The only thing that can break the invariant is two requests overlapping between the check and the save. So the most convincing proof that the per-board lock is what keeps the board correct is to remove only the lock, keep everything else the same, and watch the invariant break. A queue, asyncio or multiprocessing would change the design without showing why the lock is needed. Turning the lock off shows it directly.

**What it showed, and how many runs it took.** Races depend on timing and are not guaranteed to appear. We ran `python load_test.py --runs 10` against the server with locks on and again against `python server.py --no-lock`:

| Lock | Runs that broke the invariant (of 10) | What happened |
|---|---|---|
| Off (`--no-lock`) | **10 of 10** | The race broke the invariant during the repeated run set; clients received conflicting claim/move outcomes and some saves were lost. |
| On | **0 of 10** | Exactly 1 claim and exactly 5 moves succeeded in every run, and the saved board matched every reply. |

The race appeared on the first run here because all 25 clients wait at a `threading.Barrier` and send at the same instant (load_test.py: 116-146). Without the barrier, the clients would start one after another and the race could stay hidden.

**Run it yourself:**

```
python server.py --no-lock              # terminal 1
python load_test.py --runs 10            # terminal 2; expected failures
python server.py                         # repeat with locks on
python load_test.py --runs 10            # expected PASS
```

## Protocol

The server and client talk over **TCP sockets**. Every helper is in `protocol.py`; neither `server.py` nor `client.py` calls `json` directly.

### Framing

- **One JSON object per line**, UTF-8, ending in `\n`. `json.dumps` writes a newline inside text as the two characters `\n`, so a real newline byte only ever means "end of message".
- **At most 64 KB per message.** A longer line is rejected without reading the rest.
- Default address `127.0.0.1:5050`. A client sends one request and waits for its reply before sending the next.

### Server state

- The server loads every `*.json` file in `data/` at startup with `load_board()`, so each board passes the same rules as in M1. Boards are found by name.
- After a request that changes a board succeeds, the server saves that board to its own file **before** replying. A change the client sees as successful is already on disk.
- Clients never read or write the files.
- **A save either fully replaces the board file or leaves the previous version untouched.** `Board.save()` writes a temporary file and swaps it in with `os.replace`.
- In M3, all reads and changes of one board happen under that board's lock (see [Critical sections](#critical-sections)).

### Requests

Every request is `{"action": ..., <that action's fields>}` with no other fields.

| Action | Fields | Changes a board? | Server calls | `data` in a success reply |
|---|---|---|---|---|
| `list_boards` | none | No | List loaded board names | `["Apartment 4B Chores", "Amazon SDE Intern Referrals"]` |
| `get_board` | `board` | No | Look up the board by name | The whole board, in the same format as its save file |
| `claim` | `board`, `item_id`, `user_id` | Yes | `board.claim(item_id, user_id)` | The updated item |
| `move` | `board`, `item_id`, `stage` | Yes | `board.move(item_id, stage)` | The updated item |
| `add_comment` | `board`, `item_id`, `text` | Yes | `board.add_comment(item_id, text)` | The updated item |
| `add_item` | `board`, `item` | Yes | `board.add_item(item_from_dict(item))` | The new item |

All fields are text except `item`, which is an object in the same format as an item in a save file:

```json
{"action": "claim", "board": "Apartment 4B Chores", "item_id": "c1", "user_id": "ayush"}
{"action": "add_item", "board": "Apartment 4B Chores",
 "item": {"kind": "chore", "item_id": "c4", "title": "Vacuum", "due_date": "2026-11-25", "stage": "Unclaimed"}}
```

### Responses

```json
{"ok": true,  "data": {"kind": "chore", "item_id": "c1", "owner": "ayush", "stage": "To Do", "...": "..."}}
{"ok": false, "error": "AlreadyClaimedError", "message": "Item 'c1' already belongs to 'prithvi'"}
```

`error` is the name of the exception that stopped the request, so a client can tell a full column from a double claim without reading the message.

### Errors

| `error` | When | After it |
|---|---|---|
| `ProtocolError` | Not JSON, not a JSON object, unknown action, a missing, extra or wrong-type field, or a reply over the size limit | Connection stays open |
| `FramingError` | Message over 64 KB, or the connection closed in the middle of one | Server replies, then closes that connection |
| `NotFoundError` | Unknown board, item, user or column | Connection stays open |
| `AlreadyClaimedError` | Claiming an item that already has an owner | Connection stays open |
| `StageFullError` | Moving or adding an item into a full column | Connection stays open |
| `DuplicateIDError` | `add_item` with an ID that is already used | Connection stays open |
| `InvalidItemError` | `add_item` with bad item data or an unknown `kind` | Connection stays open |
| `InvalidStageError` | Claiming an `Unclaimed` item when the board has no `To Do` stage | Connection stays open |
| `InvalidBoardError` | An empty comment, or the server could not save | Connection stays open |

Every error inherits from `GiraffeError`, so one bad request never stops the server.

## M3 concept map

Organized by the six required M3 concepts (M3-R1 to M3-R6) in the project guide. Line numbers match the code in this submission.

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| M3-R1 · Concurrent server, a thread per client | server.py: 176-184 | `GiraffeServer` uses `ThreadingMixIn`, so each client connection is handled in its own thread. `daemon_threads` lets the process shut down cleanly, and `request_queue_size = 64` lets 25 clients connect at once. |
| M3-R2 · Lock per board around each check-then-change | server.py: 51-63, 71-74 | `BoardStore` creates one `threading.Lock` for each loaded board. Different boards proceed independently, while requests for the same board take turns. |
| M3-R2 · Critical sections and why each needs protection | server.py: 74-115 | The lock covers reading the board, copying it, applying the operation, checking the reply, saving, and swapping in the new board. Without one critical section, two clients could both pass a check against the same old state, causing duplicate claims or lost updates. See [Critical sections](#critical-sections). |
| M3-R3 · Saving under the lock, temp file then `os.replace` | server.py: 109-114; board.py: 306-348 | `updated.save()` runs while the lock is held and before the new board is published. `Board.save()` writes a temporary JSON file and replaces the real file in one step, so clients never see a half-applied update or half-written JSON. Each save gets its own temp file name from `tempfile.mkstemp` (board.py: 336-343), so two saves can never write into the same temp file, the crash Lecture 9 shows when a save runs outside the lock. |
| M3-R4 · 20+ clients at the same moment | load_test.py: 116-146 | Each of the 25 clients has its own TCP connection and thread and waits at a `threading.Barrier` until all are ready, so the requests really overlap. |
| M3-R4 · Conflicting operations | load_test.py: 170-239 | Test 1: 25 clients claim the same item, so exactly one may succeed. Test 2: 25 clients move different items into `Slots` (limit 5), so exactly five may succeed and the rest must be rejected. |
| M3-R4 · Saved state matches the successful operations | load_test.py: 191-197, 230-237 | After the requests, `load_test.py` reads the board back with `get_board` and compares it with the successful replies. A lost update fails the checks. |
| M3-R4 · Invariant still holds | load_test.py: 153-163, 191-197, 230-237 | `check_board_rules()` and the operation-specific checks verify that no limited stage is over its limit, every owner is a board member, and saved state matches the replies. |
| M3-R4 · Counts and a clear PASS or FAIL | load_test.py: 56-95, 256-289, 328 | Prints successes and rejections by error name, every correctness check, and PASS or FAIL. |
| M3-R4 · Several runs, not one | load_test.py: 292-328 | Races depend on timing, so one PASS proves little. `--runs N` repeats the test and reports how many runs passed. |
| M3-R5 · Depth: reproducing the race | server.py: 195-205; load_test.py: 292-328 | `server.py --no-lock` disables the locks, while `load_test.py --runs N` repeats the same conflicts and records how often the invariant breaks. |
| M3-R6 · Final README | README.md | Slides link, run commands, design overview, critical sections, known limitations, load test results, depth concept, protocol, concept maps, who built what and AI use. |
| Optional · Tests for the load test and web view | tests/test_load_test.py; tests/test_web_demo.py | Check the load-test counting and rule checks, the command line, real clients, and the rendered board page. |
| Optional · Browser view | web_demo.py: 1-289; web/ | A Python-rendered board page that talks to the running `server.py` through the same protocol. |

Per-file detail: [server.md](Files/Concept_Maps/server.md), [load_test.md](Files/Concept_Maps/load_test.md), and [web_demo.md](Files/Concept_Maps/web_demo.md).

## M2 concept map

Organized by the seven required M2 concepts (M2-R1 to M2-R7). The M1 domain classes are reused unchanged.

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| M2-R1 · Client and server over TCP | client.py: 67-111; server.py: 122-184 | The client opens one TCP connection with `socket.create_connection`, sends each request with `protocol.send_message`, and waits for the reply with `read_message` before sending the next. It never changes a board or reads the save files; the server does. |
| M2-R1 · Client menu as requests | client.py: 133-166, 176-197, 200-244 | The same menu as `demo.py`'s interactive mode, but board names come from `list_boards`, the board from `get_board`, and claim, move and comment are requests. `MENU_ACTIONS` maps each menu number to a function, so there is no if/elif on the choice. |
| M2-R7 · Client only knows the protocol | client.py: 32, 37-43, 130-145 | The client never imports `board.py`, `items.py` or `errors.py`. It prints items straight from their JSON, so a new item kind needs no client change. `ServerConnectionError` is a `ConnectionError`, not a domain error. |
| M2-R2 · Server owns the state, loads at startup | server.py: 51-60 | Loads each JSON file from `data/` with `load_board()` and records its path by board name. A duplicate board name stops startup. |
| M2-R2 · Save after every successful change | server.py: 79-115 | Applies the operation to a copy, saves it to disk, then publishes it and returns success. If the save fails, the old board stays in use. |
| M2-R2 · A crash during save keeps the old file | board.py: 306-348 | `save()` writes a temp file next to the board, then swaps it in with `os.replace`. A crash mid-write only breaks the temp file. If writing fails, the temp file is deleted and `InvalidBoardError` is raised. |
| M2-R2 · Loaded state is checked, bad history rejected | items.py: 152-156, 180-192 | A saved `"history": "oops"` used to load as `['o', 'o', 'p', 's']`. `from_dict()` now checks the type before the constructor copies it, and `_check_common()` checks every entry is text. A missing or unknown item field becomes `InvalidItemError` instead of a `TypeError`, so a bad `add_item` request can't crash the server. |
| M2-R3 · Message framing: one JSON object per line | protocol.py: 31-38, 145-150, 166-188 | TCP is a stream of bytes with no boundaries, so every message ends in `\n`. `read_message()` returns `None` when the other side closes cleanly. |
| M2-R3 · Message size limit | protocol.py: 35, 148-149, 181-185 | Without a limit, a client sending a line with no newline could make the server read forever. `readline(limit)` stops at 64 KB. |
| M2-R4 · Documented protocol | README.md: "Protocol"; protocol.py: 67-74 | `REQUEST_FIELDS` lists every action and its fields in code, and the README tables are written from it, so the documentation matches what the server accepts. |
| M2-R4 · Requests checked against the table | protocol.py: 82-108 | `validate_request()` rejects an unknown action or a missing, extra or wrong-type field before a board is touched. It looks the action up in a dict, so a new request is one line. |
| M2-R5 · All network JSON in one place | protocol.py: 119-124, 127-138, 145-163 | `encode` / `decode`, `ok_response` / `error_response` and `board_to_dict` are the only places objects become JSON for the network. |
| M2-R5 · Replies use the save file's format | protocol.py: 127-138 | `board_to_dict()` gives the same shape as `Board.save()`, built only from Board's read-only properties, so building a reply can never change the board. |
| M2-R6 · Bad requests become error replies | protocol.py: 41-48, 123-124, 153-163 | `ProtocolError` inherits from `GiraffeError`, so the server answers a malformed request and a broken rule with the same `except GiraffeError`. |
| M2-R6 · Knowing when to drop a connection | protocol.py: 51-57, 183-187 | After an oversized or cut-off line, the start of the next message can't be found, so `FramingError` tells the server to reply and close that one connection. |
| M2-R6 · Server keeps running after bad requests | server.py: 131-174 | Returns a JSON error and keeps reading after a bad request. A framing error ends only that connection. |
| M2-R6 · Client survives a refused or dropped connection | client.py: 37-43, 67-111, 269-276 | Every socket problem becomes a `ServerConnectionError` with a clear message: server not running, too slow (5 seconds), or closed. `main()` prints one line and exits instead of a traceback. After a timeout the connection is closed, because a late reply would be read as the answer to the next request. |
| M2-R6 · Rejections are normal replies | client.py: 161-166 | A broken rule comes back as `{"ok": false, ...}`, so the client prints `Rejected: ...` and the user keeps going. |
| M2-R7 · Networking separate from the domain | protocol.py, server.py, client.py; board.py, items.py, errors.py | Socket and JSON code lives only in the first three files. The M1 domain classes are reused, and every board rule stays in `Board`. |
| Optional · Tests for the protocol | tests/test_protocol.py | 21 tests: framing edge cases, every request and rejection, both reply shapes, the claim workflow, the history check, and a real round trip over a TCP socket. |
| Optional · Tests for the client and safe save | tests/test_client.py | 8 tests: save and load leave no temp file, a failed save keeps the old file, and the client against fake servers that answer, reject, are not running, are too slow or hang up, plus a check that the client imports no domain module. |
| Optional · `--host` / `--port` flags | client.py: 256-260; server.py: 191-196 | Both use the same defaults from `protocol.py`. |
| Optional · Request and response logging | server.py: 146, 161-171 | Logs a `REQUEST` and a `RESPONSE` line per request with the client address, action and outcome (`ok` or the error name). |

Per-file detail: [protocol.md](Files/Concept_Maps/protocol.md), [client.md](Files/Concept_Maps/client.md), [server.md](Files/Concept_Maps/server.md).

## M1 concept map

Organized by the six required M1 concepts (R1 to R6), then optional depth. Per-file detail with code snippets: [items.md](Files/Concept_Maps/items.md), [errors.md](Files/Concept_Maps/errors.md), [board.md](Files/Concept_Maps/board.md), [demo.md](Files/Concept_Maps/demo.md).

### R1. Classes and data classes

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Data classes | items.py: 35-50 (`WorkflowStage`), 53-64 (`User`) | A column is a name and an optional limit, and a user is an ID and a name. They hold facts with no rules, so `@dataclass` writes `__init__`, `__repr__` and `__eq__`. `frozen=True` stops anyone from quietly raising a column's limit after the board checked it. |
| Regular classes for things with rules | items.py: 74-290; board.py: 26-301 | Items validate themselves and control how their owner and column change, and a board enforces rules across many objects, so these are regular classes with methods. |

### R2. Abstract base class and polymorphism

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Abstract base class | items.py: 74-201 (abstract methods 132-142) | Every item must validate itself, describe itself and list its own fields for saving. `BoardItem(ABC)` declares `validate()`, `describe()` and `details()` with `@abstractmethod`, so Python refuses to create a plain `BoardItem` or a subclass that forgets one. |
| Concrete subclasses | items.py: 210-231 (`Task`), 234-259 (`Chore`), 262-290 (`ReferralRequest`) | Each *is a* board item, and every parent method (owner, column, history) makes sense for all three. `super().__init__` (lines 216, 240, 272) reuses the shared setup. Each validates differently: points, a real due date, a company and applicant. |
| Used through the base class, no type checks | board.py: 102, 235, 317; demo.py: 121-123; items.py: 328-330 | `Board` calls `item.validate()`, `item.describe()` and `item.to_dict()` on any item and never checks its kind, so a new kind needs no change to `Board`. |
| No if/elif on kind when loading | items.py: 299-312 | `ITEM_KINDS` maps each saved kind to its class and `item_from_dict()` looks it up, so adding a kind is one new dictionary line. |

### R3. Composition

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Board owns the collections | board.py: 31-37 | `Board` owns the members (`_users`), columns (`_stages`) and items (`_items`). It is the single owner of the state that M2 moves onto the server and M3 protects with a lock. |
| One owner class, many board types | demo.py: 30-49, 52-73 | The chores board and the referral board are both `Board` objects with different members, columns and limits. |

### R4. Encapsulated state changes and custom exceptions

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Invariant: one owner per item | board.py: 133-170 | `claim()` checks the item exists, the user is a member and the item is unclaimed before calling `set_owner()`. An item in `Unclaimed` also moves to `To Do`. A second claim raises `AlreadyClaimedError` and changes nothing. |
| Invariant: column limits | board.py: 119-128 (`add_item`), 172-201 (`move`) | Both methods count the items already in the target column and raise `StageFullError` before anything changes. This keeps the 2-slot "Accepted" column at 2. |
| Validated setup | board.py: 62-95 | `add_user()` and `add_stage()` reject empty IDs, negative limits and duplicates, so a board can't start in a broken state. |
| Other changes go through methods | board.py: 203-213, 239-246, 248-283 | Comments, deletes and edits each have one method that validates every input first and only then changes the item. |
| Item state changes only through methods | items.py: 98-127 | `owner`, `stage` and `history` are read-only properties. Only `set_owner()` and `set_stage()` change them, `Board` calls those after its checks pass, and each change is logged to the item's history. |
| Defensive copies | board.py: 51-54, 56-60, 101; items.py: 93, 106-109 | Items are copied into and out of `Board`, and history into and out of each item, so outside code can never change board-owned state without going through a method. |
| Custom exception family | errors.py: 15-40; demo.py: 158 | Each way Giraffe refuses an operation has its own class, so callers can tell "full" from "already claimed" by name. All inherit from `GiraffeError`, so one `except GiraffeError` catches any rule violation. Interactive mode uses this on demo.py line 158, and the server uses it to turn any rejection into an error reply. |
| Raise before changing anything | items.py: 146-156, 219-224, 244-252, 276-283; board.py: 147-168, 196-201 | Every check runs before the single line that changes state, so a rejected operation leaves the board exactly as it was. `demo.py` prints the state after each rejection to prove it. |

### R5. File persistence

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Save to JSON | board.py: 306-348; items.py: 45-46, 59-60, 161-173 | Each object writes its own dict. Items always include `"kind"` because JSON doesn't know which class an object came from. Columns are saved as a list so the workflow order survives. The full JSON text is built (line 322) before any file is opened, so a failure can't leave a half-written file. |
| Load through the public methods | board.py: 358-401 (rebuild on 389-394) | `load_board()` rebuilds the board with `add_user`, `add_stage` and `add_item`, so loaded data passes the same rule checks as new data. A hand-edited file with three items in a 2-slot column raises `StageFullError` instead of loading. |
| Rebuild the right subclass | items.py: 175-192, 299-312 | `item_from_dict()` picks the class from `"kind"` and `from_dict()` builds it, so a saved chore comes back as a `Chore`. An unknown kind raises `InvalidItemError`. |
| Bad files raise custom errors | board.py: 344-348, 366-383, 395-399 | A missing file, broken JSON or a wrong shape raises `InvalidBoardError` instead of a raw `OSError` or `KeyError`, and `from e` keeps the original cause for debugging. |

### R6. Runnable demo and README

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Normal operations | demo.py: 81-85, 99-103 | Claims, moves and a comment all go through `Board` methods, never by changing an item directly. |
| Rejected operation 1: double claim | demo.py: 88-93 | Raises `AlreadyClaimedError`, caught by name and printed, then the owner is printed to show nothing changed. |
| Rejected operation 2: full column | demo.py: 106-111 | Raises `StageFullError`, caught by name and printed, then the item's column is printed to show it stayed put. |
| Save and load round trip | demo.py: 114-119 | `loaded == original -> True` for both boards, using `Board.__eq__`, proves nothing was lost, including column order and item history. |
| Interactive mode | demo.py: 126-159 | Lets the user claim, move and comment on either sample board. `except GiraffeError` (line 158) prints any broken rule as "Rejected" so the user can keep trying. |
| Run instructions | README.md: "How to run"; demo.py: 162-185 | `python demo.py` opens mode selection. The main guard means it only runs when started directly, not when imported. |

### Optional depth

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| Properties | items.py: 98-113; board.py: 39-54 | Read-only access is what stops `item.owner = "x"` from skipping the one-owner rule. Board's properties return tuples of frozen dataclasses and copies of items, so reading state can't change it. |
| Dunder methods | items.py: 194-201; board.py: 284-301 | `__repr__` gives readable output while debugging. `__eq__` on items and on `Board` (members, column order, every item and its history) is how we prove a save and load round trip loses nothing. |
| Type hints | All source files | Every method states what it takes and returns, which makes the contracts between the files clear. |
| Class diagram | README.md: "Class diagram" | Shows the composition (`Board` owns users, columns and items) and the inheritance (`BoardItem` and its three kinds) at a glance. |

## Class diagram

```mermaid
classDiagram
    class Board {
        +name: str
        +users: tuple
        +stages: tuple
        +items: tuple
        +add_user(user) None
        +add_stage(stage) None
        +add_item(item) None
        +get_item(item_id) BoardItem
        +claim(item_id, user_id) None
        +move(item_id, stage_name) None
        +add_comment(item_id, text) None
        +edit_item(item_id, title, description) None
        +delete_item(item_id) None
        +describe() str
        +save(path) None
    }
    class BoardItem {
        <<abstract>>
        +owner: str
        +stage: str
        +history: list
        +validate() None
        +describe() str
        +details() dict
        +to_dict() dict
    }
    class User {
        <<dataclass>>
        +user_id: str
        +name: str
    }
    class WorkflowStage {
        <<dataclass>>
        +name: str
        +limit: int or None
    }
    Board "1" *-- "0..*" BoardItem : owns copies
    Board "1" *-- "0..*" User : members
    Board "1" *-- "0..*" WorkflowStage : ordered columns
    BoardItem <|-- Task
    BoardItem <|-- Chore
    BoardItem <|-- ReferralRequest
```

The exception family (`errors.py`, plus the two protocol errors in `protocol.py`):

```mermaid
classDiagram
    direction LR
    class GiraffeError {
        <<exception>>
    }
    GiraffeError <|-- InvalidItemError
    GiraffeError <|-- InvalidBoardError
    GiraffeError <|-- DuplicateIDError
    GiraffeError <|-- NotFoundError
    GiraffeError <|-- AlreadyClaimedError
    GiraffeError <|-- StageFullError
    InvalidBoardError <|-- InvalidUserError
    InvalidBoardError <|-- InvalidStageError
    GiraffeError <|-- ProtocolError
    ProtocolError <|-- FramingError
```

On the server side, `GiraffeServer` (a `ThreadingMixIn` TCP server) owns one `BoardStore`, which owns every loaded `Board` plus one `threading.Lock` per board.

## Files

| File | What it holds | Concept map |
|---|---|---|
| `items.py` | `User`, `WorkflowStage` (dataclasses), `BoardItem` (ABC), `Task`, `Chore`, `ReferralRequest`, `item_from_dict()` | [items.md](Files/Concept_Maps/items.md) |
| `errors.py` | The `GiraffeError` exception family | [errors.md](Files/Concept_Maps/errors.md) |
| `board.py` | `Board` (owns the state and enforces the rules), `save()`, `load_board()` | [board.md](Files/Concept_Maps/board.md) |
| `demo.py` | M1 mode menu, interactive actions and the scripted story | [demo.md](Files/Concept_Maps/demo.md) |
| `protocol.py` | Message framing, the request table, reply format, all network JSON | [protocol.md](Files/Concept_Maps/protocol.md) |
| `server.py` | Threaded TCP server, `BoardStore`, one lock per board, `--no-lock` | [server.md](Files/Concept_Maps/server.md) |
| `client.py` | `GiraffeClient` and the interactive menu a person runs | [client.md](Files/Concept_Maps/client.md) |
| `load_test.py` | 25-client load and correctness test against a running server | [load_test.md](Files/Concept_Maps/load_test.md) |
| `web_demo.py`, `web/` | Optional browser view that talks to the running server | [web_demo.md](Files/Concept_Maps/web_demo.md) |
| `data/` | The server's boards, one JSON file each, including `load_test_board.json` (30 testers, a 5-slot column) | |
| `tests/test_protocol.py` | 21 tests for the protocol, claim workflow and history check | [protocol.md](Files/Concept_Maps/protocol.md) |
| `tests/test_client.py` | 8 tests for the client and the safe save | [client.md](Files/Concept_Maps/client.md) |
| `tests/test_server.py` | 3 tests for server state, TCP replies and logging | [server.md](Files/Concept_Maps/server.md) |
| `tests/test_load_test.py` | 9 tests, including 25 real clients against the real threaded server | [load_test.md](Files/Concept_Maps/load_test.md) |
| `tests/test_web_demo.py` | 4 tests for the rendered board page and generated IDs | [web_demo.md](Files/Concept_Maps/web_demo.md) |
| `Files/` | Per-file concept maps, the filled M0 form, the protocol and M3 checklists | |

## Who built what

| Part | Built by | AI assistance |
|---|---|---|
| `items.py`: `User`, `WorkflowStage`, `BoardItem` ABC, `Task`, `Chore`, `ReferralRequest`, `item_from_dict` | Bhuvana Kanakam | Claude helped structure the file and its concept map |
| `errors.py`: the `GiraffeError` exception family | Ayush Jain | None in the code; ChatGPT helped with the concept map |
| `board.py`: `Board` rules (add, claim, move, comment, edit, delete, describe, `__repr__`, `__eq__`) | Ayush Jain | None in the code; ChatGPT helped with the concept map |
| `board.py`: `Board.save()` and `load_board()` | Prithvi Sunilkumar | Claude helped draft the code and concept map |
| `demo.py`: scripted story (`run_demo`) | Prithvi Sunilkumar | Claude helped draft the code and concept map |
| `demo.py`: interactive mode and mode menu (`run_interactive`, `main`) | Ayush Jain | ChatGPT helped with the code |
| Repo setup, README, concept map consistency | Bhuvana Kanakam | Claude helped align the maps with the project guide |
| M2 `protocol.py`, `tests/test_protocol.py`, README protocol section, history check in `items.py` | Bhuvana Kanakam | Claude helped structure the code, tests and documentation |
| M2 `server.py` | Ayush Jain | ChatGPT helped draft the server and test request handling |
| M2 `client.py`, `tests/test_client.py`, safe save in `board.py` | Prithvi Sunilkumar | Claude helped draft the code, tests and concept map |
| M3 threaded server, per-board locks, protected critical sections, `--no-lock` | Ayush Jain | ChatGPT helped implement and verify the concurrency changes; reviewed and updated by Ayush |
| M3 original `load_test.py`, `tests/test_load_test.py`, `data/load_test_board.json` test-board fixture, and load test design (the two conflicts, barrier start, saved-state checks) | Bhuvana Kanakam | Claude helped structure the code, tests and documentation |
| M3 load-test integration and browser view in `web_demo.py` | Ayush Jain | ChatGPT helped implement and debug the concurrency demonstration and browser view; reviewed and updated by Ayush |
| M3 browser view redesign (`web/styles.css`, column counts in `web_demo.py`) | Bhuvana Kanakam | Claude helped write the CSS; reviewed and tested in the browser by Bhuvana |
| M3 `--runs` option and repeated-race results in `load_test.py`, per-save temp file in `board.py`, tests and README results | Prithvi Sunilkumar | Claude helped draft the code, tests and README text; reviewed and run by Prithvi |
| M3 final README (structure, design overview, critical sections, limitations, line references) | Bhuvana Kanakam, Ayush Jain | Claude and ChatGPT helped align the documentation with the final code |
| Concept maps | Each person wrote the map for their own code | As listed above |

## AI use

- **M1 items.py and items.md (Bhuvana):** Claude helped structure the file and write the concept map. Reviewed, tested and explainable by the author.
- **M1 errors.py and board.py rules (Ayush):** No AI in the code. ChatGPT helped prepare the concept maps from the source.
- **M1 demo.py interactive mode and mode menu (Ayush):** ChatGPT helped with the code. Reviewed, tested and explainable by the author.
- **M1 board.py save/load, demo.py and demo.md (Prithvi):** Claude helped draft the code and documentation. Reviewed, run end to end, and explainable by the author.
- **M2 server.py (Ayush):** ChatGPT helped draft the server and test request handling.
- **M2 client.py, tests/test_client.py, safe save and client.md (Prithvi):** Claude helped draft the code, the tests and the documentation. Reviewed, run against a test server, and explainable by the author.
- **M2 protocol.py, tests, README protocol section and the history check (Bhuvana):** Claude helped structure the code, the tests and the documentation. Reviewed, tested and explainable by the author.
- **M3 threaded server, locks, `--no-lock`, `load_test.py` and `web_demo.py` (Ayush):** ChatGPT helped implement and debug the code. Reviewed and explainable by the author.
- **M3 browser view redesign, web/styles.css (Bhuvana):** Claude helped write the CSS. Reviewed, tested in the browser with every action, and explainable by the author.
- **M3 load_test.py, tests/test_load_test.py and load_test.md (Bhuvana):** Claude helped structure the code, the tests and the documentation. Reviewed, run against the final server with and without locks, and explainable by the author.
- **M3 `--runs` in load_test.py, per-save temp file in board.py, tests and results (Prithvi):** Claude helped draft the code, the tests and the documentation. Reviewed, run 10 times with and without locks, and explainable by the author.
- **README and concept maps (Bhuvana, Ayush):** Claude and ChatGPT helped align the README and concept maps with the project guide's required concepts and checked every line reference against the final code.
