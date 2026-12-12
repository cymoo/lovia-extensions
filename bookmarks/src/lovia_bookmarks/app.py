"""The routes the message action and the Bookmarks page use. Everything about
a chat comes from lovia's own ``GET /api/sessions/{id}``, over ``ctx.api``."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from lovia.web.extensions import Extension, ExtensionContext
from pydantic import BaseModel, Field

from .store import Bookmark, Role, Store

log = logging.getLogger("lovia_bookmarks")

#: Longest excerpt kept of a message.
EXCERPT_MAX = 280

_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MARKS = re.compile(r"^\s{0,3}(?:#{1,6}\s+|>\s?|[-*+]\s+|\d+[.)]\s+)|[*_`~]{1,3}", re.M)


def excerpt(markdown: str) -> str:
    """A message's Markdown as one plain line, cut short."""
    text = " ".join(_MARKS.sub("", _LINK.sub(r"\1", markdown)).split())
    return text[: EXCERPT_MAX - 1] + "…" if len(text) > EXCERPT_MAX else text


def locate(entries: list[dict[str, Any]], ref: str, role: Role) -> tuple[str, int] | None:
    """The ``{run, index}`` of a message as a message action names it: a user
    message by its ref, a reply by its question's — the reply's first answer."""
    for i, msg in enumerate(entries):
        if msg.get("role") != "user" or msg.get("ref") != ref:
            continue
        if role == "user":
            at = msg.get("at")
        else:
            after = entries[i + 1 :]
            ends = next((j for j, m in enumerate(after) if m.get("role") == "user"), len(after))
            at = next((m.get("at") for m in after[:ends] if m.get("role") == "assistant"), None)
        return (at["run"], at["first"]) if at else None
    return None


def holds(entries: list[dict[str, Any]], run: str, index: int) -> bool:
    """Whether the chat still has that entry (a rewind cuts it for good)."""
    return any(
        (at := m.get("at")) and at["run"] == run and at["first"] <= index <= at["last"]
        for m in entries
    )


class BookmarkIn(BaseModel):
    session_id: str
    ref: str
    role: Role
    text: str = Field(default="", max_length=1_000_000)


class NotePatch(BaseModel):
    note: str = Field(max_length=500)


class BookmarkOut(Bookmark):
    #: ``chat``: the chat was deleted; ``message``: rewound out of it.
    gone: str | None = None


def build_router(store: Store, api: Any) -> APIRouter:
    router = APIRouter()

    async def chat(session_id: str) -> dict[str, Any] | None:
        res = await api.get(f"/api/sessions/{session_id}")
        res.raise_for_status()
        return res.json()

    @router.get("/items", response_model=list[Bookmark])
    async def items() -> list[Bookmark]:
        """What is bookmarked, as stored: the message action's pressed state."""
        return store.all()

    @router.post("/items", response_model=Bookmark, status_code=201)
    async def add(body: BookmarkIn, response: Response) -> Bookmark:
        key = (body.session_id, body.ref, body.role)
        detail = None
        if store.find(*key) is None:
            detail = await chat(body.session_id)
        # Asked again: another tab may have added it while the chat was read.
        if (same := store.find(*key)) is not None:
            response.status_code = 200
            return same
        assert detail is not None
        if detail.get("exists") is False:
            raise HTTPException(404, "no such chat")
        place = locate(detail.get("entries") or [], body.ref, body.role)
        if place is None:
            raise HTTPException(404, "that message is not in the chat")
        return store.add(
            session_id=body.session_id,
            ref=body.ref,
            role=body.role,
            run=place[0],
            index=place[1],
            excerpt=excerpt(body.text),
            title=detail.get("title"),
        )

    @router.get("/listing", response_model=list[BookmarkOut])
    async def listing() -> list[BookmarkOut]:
        """Every bookmark, newest first, with whether its chat and its message
        are still there. Each chat is read once."""
        bookmarks = store.all()
        ids = sorted({b.session_id for b in bookmarks})

        async def one(session_id: str) -> dict[str, Any] | None:
            try:
                return await chat(session_id)
            except Exception as exc:  # unknown is not gone: show it as it was
                log.warning("chat %s: %s", session_id, exc)
                return None

        chats = dict(zip(ids, await asyncio.gather(*(one(sid) for sid in ids)), strict=True))
        out = []
        for b in bookmarks:
            gone = None
            detail = chats[b.session_id]
            if detail is not None and detail.get("exists") is False:
                gone = "chat"
            elif detail is not None:
                store.retitle(b.session_id, detail.get("title"))
                if not holds(detail.get("entries") or [], b.run, b.index):
                    gone = "message"
            out.append(BookmarkOut(**b.model_dump(), gone=gone))
        return out

    @router.patch("/items/{bookmark_id}", response_model=Bookmark)
    async def note(bookmark_id: str, body: NotePatch) -> Bookmark:
        found = store.set_note(bookmark_id, " ".join(body.note.split()))
        if found is None:
            raise HTTPException(404, "no such bookmark")
        return found

    @router.delete("/items/{bookmark_id}", status_code=204)
    async def remove(bookmark_id: str) -> Response:
        if not store.remove(bookmark_id):
            raise HTTPException(404, "no such bookmark")
        return Response(status_code=204)

    @router.post("/items/restore", response_model=Bookmark, status_code=201)
    async def restore(body: Bookmark) -> Bookmark:
        """Undo a removal: the bookmark as the page was sent it."""
        return store.restore(body)

    return router


def build(ctx: ExtensionContext) -> Extension:
    store = Store(ctx.data / "bookmarks.json")
    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["view.js"],
        styles=["view.css"],
        router=build_router(store, ctx.api),
    )
