"""
web_demo.py - a small browser UI for demonstrating the M3 server.

Run with:
    python web_demo.py

    Start server.py first, then run this file and open http://127.0.0.1:8000.
    The page automatically connects to server.py on 127.0.0.1:5050.
"""

from __future__ import annotations

import argparse
import html
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from client import GiraffeClient, ServerConnectionError


BOARD_NAME = "Load Test Board"
ASSET_DIRECTORY = Path(__file__).resolve().parent / "assets"
ASSET_TYPES = {".svg": "image/svg+xml", ".png": "image/png"}
WEB_DIRECTORY = Path(__file__).resolve().parent / "web"
WEB_TYPES = {".css": "text/css; charset=utf-8"}


class ExternalBackend:
    """Frontend adapter for a separately running ``python server.py``."""

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.mode = "external server"

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def tcp_address(self) -> tuple[str, int]:
        return self.host, self.port

    def stop(self) -> None:
        pass

    def request(self, action: str, **fields) -> dict:
        client = GiraffeClient(*self.tcp_address, timeout=10)
        client.connect()
        try:
            return client.request(action, **fields)
        finally:
            client.close()

    def board(self, name: str = BOARD_NAME) -> dict:
        return self.request("get_board", board=name)

def html_option(value: str, label: str, selected: bool = False) -> str:
    selected_attr = " selected" if selected else ""
    return f'<option value="{html.escape(value, quote=True)}"{selected_attr}>{html.escape(label)}</option>'


def render_page(backend: ExternalBackend, board_name: str | None = None,
                theme: str = "dark", message: str = "") -> str:
    """Render the board UI entirely on the Python server."""
    theme = theme if theme in {"light", "dark"} else "dark"
    boards = backend.request("list_boards")["data"]
    if not board_name or board_name not in boards:
        board_name = boards[0]
    board = backend.board(board_name)["data"]
    escaped_name = html.escape(board_name, quote=True)
    board_options = "".join(html_option(name, name, name == board_name)
                            for name in boards)
    item_options = "".join(html_option(item["item_id"],
                                        f'{item["item_id"]} — {item["title"]}')
                           for item in board["items"])
    user_options = "".join(html_option(user["user_id"],
                                        f'{user["name"]} ({user["user_id"]})')
                           for user in board["users"])
    stage_options = "".join(html_option(stage["name"], stage["name"])
                            for stage in board["stages"])
    columns = []
    for stage in board["stages"]:
        items = [item for item in board["items"] if item["stage"] == stage["name"]]
        count = str(len(items)) if stage["limit"] is None else f'{len(items)}/{stage["limit"]}'
        cards = "".join(item_card(item) for item in items) or '<div class="muted">Empty</div>'
        columns.append(
            f'<section class="column"><h3>{html.escape(stage["name"])}'
            f'<span class="column-count">{count}</span></h3>{cards}</section>'
        )
    done_stage = next((stage for stage in board["stages"]
                       if stage["name"].lower() == "done"), None)
    done_count = sum(item["stage"] == done_stage["name"]
                     for item in board["items"]) if done_stage else 0
    theme_controls = (
        f'<form method="post" action="/theme"><input type="hidden" name="theme" value="light">'
        f'<input type="hidden" name="board" value="{escaped_name}"><button class="theme-btn">Light</button></form>'
        f'<form method="post" action="/theme"><input type="hidden" name="theme" value="dark">'
        f'<input type="hidden" name="board" value="{escaped_name}"><button class="theme-btn">Dark</button></form>'
    )
    template = (WEB_DIRECTORY / "index.html").read_text(encoding="utf-8")
    replacements = {
        "{{THEME}}": theme,
        "{{THEME_CONTROLS}}": theme_controls,
        "{{BOARD_NAME}}": escaped_name,
        "{{BOARD_OPTIONS}}": board_options,
        "{{BOARD_SUMMARY}}": f'{len(board["items"])} items · {done_count} done · {len(board["users"])} members',
        "{{COLUMNS}}": "".join(columns),
        "{{ITEM_OPTIONS}}": item_options,
        "{{USER_OPTIONS}}": user_options,
        "{{STAGE_OPTIONS}}": stage_options,
        "{{NEW_STAGE_OPTIONS}}": stage_options,
        "{{MESSAGE}}": html.escape(message or "Connected to the server. Choose an action."),
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    return template


def item_card(item: dict) -> str:
    """Render an item card, including its visible comment/history entries."""
    history = item.get("history", [])
    history_rows = "".join(f"<li>{html.escape(entry)}</li>" for entry in history)
    history_panel = (
        f'<details class="item-history"><summary>{len(history)} updates</summary>'
        f'<ul>{history_rows}</ul></details>'
        if history else ""
    )
    return (
        '<article class="item">'
        f'<div class="item-title">{html.escape(item["title"])}</div>'
        f'<div class="item-meta">{html.escape(item["item_id"])}<br>'
        f'{html.escape(item["owner"] or "Unclaimed")} · {html.escape(item["kind"])}</div>'
        f'{history_panel}'
        '</article>'
    )


def next_task_id(backend: ExternalBackend, board_name: str) -> str:
    """Return the first unused task-style ID on the selected board."""
    board = backend.board(board_name)["data"]
    used_ids = {item["item_id"] for item in board["items"]}
    number = 1
    while f"c{number}" in used_ids:
        number += 1
    return f"c{number}"


class WebHandler(BaseHTTPRequestHandler):
    backend: ExternalBackend

    def _send(self, data: object, status: int = HTTPStatus.OK) -> None:
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            params = parse_qs(parsed.query)
            board = params.get("board", [None])[0]
            theme = params.get("theme", ["dark"])[0]
            message = params.get("message", [""])[0]
            payload = render_page(self.backend, board, theme, message).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        elif path == "/styles.css":
            filename = Path(path[1:])
            asset = WEB_DIRECTORY / filename
            payload = asset.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", WEB_TYPES[asset.suffix])
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        elif path.startswith("/assets/"):
            filename = Path(path.removeprefix("/assets/"))
            if filename.name != str(filename) or filename.suffix not in ASSET_TYPES:
                self._send({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            asset = ASSET_DIRECTORY / filename
            if not asset.is_file():
                self._send({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            payload = asset.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ASSET_TYPES[asset.suffix])
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        elif path == "/api/status":
            self._send({"mode": self.backend.mode, "address": self.backend.address})
        elif path == "/api/boards":
            self._send(self.backend.request("list_boards"))
        elif path == "/api/board":
            name = parse_qs(urlparse(self.path).query).get("name", [BOARD_NAME])[0]
            self._send(self.backend.board(name))
        else:
            self._send({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            body = {key: values[0] for key, values in parse_qs(raw).items()}
            theme = body.pop("theme", "dark")
            board = body.get("board")
            if path == "/theme":
                message = f"Theme changed to {theme}."
            elif path == "/action":
                action = body.pop("action")
                if action == "add_item":
                    item = {
                        "kind": "task",
                        "item_id": next_task_id(self.backend, board),
                        "title": body.pop("title"),
                        "points": 1,
                        "stage": body.pop("stage"),
                    }
                    result = self.backend.request("add_item", board=board, item=item)
                else:
                    result = self.backend.request(action, **body)
                message = ("Action completed." if result.get("ok") else
                           f'Rejected: {result.get("message", "request rejected")}')
            else:
                self._send({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            location = "/?" + urlencode({
                "board": board or "",
                "theme": theme,
                "message": message,
            })
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (ValueError, KeyError, ServerConnectionError) as error:
            location = "/?" + urlencode({
                "board": board if "board" in locals() and board else "",
                "theme": theme if "theme" in locals() else "dark",
                "message": f"Error: {error}",
            })
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, format: str, *args) -> None:
        print(f"[web] {self.address_string()} - {format % args}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Giraffe browser demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--server-host", default="127.0.0.1",
                        help="TCP server host")
    parser.add_argument("--server-port", type=int, default=5050,
                        help="TCP server port")
    args = parser.parse_args(argv)

    backend = ExternalBackend(args.server_host, args.server_port)
    WebHandler.backend = backend
    web_server = ThreadingHTTPServer((args.host, args.port), WebHandler)
    print(f"Open http://{args.host}:{web_server.server_address[1]} in your browser")
    try:
        web_server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping web demo")
    finally:
        web_server.shutdown()
        web_server.server_close()
        backend.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
