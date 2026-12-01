"""
board.py - Board state and rules for Giraffe.

Author:  Ayush Jain (ayushjain_01)
Team:    404NotFound (Ayush Jain, Bhuvana Kanakam, Prithvi Sunilkumar)
Course:  95-895 Python Systems Fundamentals, Fall 2026, Mini 2
Part of: M1 Domain Model

What lives here:
  - Board-owned state, validated operations, and defensive item snapshots
    (Ayush Jain)
  - Persistence: Board.save() and load_board() (Prithvi Sunilkumar)

AI Use: None for the board rules (Ayush). Persistence section (Prithvi):
I used Claude to help draft save/load and its error handling. I reviewed
and tested every line and can explain all of it. Cited in the README.
"""
from __future__ import annotations  # lets str | None hints work on Python 3.9
import json
import os
import tempfile
from copy import deepcopy
from items import BoardItem, User, WorkflowStage, item_from_dict
from errors import InvalidBoardError, InvalidStageError, NotFoundError, DuplicateIDError, StageFullError, InvalidUserError, AlreadyClaimedError

class Board:
    """
    Owns a board's members, stages and items.
    """

    def __init__(self, name: str) -> None:
        if not isinstance(name, str) or not name.strip():
            raise InvalidBoardError("Board name must be a non-empty string.")
        self._name = name.strip()
        self._users: dict[str, User] = {}
        self._stages: dict[str, WorkflowStage] = {}
        self._items: dict[str, BoardItem] = {}

    @property
    def name(self) -> str:
        return self._name

    @property
    def users(self) -> tuple[User, ...]:
        return tuple(self._users.values())

    @property
    def stages(self) -> tuple[WorkflowStage, ...]:
        return tuple(self._stages.values())

    @property
    def items(self) -> tuple[BoardItem, ...]:
        """Returns detached snapshots, instead of board-owned mutable items."""
        return tuple(deepcopy(item) for item in self._items.values())

    def get_item(self, item_id: str) -> BoardItem:
        """Returns a detached snapshot of the item's current state."""
        if item_id not in self._items:
            raise NotFoundError(f"Item {item_id!r} does not exist")
        return deepcopy(self._items[item_id])

    def add_user(self, user: User) -> None:
        if not isinstance(user, User):
            raise InvalidUserError("Expected a User object")

        if not isinstance(user.user_id, str) or not user.user_id.strip():
            raise InvalidUserError("User ID must be a non-empty string")
        
        if not isinstance(user.name, str) or not user.name.strip():
            raise InvalidUserError("User name cannot be empty")
        if user.user_id in self._users:
            raise DuplicateIDError(
                f"User {user.user_id!r} already exists"
            )

        self._users[user.user_id] = user

    def add_stage(self, stage: WorkflowStage) -> None:
        if not isinstance(stage, WorkflowStage):
            raise InvalidStageError("Expected a WorkflowStage object")
        if not isinstance(stage.name, str) or not stage.name.strip():
            raise InvalidStageError("Stage name cannot be empty")

        if stage.limit is not None:
            if type(stage.limit) is not int or stage.limit < 0:
                raise InvalidStageError(
                    "Stage limit must be a non-negative integer or None"
                )

        if stage.name in self._stages:
            raise DuplicateIDError(
                f"Stage {stage.name!r} already exists"
            )

        self._stages[stage.name] = stage

    def add_item(self, item: BoardItem) -> None:
        """Add a valid item without violating board rules."""
        if not isinstance(item, BoardItem):
            raise InvalidBoardError("Expected a BoardItem object")
        item = deepcopy(item)
        item.validate()

        if item.item_id in self._items:
            raise DuplicateIDError(
                f"Item {item.item_id!r} already exists"
            )

        if item.stage not in self._stages:
            raise NotFoundError(
                f"Stage {item.stage!r} does not exist"
            )

        if item.owner is not None and item.owner not in self._users:
            raise NotFoundError(
                f"User {item.owner!r} is not a board member"
            )

        stage = self._stages[item.stage]
        count = sum(
            existing.stage == stage.name
            for existing in self._items.values()
        )

        if stage.limit is not None and count >= stage.limit:
            raise StageFullError(
                f"Stage {stage.name!r} has reached its limit"
            )

        # Maintain's a local object so the caller cannot bypass board rules.
        self._items[item.item_id] = item

    def claim(self, item_id: str, user_id: str) -> None:
        """Assign an unclaimed item and move it out of ``Unclaimed``."""
        if item_id not in self._items:
            raise NotFoundError(
                f"Item {item_id!r} does not exist"
            )

        if user_id not in self._users:
            raise NotFoundError(
                f"User {user_id!r} is not a board member"
            )

        item = self._items[item_id]

        if item.is_claimed:
            raise AlreadyClaimedError(
                f"Item {item_id!r} already belongs to {item.owner!r}"
            )

        if item.stage == "Unclaimed":
            if "To Do" not in self._stages:
                raise InvalidStageError(
                    "A claimed item needs a 'To Do' stage"
                )

            stage = self._stages["To Do"]
            count = sum(
                existing.stage == "To Do"
                for existing in self._items.values()
            )
            if stage.limit is not None and count >= stage.limit:
                raise StageFullError(
                    f"Stage {stage.name!r} has reached its limit"
                )

        item.set_owner(user_id)
        if item.stage == "Unclaimed":
            item.set_stage("To Do")

    def move(self, item_id: str, stage_name: str) -> None:
        """Move an item without exceeding the destination's limit."""
        if item_id not in self._items:
            raise NotFoundError(
                f"Item {item_id!r} does not exist"
            )

        if stage_name not in self._stages:
            raise NotFoundError(
                f"Stage {stage_name!r} does not exist"
            )

        item = self._items[item_id]

        # Already there: no state or history change is needed.
        if item.stage == stage_name:
            return

        stage = self._stages[stage_name]
        count = sum(
            existing.stage == stage_name
            for existing in self._items.values()
        )

        if stage.limit is not None and count >= stage.limit:
            raise StageFullError(
                f"Stage {stage_name!r} has reached its limit"
            )

        item.set_stage(stage_name)

    def add_comment(self, item_id: str, text: str) -> None:
        """Add a non-empty comment to an item's history."""
        if item_id not in self._items:
            raise NotFoundError(
                f"Item {item_id!r} does not exist"
            )

        if not isinstance(text, str) or not text.strip():
            raise InvalidBoardError("Comment cannot be empty")

        self._items[item_id].add_note(f"Comment: {text.strip()}")

    def describe(self) -> str:
        """Return a readable summary without changing board state."""
        lines = [f"Board: {self.name}"]

        for stage in self._stages.values():
            stage_items = [
                item
                for item in self._items.values()
                if item.stage == stage.name
            ]

            limit = "unlimited" if stage.limit is None else stage.limit
            lines.append(
                f"\n{stage.name} ({len(stage_items)}/{limit})"
            )

            if not stage_items:
                lines.append("  (empty)")

            for item in stage_items:
                lines.append(f"  {item.describe()}")

        return "\n".join(lines)

    def delete_item(self, item_id: str) -> None:
        """Remove an existing item from the board."""
        if item_id not in self._items:
            raise NotFoundError(
                f"Item {item_id!r} does not exist"
            )

        del self._items[item_id]

    def edit_item(
        self,
        item_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
    ) -> None:
        """Update an item's text after validating every supplied field."""
        if item_id not in self._items:
            raise NotFoundError(
                f"Item {item_id!r} does not exist"
            )

        if title is not None:
            if not isinstance(title, str) or not title.strip():
                raise InvalidBoardError(
                    "Title must be a non-empty string"
                )

        if description is not None:
            if not isinstance(description, str):
                raise InvalidBoardError(
                    "Description must be a string"
                )

        item = self._items[item_id]

        # Commit only after all supplied fields have passed validation.
        if title is not None:
            item.title = title.strip()

        if description is not None:
            item.description = description

        if title is not None or description is not None:
            item.add_note("Item text updated")
    def __repr__(self) -> str:
        """Return a compact diagnostic summary."""
        return (
            f"Board({self.name!r}, users={len(self._users)}, "
            f"stages={len(self._stages)}, items={len(self._items)})"
        )

    def __eq__(self, other: object) -> bool:
        """Compare domain state, including workflow order and item history."""
        if not isinstance(other, Board):
            return NotImplemented
        return (
            self.name == other.name
            and self._users == other._users
            and tuple(self._stages.items()) == tuple(other._stages.items())
            and self._items == other._items
        )

    # -----------------------------------------------------------------------
    # Persistence (Author: Prithvi Sunilkumar)
    # -----------------------------------------------------------------------

    def save(self, path: str) -> None:
        """Write the whole board to a JSON file.

        Stages are saved as a list so their order (the workflow order)
        survives. Each item's to_dict() includes its "kind", which is how
        load_board() knows which class to rebuild.
        """
        data = {
            "name": self._name,
            "users": [user.to_dict() for user in self._users.values()],
            "stages": [stage.to_dict() for stage in self._stages.values()],
            "items": [item.to_dict() for item in self._items.values()],
        }

        # Build the full JSON text first, so a serialization error cannot
        # leave a half-written file behind.
        text = json.dumps(data, indent=2)

        # M2 (Sean's feedback): never write over the real file directly.
        # Write a temp file next to it, then swap it in with os.replace,
        # which happens in one step. If we crash while writing, only the
        # temp file is broken and the old board file is still whole.
        #
        # M3 (Lecture 9): every save gets its OWN temp file name. With one
        # shared "board.json.tmp", two saves at the same moment write into
        # the same temp file, and the second os.replace finds nothing to
        # swap (FileNotFoundError). The server's lock already stops that;
        # this makes save() safe even if a caller forgets the lock.
        folder = os.path.dirname(os.path.abspath(path))
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(
                dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())  # make sure the bytes reach the disk
            os.replace(tmp_path, path)
        except OSError as e:
            # Clean up the broken temp file; the old board file is untouched.
            if tmp_path is not None and os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise InvalidBoardError(f"Could not save board to {path!r}: {e}") from e


# ---------------------------------------------------------------------------
# Persistence (Author: Prithvi Sunilkumar)
# load_board() rebuilds a Board only through its public methods, so every
# rule (valid users, stage limits, owners must be members) runs again on
# loaded data, and nothing outside Board touches _items.
# ---------------------------------------------------------------------------

def load_board(path: str) -> Board:
    """Read a board saved by Board.save() and rebuild it.

    Raises InvalidBoardError if the file is missing, is not valid JSON,
    or does not have the expected shape. Rule violations in the data
    (e.g. a duplicate ID or an over-full stage) raise the same custom
    errors the Board methods raise.
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise InvalidBoardError(f"Could not read board file {path!r}: {e}") from e
    except json.JSONDecodeError as e:
        raise InvalidBoardError(f"Board file {path!r} is not valid JSON: {e}") from e

    if not isinstance(data, dict):
        raise InvalidBoardError("Board file must contain a JSON object")

    missing = [key for key in ("name", "users", "stages", "items") if key not in data]
    if missing:
        raise InvalidBoardError(f"Board file is missing keys: {missing}")

    for key in ("users", "stages", "items"):
        if not isinstance(data[key], list):
            raise InvalidBoardError(f"{key!r} must be a list")

    board = Board(data["name"])

    try:
        # Order matters: users and stages must exist before any item,
        # because add_item checks that the item's stage and owner exist.
        for user_data in data["users"]:
            board.add_user(User.from_dict(user_data))
        for stage_data in data["stages"]:
            board.add_stage(WorkflowStage.from_dict(stage_data))
        for item_data in data["items"]:
            board.add_item(item_from_dict(item_data))
    except (TypeError, AttributeError) as e:
        # from_dict(**data) raises TypeError on missing/extra fields, and
        # AttributeError if an entry is not a dict at all.
        raise InvalidBoardError(f"Board file has a malformed entry: {e}") from e

    return board
