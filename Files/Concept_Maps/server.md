# Concept map: server.py

**Author:** Ayush Jain  
**Team:** 404NotFound  
**Milestone:** M3 Concurrent System  
**Files:** `server.py`, with `protocol.py` and `board.py`  
**AI assistance:** ChatGPT helped draft the server, test request handling, and write this concept map.

`server.py` loads the boards from `data/` and serves each TCP client in its own thread. Each board has its own lock. A board-changing request holds that lock across the complete read-modify-save-swap sequence, so the shared state remains correct while different boards can still make progress concurrently.

## Summary table

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| M3-R1 · Concurrent TCP server | server.py: 176–184 | `GiraffeServer` uses `ThreadingMixIn`, so each client connection gets its own handler thread. `daemon_threads = True` allows clean shutdown, and `request_queue_size = 64` gives the load test room to connect many clients. |
| M3-R2 · One lock per board | server.py: 51–63 | `BoardStore` creates one `threading.Lock` for every loaded board. Requests for different boards can proceed concurrently, while requests for one board serialize their shared-state work. |
| M3-R2 · Protected read-modify-write | server.py: 71–116 | `with self.locks[name]` covers reading the current board, copying it, applying the domain operation, checking the reply size, saving, and publishing the replacement. Without the lock, two clients could both pass a check against the same old state and overwrite one another. |
| M3-R2 · Consistent board reads | server.py: 74–77 | `get_board` uses the same board lock as changes, so a client receives a complete snapshot rather than observing a change while it is being published. `list_boards` needs no lock because the set of boards never changes after startup. |
| M3-R3 · Save before replying | server.py: 102–116 | The server saves the updated copy while holding the board lock, then swaps it into `self.boards`. A failed save leaves the old in-memory board available for the next request. |
| M2-R3 · One JSON object per line | server.py: 125–174 | `protocol.read_message()` reads a full line. `protocol.encode()` adds a newline to each reply before the server sends it. |
| M2-R4 · Six request types | server.py: 65–116 | The shared protocol checks the action and fields. The server handles `list_boards`, `get_board`, `claim`, `move`, `add_comment`, and `add_item`. |
| M2-R5 · JSON serialization | server.py: 67–116, 139–168 | The protocol and domain helpers turn messages, boards, and items into the JSON shapes the client expects. |
| M2-R6 · Errors and disconnects | server.py: 125–174 | A bad request gets an error reply. A malformed JSON line leaves the connection open. A framing error closes that connection after the reply, and the listener can accept another client. |
| M2-R7 · Reuse M1 rules | server.py: 81–101 | `Board` still decides whether a claim, move, comment, or new item is valid. The server handles the network and decides when to save. |

## M3 depth concept

| Concept | Where | Why it is needed here |
|---|---|---|
| Reproduce the race with `--no-lock` | server.py: 191–205 | The flag replaces each board lock with `contextlib.nullcontext()` and logs `Locks are OFF: this server is unsafe on purpose`. It makes the unsafe behavior available for the presentation without changing the normal locked default. |
| Browser client UI | web/index.html; web/styles.css; web_demo.py: 40–264 | The browser UI automatically connects to a running `server.py` and sends the same protocol actions as `client.py` through standard HTML form submissions. It visualizes boards, switches between boards, displays comment history, and supports normal add, claim, move, and comment flows without client-side JavaScript. |
| Repeatable multi-client demo | load_test.py: 116–328 | The load test synchronizes 25 client threads with a barrier, tests conflicting claims and stage limits, checks saved state and the M0 invariant, and supports repeated runs against the normal or `--no-lock` server. |

## Optional depth

| Concept | Where (file: lines) | Why it is needed here |
|---|---|---|
| `--host`, `--port`, and `--no-lock` | server.py: 191–205 | The address flags configure where the server listens. `--no-lock` is intentionally unsafe and exists only to demonstrate the race. |
| Request/response logging | server.py: 148–174, 198–199 | The logging setup writes `[timestamp] message` entries with separate `REQUEST` and `RESPONSE` lines. Both include the client address and action; the response entry records the success outcome or error name. |

## Each concept in detail

### 1. Reading and changing a board

`list_boards` returns the loaded board names. For a named board, the handler enters that board's lock before reading it. `get_board` returns a consistent board snapshot. A change starts from a copy of the current board, runs through the relevant `Board` method, and builds a reply with the updated item while the same lock remains held.

### 2. Saving before the client sees success

The server checks that the reply fits in one message. It then calls `Board.save()` with the original file path while holding the board lock. `Board.save()` writes a temporary JSON file and swaps it in with `os.replace`. After the save succeeds, the server uses the updated board for the next request and sends the success reply. If the server restarts, `load_board()` reads the saved change back in.

### 3. Keeping the server running

A complete line with invalid JSON gets an error reply, and the handler can read the next line. A line that is too long or cut off gets a framing error reply and ends that connection. If the client disconnects while the server is replying, the handler logs the connection error and returns so the listener can take the next connection. Boards load only at startup; clients on one board wait for that board's lock, while clients on different boards do not.
