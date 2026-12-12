"""The to-dos, kept in one JSON file in the extension's own directory.

Every method is synchronous and touches only memory and that file, so on
the server's one event loop each runs whole: a tool call and a page request
never interleave inside one. Writes go to a temporary file first and replace
the old one, so a crash leaves the previous list, never half of one.
"""

from __future__ import annotations

import os
import secrets
import time
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Who = Literal["assistant", "you"]

#: Two open to-dos this alike are one: the same intent said twice.
SAME = 0.85
#: ... or when one wording holds this much of the other (see ``repeats``).
COVERS = 0.9
#: ``complete`` ticks the best match at least this good, and clearly ahead.
MATCH = 0.6
#: A new to-do names the open ones at least this alike, so the assistant can
#: tick one the same words finish ("牙医约好了" after "约牙医").
RELATED = 0.5


class Todo(BaseModel):
    id: str
    text: str
    due: date | None = None
    by: Who
    created_at: float
    done_at: float | None = None
    done_by: Who | None = None
    #: Where it was said: the chat, the run, the message's place in that run
    #: (lovia's ``{run, index}``; older to-dos lack it), and the words.
    session_id: str | None = None
    run_id: str | None = None
    index: int | None = None
    quote: str | None = None


class Chat(BaseModel):
    title: str | None = None
    gone: bool = False


class _File(BaseModel):
    todos: list[Todo] = Field(default_factory=list)
    chats: dict[str, Chat] = Field(default_factory=dict)


def normalized(text: str) -> str:
    """What two wordings of one to-do share: letters and digits, any case."""
    return "".join(c for c in text.casefold() if c.isalnum())


def likeness(a: str, b: str) -> float:
    a, b = normalized(a), normalized(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def cover(a: str, b: str) -> float:
    """How much of the shorter wording the longer holds, in order: 1.0 when
    one is the other with words left out ("交报销单", "交今年的报销单")."""
    a, b = normalized(a), normalized(b)
    if min(len(a), len(b)) < 2:
        return 0.0
    blocks = SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks) / min(len(a), len(b))


def repeats(todo: Todo, text: str, due: date | None) -> bool:
    """Whether ``text`` says ``todo`` again: nearly the same words, or one
    wording held in the other when neither is tiny and their days agree."""
    if likeness(todo.text, text) >= SAME:
        return True
    if due is not None and todo.due is not None and due != todo.due:
        return False
    short = min(len(normalized(todo.text)), len(normalized(text)))
    return short >= 4 and cover(todo.text, text) >= COVERS


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._data = (
            _File.model_validate_json(path.read_text("utf-8")) if path.exists() else _File()
        )
        self._doubted: set[str] = set()

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(self._data.model_dump_json(indent=1), "utf-8")
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ reading -

    @property
    def todos(self) -> list[Todo]:
        return list(self._data.todos)

    def get(self, todo_id: str) -> Todo | None:
        return next((t for t in self._data.todos if t.id == todo_id), None)

    def open(self) -> list[Todo]:
        return [t for t in self._data.todos if t.done_at is None]

    def chat(self, session_id: str) -> Chat | None:
        return self._data.chats.get(session_id)

    # ------------------------------------------------------------ writing -

    def note(
        self,
        text: str,
        *,
        due: date | None = None,
        session_id: str | None = None,
        run_id: str | None = None,
        index: int | None = None,
        quote: str | None = None,
    ) -> tuple[Todo, bool]:
        """The assistant heard a to-do: the new one and ``True``, or the open
        one it repeats and ``False`` (given a date it lacked)."""
        same = next((t for t in self.open() if repeats(t, text, due)), None)
        if same is not None:
            if due is not None and same.due is None:
                same.due = due
                self._save()
            return same, False
        todo = Todo(
            id=secrets.token_hex(4),
            text=text,
            due=due,
            by="assistant",
            created_at=time.time(),
            session_id=session_id,
            run_id=run_id,
            index=index,
            quote=quote,
        )
        self._data.todos.append(todo)
        if session_id is not None:
            self._data.chats.setdefault(session_id, Chat())
        self._save()
        return todo, True

    def related(self, todo: Todo) -> list[Todo]:
        """The other open to-dos that share much of ``todo``'s words, likest first."""
        scored = [
            (max(likeness(t.text, todo.text), cover(t.text, todo.text)), t)
            for t in self.open()
            if t.id != todo.id
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [t for score, t in scored if score >= RELATED][:3]

    def add(self, text: str, due: date | None = None) -> Todo:
        """One the user typed in: taken as it is, never merged."""
        todo = Todo(id=secrets.token_hex(4), text=text, due=due, by="you", created_at=time.time())
        self._data.todos.append(todo)
        self._save()
        return todo

    def restore(self, todo: Todo) -> Todo:
        """Put back one just removed (an undo), as it was."""
        found = self.get(todo.id)
        if found is not None:
            return found
        self._data.todos.append(todo)
        if todo.session_id is not None:
            self._data.chats.setdefault(todo.session_id, Chat())
        self._save()
        return todo

    def edit(self, todo_id: str, **changes: object) -> Todo | None:
        """Change ``text``, ``due`` or ``done`` (a bool) of one; ``None`` when
        there is no such to-do."""
        todo = self.get(todo_id)
        if todo is None:
            return None
        if "text" in changes:
            todo.text = str(changes["text"])
        if "due" in changes:
            todo.due = changes["due"]  # type: ignore[assignment]
        if "done" in changes:
            self._set_done(todo, bool(changes["done"]), "you")
        self._save()
        return todo

    def _set_done(self, todo: Todo, done: bool, by: Who) -> None:
        if done and todo.done_at is None:
            todo.done_at, todo.done_by = time.time(), by
        elif not done:
            todo.done_at = todo.done_by = None

    def remove(self, todo_id: str) -> bool:
        kept = [t for t in self._data.todos if t.id != todo_id]
        if len(kept) == len(self._data.todos):
            return False
        self._data.todos = kept
        self._save()
        return True

    def complete(self, match: str) -> Todo | list[Todo]:
        """Tick the open to-do ``match`` names, by id or by its words: the one
        ticked, or the candidates when no single one clearly is."""
        found = self.get(match.strip())
        if found is not None and found.done_at is None:
            self._set_done(found, True, "assistant")
            self._save()
            return found
        ranked = sorted(
            ((max(likeness(t.text, match), cover(t.text, match)), t) for t in self.open()),
            key=lambda pair: pair[0],
            reverse=True,
        )
        top, best = ranked[0] if ranked else (0.0, None)
        runner_up = ranked[1][0] if len(ranked) > 1 else 0.0
        if best is not None and top >= MATCH and runner_up < top - 0.1:
            self._set_done(best, True, "assistant")
            self._save()
            return best
        return [t for score, t in ranked if score >= 0.3][:5]

    # -------------------------------------------------------------- chats -

    def unknown_chats(self) -> list[str]:
        """The chats to-dos came from whose title is not known, or may have
        changed unseen."""
        return [
            sid
            for sid, chat in self._data.chats.items()
            if not chat.gone and (chat.title is None or sid in self._doubted)
        ]

    def doubt_chats(self) -> None:
        """What we know of every chat may be stale: the events that would
        have said so were missed (no listener yet, or it reconnected)."""
        self._doubted = set(self._data.chats)

    def retitle(self, session_id: str, title: str | None) -> None:
        self._doubted.discard(session_id)
        chat = self._data.chats.get(session_id)
        if chat is not None and chat.title != title:
            chat.title = title
            self._save()

    def chats_gone(self, session_ids: list[str] | None) -> None:
        """Chats deleted (``None``: every one). Their to-dos stay."""
        changed = False
        for sid, chat in self._data.chats.items():
            if (session_ids is None or sid in session_ids) and not chat.gone:
                self._doubted.discard(sid)
                chat.gone = changed = True
        if changed:
            self._save()
