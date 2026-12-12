"""The extension: a copy of lovia's run records kept current through its
HTTP API, the routes the page reads it and the prices through, and a
listener that copies each run as it ends."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, FastAPI, Query
from lovia.web.extensions import Extension, ExtensionContext
from pydantic import BaseModel, Field

from .ledger import PERIODS, TOKENS, Ledger, summarize

log = logging.getLogger("lovia_usage")

#: Records re-read on each copy: one that finished while the last copy ran
#: is not missed.
OVERLAP = 60.0
PAGE = 500  # /api/runs/history's largest page
CHAT_PAGE = 1000  # /api/sessions'


async def _get(api: Any, path: str, **params: Any) -> Any:
    res = await api.get(path, params=params)
    res.raise_for_status()
    return res.json()


async def _pages(api: Any, path: str, size: int, **params: Any) -> list[Any]:
    out: list[Any] = []
    while True:
        page = await _get(api, path, limit=size, offset=len(out), **params)
        out += page
        if len(page) < size:
            return out


class Copier:
    """Copies lovia's run records into the ledger, one copy at a time."""

    def __init__(self, ledger: Ledger, api: Any) -> None:
        self.ledger = ledger
        self.api = api
        self._lock = asyncio.Lock()

    async def sync(self, refresh: bool = False) -> None:
        """Copy the records finished since the last copy; ``refresh`` also
        rereads the chats' titles when none did."""
        async with self._lock:
            ledger = self.ledger
            since = {} if ledger.cursor is None else {"since": ledger.cursor - OVERLAP}
            rows = [
                r
                for r in await _pages(self.api, "/api/runs/history", PAGE, **since)
                if r.get("finished_at") and r.get("usage") and r.get("session_id")
            ]
            if not rows and not refresh:
                return
            await self._learn_chats()
            await self._learn_tasks({r["session_id"] for r in rows})
            profiles, default = await self._models()
            for r in rows:
                chat, model_id = ledger.top(r["session_id"])
                profile = profiles.get(model_id or "") or profiles.get(default or "")
                key = profile["model"] if profile else model_id or "default"
                if profile:
                    ledger.labels[key] = profile["display_name"]
                usage = r["usage"]
                ledger.runs[r["run_id"]] = {
                    "at": r["finished_at"],
                    "chat": chat,
                    "task": chat != r["session_id"],
                    "model": key,
                    **{n: int(usage.get(f"{n}_tokens") or 0) for n in TOKENS},
                }
                ledger.cursor = max(ledger.cursor or 0.0, r["finished_at"])
            ledger.save()

    async def _learn_chats(self) -> None:
        """Every chat's title and model; a known chat no longer listed is gone."""
        listed: dict[str, dict[str, Any]] = {}
        for archived in ("false", "true"):
            for row in await _pages(self.api, "/api/sessions", CHAT_PAGE, archived=archived):
                listed[row["id"]] = row
        for chat_id, chat in self.ledger.chats.items():
            if not chat.get("parent") and chat_id not in listed:
                chat["gone"] = True
        for chat_id, row in listed.items():
            self.ledger.chats[chat_id] = {
                "title": row.get("title"),
                "parent": None,
                "model": row.get("model"),
                "gone": False,
            }

    async def _learn_tasks(self, chat_ids: set[str]) -> None:
        """The chats a run names that the list leaves out: background tasks
        (the list holds top-level chats only), and the chats above them."""
        while unknown := sorted(c for c in chat_ids if c not in self.ledger.chats):
            found = await asyncio.gather(*map(self._chat, unknown))
            self.ledger.chats.update(zip(unknown, found, strict=True))
            chat_ids = {c["parent"] for c in self.ledger.chats.values() if c.get("parent")}

    async def _chat(self, chat_id: str) -> dict[str, Any]:
        # The detail is the only lookup by id, and it carries the transcript.
        try:
            body = await _get(self.api, f"/api/sessions/{chat_id}")
        except Exception as exc:  # a task's place is a nicety: file it alone
            log.warning("chat %s: %s", chat_id, exc)
            return {"title": None, "parent": None, "model": None, "gone": False}
        return {
            "title": body.get("title"),
            "parent": body.get("parent_id"),
            "model": body.get("model"),
            "gone": body.get("exists") is False,
        }

    async def _models(self) -> tuple[dict[str, dict[str, Any]], str | None]:
        """The configured models by id, and the default's id."""
        try:
            config = await _get(self.api, "/api/config")
        except Exception as exc:  # no model settings on this server
            log.debug("models: %s", exc)
            return {}, None
        profiles = {p["id"]: p for p in config.get("models", [])}
        return profiles, (config.get("roles") or {}).get("chat")


# ---------------------------------------------------------------- prices -


class Price(BaseModel):
    """Per million tokens; blank cache prices are the input price."""

    input: float | None = Field(default=None, ge=0)
    output: float | None = Field(default=None, ge=0)
    cache_read: float | None = Field(default=None, ge=0)
    cache_write: float | None = Field(default=None, ge=0)


class Prices(BaseModel):
    currency: str = Field(default="$", max_length=4)
    models: dict[str, Price] = Field(default_factory=dict)


def load_prices(path: Path) -> Prices:
    if not path.exists():
        return Prices()
    return Prices.model_validate_json(path.read_text("utf-8"))


def _zone(name: str) -> Any:
    try:
        return ZoneInfo(name) if name else None
    except Exception:  # unknown here (Windows without tzdata): the server's own
        return None


def build_router(copier: Copier, prices_path: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/summary")
    async def summary(
        period: str = Query("7d", pattern="^(" + "|".join(PERIODS) + ")$"),
        tz: str = Query("", max_length=64),
    ) -> dict[str, Any]:
        try:
            await copier.sync()
        except Exception as exc:  # show what was copied before
            log.warning("copying run records: %s", exc)
        prices = load_prices(prices_path).model_dump(exclude_none=True)
        return summarize(copier.ledger, prices, period, _zone(tz), time.time())

    @router.get("/prices", response_model=Prices)
    def get_prices() -> Prices:
        return load_prices(prices_path)

    @router.put("/prices", response_model=Prices)
    def put_prices(body: Prices) -> Prices:
        kept = {k: p for k, p in body.models.items() if p.model_dump(exclude_none=True)}
        body = Prices(currency=body.currency.strip() or "$", models=kept)
        prices_path.write_text(body.model_dump_json(exclude_none=True), "utf-8")
        return body

    return router


# ------------------------------------------------------------ the listener -


def on_event(copier: Copier, event: str, data: dict[str, Any]) -> bool:
    """Keep the chats' names current; True when a run ended."""
    chats = copier.ledger.chats
    if event == "run_finished":
        return True
    if event == "session_retitled" and data.get("session_id") in chats:
        chats[data["session_id"]]["title"] = data.get("title")
        copier.ledger.save()
    elif event == "session_deleted":
        ids = [c for c, v in chats.items() if not v.get("parent")] if data.get("all") else []
        for chat_id in ids or data.get("session_ids") or []:
            if chat_id in chats:
                chats[chat_id]["gone"] = True
        copier.ledger.save()
    return False


async def follow_events(copier: Copier, retry: float = 2.0) -> None:
    """Read ``/api/events`` for as long as the server runs, reconnecting:
    each run is copied as it ends, while its chat still exists."""
    while True:
        try:
            async with copier.api.stream("GET", "/api/events") as res:
                res.raise_for_status()
                # The stream replays nothing: catch up on what it missed.
                await copier.sync(refresh=True)
                event = ""
                async for line in res.aiter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:") and event:
                        with contextlib.suppress(ValueError):
                            data = json.loads(line[5:])
                            if isinstance(data, dict) and on_event(copier, event, data):
                                await copier.sync()
                    elif not line:
                        event = ""
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the stream dropped: come back to it
            log.debug("event stream: %s", exc)
        await asyncio.sleep(retry)


# ---------------------------------------------------------------- assembly -


def build(ctx: ExtensionContext) -> Extension:
    copier = Copier(Ledger.load(ctx.data / "ledger.json"), ctx.api)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(follow_events(copier))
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
        router=build_router(copier, ctx.data / "prices.json"),
        lifespan=lifespan,
    )
