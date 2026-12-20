"""The extension as lovia sees it: the settings page's routes, and the
lifespan that watches lovia's events and sends the notices."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI, HTTPException
from lovia import client_options
from lovia.web.extensions import Extension, ExtensionContext
from pydantic import BaseModel

from .channels import Notice, Outcome, deliver, send
from .store import Channel, Settings, Store, problem
from .watch import Watcher, link, words


class TestIn(BaseModel):
    channel: Channel
    #: The form as it stands, saved or not; a secret left out is the saved one.
    settings: Settings


def new_http_client() -> httpx.AsyncClient:
    """The client for the push services, through lovia's own proxy and TLS
    settings."""
    return httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=10.0), **client_options())


def build(ctx: ExtensionContext) -> Extension:
    store = Store(ctx.data)
    #: How the last notice to each channel went, since the start or the
    #: last save (a test's outcome is the page's to show, not kept).
    last: dict[Channel, Outcome] = {}
    http: dict[str, httpx.AsyncClient] = {}

    async def notify(notice: Notice) -> None:
        last.update(await deliver(http["client"], store.settings, notice))

    watcher = Watcher(ctx, store, notify)

    def shown() -> dict[str, Any]:
        return {
            "settings": store.settings.masked(),
            "last": {name: asdict(outcome) for name, outcome in last.items()},
            "watching": watcher.watching,
        }

    def checked(settings: Settings, only: Channel | None = None) -> Settings:
        if code := problem(settings, only):
            raise HTTPException(400, detail={"problem": code})
        return settings

    router = APIRouter()

    @router.get("/settings")
    async def get_settings() -> dict[str, Any]:
        return shown()

    @router.put("/settings")
    async def put_settings(body: Settings) -> dict[str, Any]:
        store.save(checked(body.merged(store.settings)))
        last.clear()
        return shown()

    @router.post("/test")
    async def test(body: TestIn) -> dict[str, Any]:
        draft = checked(body.settings.merged(store.settings), body.channel)
        notice = Notice("test", "lovia", words(draft)["test"], url=link(draft, None))
        return asdict(await send(http["client"], draft, body.channel, notice))

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with new_http_client() as client:
            http["client"] = client
            task = asyncio.get_running_loop().create_task(watcher.run())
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
        router=router,
        lifespan=lifespan,
        # No channel on: there is nowhere to send a notice.
        needs_setup=lambda: not store.settings.active(),
    )
