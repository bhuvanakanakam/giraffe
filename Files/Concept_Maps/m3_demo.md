# Concept map: m3-demo.py

**Author:** Ayush Jain  
**Team:** 404NotFound  
**Milestone:** M3 Concurrent System  
**File:** `m3-demo.py`  
**AI assistance:** ChatGPT helped structure and test the demo. The implementation and results were reviewed by Ayush.

`m3-demo.py` is the single hard-coded M3 correctness demonstration. It starts the real threaded server on a temporary copy of the load-test board, launches 25 client threads at the same time, checks conflicting claims and stage limits, reads the saved board back, and checks the M0 invariant.

## Summary table

| Concept | Where | Why it is needed here |
|---|---|---|
| 25 concurrent clients | `m3-demo.py:42-75` | Each client uses its own TCP connection and waits at a `threading.Barrier`, so the requests overlap and exercise the threaded server. |
| Same-item claim conflict | `m3-demo.py:122-145` | Every client claims one fresh item. Exactly one owner is allowed, so the lock-protected server should report one success and reject the rest. |
| Limited-stage conflict | `m3-demo.py:147-177` | Clients move different items into `Slots`, whose limit is five. At most five moves may succeed, preserving the column-capacity invariant. |
| Saved state matches replies | `m3-demo.py:179-201` | The demo reads the board back after the requests and verifies that the saved owner and successful moves match what clients were told. |
| M0 invariant check | `m3-demo.py:78-90, 202-210` | `check_invariant()` verifies that limited stages are not over capacity and every owner is a board member. |
| Clear results | `m3-demo.py:143-216` | The script prints success/rejection counts, each correctness check, and a final `Result: PASS` or `FAIL`. |
| Race demonstration | `m3-demo.py:218-225` | `--no-lock` replaces the board locks with `contextlib.nullcontext()` through the server setup and runs the same conflicts to show unsafe behavior. |

## Run commands

```text
python m3-demo.py
python m3-demo.py --no-lock
```

The demo uses a temporary board copy, so it does not modify the saved project boards.
