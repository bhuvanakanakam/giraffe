"""Tests for the Python-rendered browser UI."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import web_demo  # noqa: E402


def sample_board(name: str) -> dict:
    return {
        "name": name,
        "users": [{"user_id": "ana", "name": "Ana"}],
        "stages": [
            {"name": "Unclaimed", "limit": None},
            {"name": "Done", "limit": None},
        ],
        "items": [{
            "kind": "chore",
            "item_id": "c1",
            "title": "Take out trash",
            "description": "Bins",
            "stage": "Unclaimed",
            "owner": None,
            "history": ["Comment: Put bins out tonight"],
            "due_date": "2026-11-20",
        }],
    }


class FakeBackend:
    mode = "external server"
    address = "127.0.0.1:5050"

    def request(self, action: str, **fields) -> dict:
        if action == "list_boards":
            return {"ok": True, "data": ["Chores", "Referrals"]}
        if action == "get_board":
            return {"ok": True, "data": sample_board(fields["board"])}
        raise AssertionError(f"unexpected action: {action}")

    def board(self, name: str) -> dict:
        return self.request("get_board", board=name)


class TestRenderedWebDemo(unittest.TestCase):
    def test_next_task_id_uses_first_available_c_number(self):
        self.assertEqual(web_demo.next_task_id(FakeBackend(), "Chores"), "c2")

    def test_renders_selected_board_and_visible_comment_history(self):
        page = web_demo.render_page(FakeBackend(), "Chores", theme="light")

        self.assertIn("Chores", page)
        self.assertIn("Referrals", page)
        self.assertIn("Take out trash", page)
        self.assertIn("Put bins out tonight", page)
        self.assertIn("item-history", page)
        self.assertIn('data-theme="light"', page)

    def test_ui_is_python_rendered_without_old_controls_or_javascript(self):
        page = web_demo.render_page(FakeBackend(), "Chores")

        self.assertIn("<form", page)
        self.assertIn("action=\"/action\"", page)
        self.assertNotIn("app.js", page)
        self.assertNotIn("Server mode", page)
        self.assertNotIn("Night", page)

    def test_separate_files_exist(self):
        self.assertTrue((web_demo.WEB_DIRECTORY / "index.html").is_file())
        self.assertTrue((web_demo.WEB_DIRECTORY / "styles.css").is_file())
        self.assertFalse((web_demo.WEB_DIRECTORY / "app.js").exists())


if __name__ == "__main__":
    unittest.main()
