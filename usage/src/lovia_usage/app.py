"""The extension: lovia's run records read through its HTTP API, filed by
chat and model, and the routes the page reads them and the prices through."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from lovia.web.extensions import Extension, ExtensionContext
from pydantic import BaseModel, Field

from .summary import PERIODS, TOKENS, summarize

PAGE = 500  # /api/runs/history's largest page
IDS = 100  # the most chats one /api/sessions?ids= reads


async def _get(api: Any, path: str, **params: Any) -> Any:
    res = await api.get(path, params=params)
    res.raise_for_status()
    return res.json()


async def _records(api: Any) -> list[dict[str, Any]]:
    """Every finished run that spent tokens. A run that starts while this
    pages moves the rest one down: drop the repeat."""
    seen: dict[str, dict[str, Any]] = {}
    offset = 0
    while True:
        page = await _get(api, "/api/runs/history", limit=PAGE, offset=offset)
        for r in page:
            if r.get("finished_at") and r.get("usage"):
                seen.setdefault(r["run_id"], r)
        offset += len(page)
        if len(page) < PAGE:
            return list(seen.values())


async def _chats(api: Any, ids: set[str]) -> dict[str, dict[str, Any]]:
    """The chats ``ids`` name and those above them, by id; a deleted one is
    left out."""
    found: dict[str, dict[str, Any]] = {}
    asked: set[str] = set()
    while wanted := sorted(ids - asked):
        asked |= ids
        for at in range(0, len(wanted), IDS):
            rows = await _get(api, "/api/sessions", ids=",".join(wanted[at : at + IDS]))
            found.update((row["id"], row) for row in rows)
        ids = {row["parent_id"] for row in found.values() if row.get("parent_id")}
    return found


def _top(chats: dict[str, dict[str, Any]], chat_id: str | None) -> str | None:
    """The chat at the top of ``chat_id``'s task tree; None: deleted."""
    if chat_id not in chats:
        return None
    seen = {chat_id}
    while (parent := chats[chat_id].get("parent_id")) in chats and parent not in seen:
        seen.add(parent)
        chat_id = parent
    return chat_id


async def _labels(api: Any) -> dict[str, str]:
    """Model name → the name Settings → Models gives it."""
    try:
        config = await _get(api, "/api/config")
    except Exception:  # no model settings on this server
        return {}
    # A run names its model without the vendor prefix a profile may carry.
    return {p["model"].split(":", 1)[-1]: p["display_name"] for p in config.get("models", [])}


async def read(api: Any) -> tuple[list[dict[str, Any]], dict[str, str | None], dict[str, str]]:
    """The runs as :func:`summarize` takes them, the chats' titles and the
    models' labels."""
    records = await _records(api)
    chats = await _chats(api, {r["session_id"] for r in records if r.get("session_id")})
    runs = []
    for r in records:
        chat = _top(chats, r.get("session_id"))
        usage = r["usage"]
        runs.append(
            {
                "at": r["finished_at"],
                "chat": chat,
                "task": chat is not None and chat != r["session_id"],
                "model": r.get("model"),
                **{n: int(usage.get(f"{n}_tokens") or 0) for n in TOKENS},
            }
        )
    titles = {chat_id: row.get("title") for chat_id, row in chats.items()}
    return runs, titles, await _labels(api)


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
    prices = Prices.model_validate_json(path.read_text("utf-8"))
    # 0.1.0 keyed a price by its profile's model, vendor prefix and all
    # ("anthropic:claude-…"); a run record names the model without it.
    for key in [k for k in prices.models if ":" in k]:
        prices.models.setdefault(key.split(":", 1)[1], prices.models[key])
    return prices


def _zone(name: str) -> Any:
    try:
        return ZoneInfo(name) if name else None
    except Exception:  # unknown here (Windows without tzdata): the server's own
        return None


def build_router(api: Any, prices_path: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/summary")
    async def summary(
        period: str = Query("7d", pattern="^(" + "|".join(PERIODS) + ")$"),
        tz: str = Query("", max_length=64),
    ) -> dict[str, Any]:
        runs, titles, labels = await read(api)
        prices = load_prices(prices_path).model_dump(exclude_none=True)
        return summarize(runs, titles, labels, prices, period, _zone(tz), time.time())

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


def build(ctx: ExtensionContext) -> Extension:
    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["view.js"],
        styles=["view.css"],
        router=build_router(ctx.api, ctx.data / "prices.json"),
    )
