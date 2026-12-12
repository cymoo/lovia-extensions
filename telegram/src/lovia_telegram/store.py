"""What the bridge keeps in the extension's data directory.

``account.json`` is the bot: its token, who it is, and the Telegram user it
serves (or the code that pairs one). ``state.json`` is the update offset, the
lovia chat of each Telegram chat, and the cards still waiting for a tap. Both
are owner-only (0600) and replaced whole, so a crash leaves the old file or
the new one.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Account:
    token: str
    bot_id: int
    username: str
    #: The Telegram user that paired: the only one served. None while pairing.
    owner: int | None = None
    #: The six digits that pair, while nobody has.
    code: str | None = None


@dataclass
class State:
    #: ``getUpdates``' offset: the next update not yet seen.
    offset: int = 0
    #: Telegram chat id (as text) → the lovia chat it talks in.
    chats: dict[str, str] = field(default_factory=dict)
    #: Telegram chat id → the ``workspace_mode``/``workspace_root`` its lovia
    #: chat was made with: those of the chat before it, kept across ``/new``.
    carried: dict[str, dict[str, str]] = field(default_factory=dict)
    last_message_at: float | None = None
    #: Approval and question cards still open, by their key: their buttons
    #: work after a restart too.
    cards: dict[str, dict[str, Any]] = field(default_factory=dict)


def _write(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)  # 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


class Store:
    def __init__(self, data: Path) -> None:
        self._account = Path(data) / "account.json"
        self._state = Path(data) / "state.json"
        self.state = self._load_state()

    def account(self) -> Account | None:
        doc = _read(self._account)
        try:
            found = Account(
                token=str(doc["token"]),
                bot_id=int(doc["bot_id"]),
                username=str(doc["username"]),
                owner=int(doc["owner"]) if doc.get("owner") is not None else None,
                code=str(doc["code"]) if doc.get("code") else None,
            )
        except (KeyError, TypeError, ValueError):
            return None
        return found if found.token else None

    def save_account(self, account: Account) -> None:
        _write(self._account, asdict(account))

    def forget(self) -> None:
        """Drop the account and all that belonged to it."""
        self._account.unlink(missing_ok=True)
        self.state = State()
        self._state.unlink(missing_ok=True)

    def _load_state(self) -> State:
        doc = _read(self._state)
        known = {k: doc[k] for k in State.__dataclass_fields__ if k in doc}
        try:
            return State(**known)
        except TypeError:
            return State()

    def save(self) -> None:
        _write(self._state, asdict(self.state))
