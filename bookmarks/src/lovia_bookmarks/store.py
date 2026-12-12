"""The bookmarks, kept in one JSON file in the extension's own directory.

Every method is synchronous and touches only memory and that file, so on the
server's one event loop each runs whole. Writes go to a temporary file first
and replace the old one, so a crash leaves the previous list, never half of one.
"""

from __future__ import annotations

import os
import secrets
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Role = Literal["user", "assistant"]


class Bookmark(BaseModel):
    id: str
    session_id: str
    #: The message action's ``msg.ref``: a reply carries its question's, so
    #: ``(session_id, ref, role)`` names one message.
    ref: str
    role: Role
    #: Where it is in the chat's record, for ``openChat(id, { entry })``.
    run: str
    index: int
    #: A rewind cut it out of the chat.
    lost: bool = False
    excerpt: str
    #: The chat's title when last seen: what a deleted chat is still shown as.
    title: str | None = None
    note: str = ""
    created_at: float = Field(default_factory=time.time)


class _File(BaseModel):
    bookmarks: list[Bookmark] = Field(default_factory=list)


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._data = (
            _File.model_validate_json(path.read_text("utf-8")) if path.exists() else _File()
        )

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(self._data.model_dump_json(indent=1), "utf-8")
        os.replace(tmp, self.path)

    def all(self) -> list[Bookmark]:
        """Newest first."""
        return sorted(self._data.bookmarks, key=lambda b: b.created_at, reverse=True)

    def get(self, bookmark_id: str) -> Bookmark | None:
        return next((b for b in self._data.bookmarks if b.id == bookmark_id), None)

    def find(self, session_id: str, ref: str, role: Role) -> Bookmark | None:
        return next(
            (
                b
                for b in self._data.bookmarks
                if (b.session_id, b.ref, b.role) == (session_id, ref, role)
            ),
            None,
        )

    def add(self, **fields: object) -> Bookmark:
        bookmark = Bookmark(id=secrets.token_hex(4), **fields)  # type: ignore[arg-type]
        self._data.bookmarks.append(bookmark)
        self._save()
        return bookmark

    def restore(self, bookmark: Bookmark) -> Bookmark:
        """Put back one just removed (an undo), as it was."""
        same = self.get(bookmark.id) or self.find(bookmark.session_id, bookmark.ref, bookmark.role)
        if same is not None:
            return same
        self._data.bookmarks.append(bookmark)
        self._save()
        return bookmark

    def set_note(self, bookmark_id: str, note: str) -> Bookmark | None:
        bookmark = self.get(bookmark_id)
        if bookmark is not None:
            bookmark.note = note
            self._save()
        return bookmark

    def remove(self, bookmark_id: str) -> bool:
        kept = [b for b in self._data.bookmarks if b.id != bookmark_id]
        if len(kept) == len(self._data.bookmarks):
            return False
        self._data.bookmarks = kept
        self._save()
        return True

    def lose(self, bookmark_ids: set[str]) -> None:
        if bookmark_ids:
            for b in self._data.bookmarks:
                b.lost = b.lost or b.id in bookmark_ids
            self._save()

    def retitle(self, session_id: str, title: str | None) -> None:
        changed = False
        for b in self._data.bookmarks:
            if b.session_id == session_id and b.title != title:
                b.title, changed = title, True
        if changed:
            self._save()
