# Concept map: web_demo.py and web/

**Author:** Ayush Jain  
**Team:** 404NotFound  
**Milestone:** M3 Concurrent System  
**Files:** `web_demo.py`, `web/index.html`, `web/styles.css`  
**AI assistance:** ChatGPT helped structure and refine the Python-rendered UI. The implementation was reviewed and tested by Ayush.

The browser UI is a thin Python frontend for the existing TCP server. It does not own board state and does not use browser JavaScript. Python renders the board into HTML, and standard HTML forms send board actions back to `web_demo.py`, which forwards them through `GiraffeClient` to `server.py`.

## Summary table

| Concept | Where | Why it is needed here |
|---|---|---|
| Connect to the real server | `web_demo.py:31-64, 263-289` | `ExternalBackend` opens a normal `GiraffeClient` connection to the running `server.py`, so the UI uses the same protocol and saved state as `client.py`. |
| Server-rendered HTML | `web_demo.py:66-151`; `web/index.html` | `render_page()` gets boards and items from the server and fills the HTML template. No client-side JavaScript is required. |
| Separate visual styling | `web/styles.css` | CSS contains the Kanban layout, Giraffe palette, responsive layout, cards, form controls, and Light/Dark themes independently from the HTML and Python. |
| Board switching | `web/index.html`; `web_demo.py:66-120, 163-208` | A normal GET form selects a board. The selected board is loaded through `list_boards` and `get_board`. |
| Normal board actions | `web/index.html`; `web_demo.py:211-260` | Claim, move, comment, and add-item forms submit regular POST requests. The Python handler forwards them to the server and renders the result. |
| Generated task IDs | `web_demo.py:142-149, 214-231` | New browser tasks use the first unused `cN` ID, such as `c1`, `c2` or `c3`, instead of a browser-specific prefix. |
| Visible comments | `web_demo.py:123-140` | `item_card()` renders each item's saved history inside an expandable updates section, so comments remain visible after refresh. |
| Post/Redirect/Get | `web_demo.py:211-260` | After a form action, the handler returns a redirect to the board GET page. Refreshing never repeats the previous action or duplicates a comment. |
| Branding assets | `assets/giraffe-icon.svg`, `assets/giraffe-wordmark.svg`, `assets/giraffe.svg` | The Python server serves the local icon, wordmark, and mascot assets used by the separate HTML/CSS UI. |

## Run commands

```text
python server.py
python web_demo.py
```

Open `http://127.0.0.1:8000`. The UI is intentionally limited to normal client/server board flow; the concurrent race demonstration remains in `load_test.py`.
