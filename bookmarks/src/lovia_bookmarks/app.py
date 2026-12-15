"""The routes the message action and the Bookmarks page use. What a chat is
called, and whether it is still there, comes from lovia's own
``GET /api/sessions?ids=``, over ``ctx.api``; which messages a rewind cut,
from following ``ctx.events()``."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, HTTPException, Response
from lovia.web.extensions import Extension, ExtensionContext
from pydantic import BaseModel, Field

from .store import Bookmark, Role, Store

log = logging.getLogger("lovia_bookmarks")

#: Longest excerpt kept of a message.
EXCERPT_MAX = 280
#: The most chats one ``GET /api/sessions?ids=`` reads.
IDS_MAX = 100

_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MARKS = re.compile(r"^\s{0,3}(?:#{1,6}\s+|>\s?|[-*+]\s+|\d+[.)]\s+)|[*_`~]{1,3}", re.M)


def excerpt(markdown: str) -> str:
    """A message's Markdown as one plain line, cut short."""
    text = " ".join(_MARKS.sub("", _LINK.sub(r"\1", markdown)).split())
    return text[: EXCERPT_MAX - 1] + "…" if len(text) > EXCERPT_MAX else text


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
    #: The message action's ``msg.entry``.
    run: str
    index: int
    text: str = Field(default="", max_length=1_000_000)


class NotePatch(BaseModel):
    note: str = Field(max_length=500)


class BookmarkOut(Bookmark):
    #: ``chat``: the chat was deleted; ``message``: rewound out of it.
    gone: str | None = None


def build_router(store: Store, api: Any) -> APIRouter:
    router = APIRouter()

    async def chats(ids: list[str]) -> dict[str, dict[str, Any]]:
        """Those chats' rows by id; a deleted chat's is left out."""
        rows: list[dict[str, Any]] = []
        for i in range(0, len(ids), IDS_MAX):
            res = await api.get("/api/sessions", params={"ids": ",".join(ids[i : i + IDS_MAX])})
            res.raise_for_status()
            rows += res.json()
        return {row["id"]: row for row in rows}

    @router.get("/items", response_model=list[Bookmark])
    async def items() -> list[Bookmark]:
        """What is bookmarked, as stored: the message action's pressed state."""
        return store.all()

    @router.post("/items", response_model=Bookmark, status_code=201)
    async def add(body: BookmarkIn, response: Response) -> Bookmark:
        key = (body.session_id, body.ref, body.role)
        if (same := store.find(*key)) is None:
            found = await chats([body.session_id])  # its title, and that it is there
            # Asked again: another tab may have added it while the chat was read.
            if (same := store.find(*key)) is None:
                if body.session_id not in found:
                    raise HTTPException(404, "no such chat")
                return store.add(
                    session_id=body.session_id,
                    ref=body.ref,
                    role=body.role,
                    run=body.run,
                    index=body.index,
                    excerpt=excerpt(body.text),
                    title=found[body.session_id].get("title"),
                )
        response.status_code = 200
        return same

    @router.get("/listing", response_model=list[BookmarkOut])
    async def listing() -> list[BookmarkOut]:
        """Every bookmark, newest first, with whether its chat and its message
        are still there."""
        bookmarks = store.all()
        try:
            found: dict[str, dict[str, Any]] | None = await chats(
                sorted({b.session_id for b in bookmarks})
            )
        except Exception as exc:  # unknown is not gone: show them as they were
            log.warning("chats: %s", exc)
            found = None
        out = []
        for b in bookmarks:
            gone = "message" if b.lost else None
            if found is not None and b.session_id not in found:
                gone = "chat"
            elif found is not None:
                store.retitle(b.session_id, found[b.session_id].get("title"))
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


async def rewound(store: Store, api: Any, session_id: str) -> None:
    """The chat was rewound: mark the bookmarks whose message it cut."""
    kept = [b for b in store.all() if b.session_id == session_id and not b.lost]
    if kept:
        res = await api.get(f"/api/sessions/{quote(session_id)}")
        res.raise_for_status()
        entries = res.json().get("entries") or []
        store.lose({b.id for b in kept if not holds(entries, b.run, b.index)})


async def recheck(store: Store, api: Any) -> None:
    """The events replay nothing: what a rewind cut while none were heard,
    from every chat that has a bookmark still in it."""
    for session_id in sorted({b.session_id for b in store.all() if not b.lost}):
        try:
            await rewound(store, api, session_id)
        except Exception as exc:  # a deleted chat, at every start: the listing says so
            log.debug("recheck of chat %s: %s", session_id, exc)


async def follow_events(store: Store, ctx: ExtensionContext) -> None:
    """Rewinds and new titles, from ``ctx.events()``, for as long as the
    server runs, whether or not a page is open."""
    async for event, data in ctx.events():
        if event == "open":  # (re)connected
            await recheck(store, ctx.api)
            continue
        session_id = data.get("session_id")
        if not isinstance(session_id, str):
            continue
        try:
            if event == "session_rewound":
                await rewound(store, ctx.api, session_id)
            elif event == "session_retitled":  # what a deleted chat stays called
                store.retitle(session_id, data.get("title"))
        except Exception as exc:  # one event's trouble must not end the listening
            log.warning("%s of chat %s: %s", event, session_id, exc)


def build(ctx: ExtensionContext) -> Extension:
    store = Store(ctx.data / "bookmarks.json")

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(follow_events(store, ctx))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["view.js"],
        styles=["view.css"],
        router=build_router(store, ctx.api),
        lifespan=lifespan,
    )
