# M3 build checklist

**Written by:** Bhuvana Kanakam · **Due:** code Wed Dec 2 (check Gradescope), presentation Thu Dec 3, slides 9 AM Dec 3

The load and correctness test is done: `load_test.py` (Bhuvana). Start the server, then run `python load_test.py`. It must print `Result: PASS` against the real M3 server. Everything below was tried on test copies of `server.py` first, so it is known to work. Tick each box in your PR.

## server.py (Ayush): threads and locks

- [ ] **M3-R1 Concurrent server.** Change `GiraffeServer` to `class GiraffeServer(socketserver.ThreadingMixIn, socketserver.TCPServer)`, with `daemon_threads = True` and `request_queue_size = 64`. Each client then gets its own thread. Today's server serves one client at a time, and the load test fails with 25 connection errors against it.
- [ ] **M3-R2 One lock per board.** In `BoardStore.__init__`, make `self.locks = {name: threading.Lock() for name in self.boards}`.
- [ ] **M3-R2 The critical section.** In `handle_request`, after finding the board, wrap everything from `board = self.boards[name]` through `self.boards[name] = updated` in `with self.locks[name]:`. That is: read the board, copy it, apply the change, check the reply size, save, and swap in the new board. All of it is one read-modify-write, so it must run as one step.
  - Why: without it, two threads both copy the board while the item is free, both claims pass the check, both are told "ok", and the second save overwrites the first. On the test server with no lock, this happened in **10 of 10 runs**: up to 5 clients won the same claim, and successful moves went missing.
- [ ] **`get_board` under the lock too**, so a reply never shows half of another client's change. `list_boards` doesn't need it, since the set of boards never changes while the server runs.
- [ ] **M3-R3 Save under the lock.** This already happens once the save is inside the `with` block. It matters: `save()` always writes to the same `board.json.tmp`, so two threads saving the same board at once overwrite each other's temp file. Without the lock, that showed up as many `InvalidBoardError: Could not save board` replies.
- [ ] **M3-R5 Depth: `--no-lock` flag.** Add `parser.add_argument("--no-lock", action="store_true", help="turn off the board locks to show the race")`. When it's set, use `contextlib.nullcontext()` instead of the board's lock. Log a warning at startup: `"Locks are OFF: this server is unsafe on purpose"`.
- [ ] Optional: log which thread handled each request (`threading.current_thread().name`), so the logs show requests overlapping.
- [ ] Your concept map rows: the threaded server, the lock per board, the critical section with the lines and **why it needs protecting** (the guide asks for one or two sentences per critical section), saving under the lock, and the `--no-lock` flag.

## board.py and README (Prithvi)

- [ ] **Optional hardening:** give each save its own temp file name, for example `tempfile.NamedTemporaryFile(dir=folder, delete=False, suffix=".tmp")`, then `os.replace` it. With the lock in place it isn't required, but then saves can't collide even if a future change forgets the lock.
- [ ] **M3-R6 Final README:**
  - How to run: server, client, `python load_test.py`, and the race demo (below)
  - Protocol: already in the README from M2
  - Design overview: one paragraph plus the class diagram. The server owns a `BoardStore`; each board has its own lock; a thread per client
  - "Critical sections" table: each locked block, its lines, and one or two sentences on why it needs protection (Ayush gives you the lines)
  - "Known limitations": boards only load at startup; one lock per board means two clients on the same board wait for each other, though different boards don't; `--no-lock` exists only for the demo; the web UI is not connected
- [ ] Update the M3 concept map rows and the "Who built what" and "AI use" tables.

## Race demo, for the README and the presentation (everyone)

Run each of these and paste the last lines into the README "Load test results" section:

```
python server.py --no-lock          # terminal 1
python load_test.py --runs 10       # terminal 2  ->  "Invariant held in X of 10 runs; broken in Y"

python server.py                    # terminal 1, locks on
python load_test.py --runs 10       # terminal 2  ->  "Invariant held in 10 of 10 runs"
```

The guide says races don't always appear and asks how many runs it took, so report both numbers.

## Presentation (Thu Dec 3, 6 min + 2 min questions, everyone speaks)

A suggested split. Each person covers what they built.

| Part | Who | Time |
|---|---|---|
| The idea, shared state, the conflict (two people claim the same chore) | Prithvi | 1 min |
| Design: items and ABC, Board, protocol, client and server | Bhuvana | 1.5 min |
| Locks: the critical section, live `--no-lock` run, then locks on | Ayush | 2 min |
| Live load test: 25 clients, PASS, what each check means | Bhuvana | 1 min |
| Limitations and what we'd add next | Prithvi | 0.5 min |
