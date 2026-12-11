"""What the bridge keeps in the extension's data directory.

``account.json`` is the bot's credentials; ``state.json`` is the cursor, the
chat of each WeChat peer and the last ``context_token`` each sent. Both are
owner-only and replaced whole, so a crash leaves the old file or the new one.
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
    bot_id: str
    base_url: str
    #: The ``ilink_user_id`` that scanned the binding QR: the only peer served.
    owner: str


@dataclass
class State:
    cursor: str = ""
    #: WeChat peer → the lovia chat it talks in.
    chats: dict[str, str] = field(default_factory=dict)
    #: WeChat peer → the ``workspace_mode``/``workspace_root`` its chat was
    #: made with: those of the chat before it, kept across ``/new``.
    carried: dict[str, dict[str, str]] = field(default_factory=dict)
    #: WeChat peer → the ``context_token`` of its latest message.
    context_tokens: dict[str, str] = field(default_factory=dict)
    last_message_at: float | None = None
    #: Epoch seconds until which the server asked to be left alone (-14).
    pause_until: float | None = None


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
            found = Account(**{k: str(doc[k]) for k in ("token", "bot_id", "base_url", "owner")})
        except KeyError:
            return None
        return found if found.token and found.owner else None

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
