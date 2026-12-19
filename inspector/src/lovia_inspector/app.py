"""The extension: the plugin that records each run, the routes the page
reads the record through, and a listener that deletes what a deleted or
rewound chat no longer has.

Routes that only read the record are plain ``def``: FastAPI runs them off
the loop, each with a connection of its own."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, HTTPException, Query, Response
from lovia import Agent
from lovia.web.extensions import Extension, ExtensionContext
from pydantic import BaseModel

from . import report
from .recorder import Recording
from .store import CAP, DAYS, Store

log = logging.getLogger("lovia_inspector")

#: The most chats one ``GET /api/sessions?ids=`` reads.
IDS_MAX = 100


class Status(BaseModel):
    paused: bool
    bytes: int = 0
    cap: int = CAP
    days: int = DAYS


class Paused(BaseModel):
    paused: bool


async def _chat(api: Any, session_id: str) -> dict[str, Any]:
    res = await api.get(f"/api/sessions/{quote(session_id, safe='')}")
    res.raise_for_status()
    return dict(res.json())


def build_router(store: Store, api: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/chats/{session_id}")
    async def chat(
        session_id: str, run: str | None = None, index: int | None = Query(None, ge=0)
    ) -> dict[str, Any]:
        """The chat's calls by message; ``run`` and ``index`` are a message's
        ``entry``: the call to show for it."""
        detail = await _chat(api, session_id)
        if not detail["exists"]:  # lovia answers for any id
            raise HTTPException(404, "no such chat")
        entry = (run, index) if run is not None and index is not None else None

        def read() -> dict[str, Any]:
            store.flush()  # a run that just ended is read as ended
            with store.read() as db:
                return report.listing(db, session_id, detail, entry)

        return await asyncio.to_thread(read)

    @router.get("/chats/{session_id}/mark")
    def mark(session_id: str) -> dict[str, str]:
        """The listing's ``mark`` as it is now, for a page that follows a run.
        Asked every other second, so it reads what is written and does not
        make the writer commit."""
        with store.read() as db:
            return {"mark": report.mark(db, session_id)}

    @router.get("/calls/{call_id}")
    def call(call_id: int, expand: bool = False) -> dict[str, Any]:
        store.flush()
        with store.read() as db:
            found = report.call_detail(db, call_id, expand)
        if found is None:
            raise HTTPException(404, "no such call")
        return found

    @router.get("/blobs/{digest}")
    def blob(digest: str) -> dict[str, Any]:
        with store.read() as db:
            found = report.blob(db, digest)
        if found is None:
            raise HTTPException(404, "no longer kept")
        return found

    @router.get("/status", response_model=Status)
    def status() -> Status:
        with store.read() as db:
            return Status(paused=store.paused, bytes=store.used(db))

    @router.put("/status", response_model=Status)
    def set_status(body: Paused) -> Status:
        store.set_paused(body.paused)
        return status()

    @router.delete("/chats/{session_id}", status_code=204)
    def clear(session_id: str) -> Response:
        store.run(store.forget, [session_id])
        return Response(status_code=204)

    @router.delete("/all", status_code=204)
    def clear_all() -> Response:
        store.run(store.forget, None)
        return Response(status_code=204)

    return router


async def rewound(store: Store, api: Any, session_id: str) -> None:
    """The chat was rewound: each run's last entry still in it decides
    which calls stay."""
    heard = time.time()
    kept: dict[str, int] = {}
    for m in (await _chat(api, session_id)).get("entries") or []:
        if at := m.get("at"):
            kept[at["run"]] = max(kept.get(at["run"], -1), at["last"])
    store.put(store.rewound, session_id, kept, heard)


async def recheck(store: Store, api: Any) -> None:
    """The events replay nothing: forget the chats deleted while none were
    heard."""

    def recorded() -> list[str]:
        with store.read() as db:
            return [row[0] for row in db.execute("SELECT DISTINCT session_id FROM calls")]

    ids = await asyncio.to_thread(recorded)
    there: set[str] = set()
    for at in range(0, len(ids), IDS_MAX):
        res = await api.get("/api/sessions", params={"ids": ",".join(ids[at : at + IDS_MAX])})
        res.raise_for_status()
        there.update(row["id"] for row in res.json())
    if gone := [session_id for session_id in ids if session_id not in there]:
        store.put(store.forget, gone)


async def follow_events(store: Store, ctx: ExtensionContext) -> None:
    """Deleted and rewound chats, from ``ctx.events()``, for as long as the
    server runs."""
    async for event, data in ctx.events():
        try:
            if event == "open":  # (re)connected
                await recheck(store, ctx.api)
            elif event == "session_deleted":
                store.put(store.forget, None if data.get("all") else list(data["session_ids"]))
            elif event == "session_rewound":
                await rewound(store, ctx.api, data["session_id"])
        except Exception as exc:  # one event's trouble must not end the listening
            log.warning("%s: %s", event, exc)


def build(ctx: ExtensionContext) -> Extension:
    store = Store(ctx.data)
    recording = Recording(store)

    def customize(agent: Agent[Any]) -> Agent[Any]:
        return agent.clone(plugins=[*agent.plugins, recording])

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store.start()
        task = asyncio.create_task(follow_events(store, ctx))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await asyncio.to_thread(store.stop)

    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["view.js"],
        styles=["view.css"],
        router=build_router(store, ctx.api),
        lifespan=lifespan,
        customize=customize,
    )
