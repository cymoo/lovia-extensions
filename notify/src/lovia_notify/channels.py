"""The three ways a notification reaches a phone: ntfy, Bark and a webhook.

Each sender raises :class:`SendError` with a message that names no secret;
:func:`deliver` sends to every channel that is on at once, so one that fails
or hangs keeps nothing from the others."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from .store import Channel, Settings

log = logging.getLogger("lovia_notify")

Event = Literal["finished", "failed", "waiting", "test"]


@dataclass(frozen=True)
class Notice:
    event: Event
    title: str
    body: str
    chat_id: str | None = None
    #: The chat on the user's lovia address; ``None`` when no address is set.
    url: str | None = None


class SendError(Exception):
    pass


def _host(url: str) -> str:
    return urlsplit(url).netloc or "the server"


def _said(res: httpx.Response) -> str:
    """What a refusal says: ntfy's ``error``, Bark's ``message``, else its text."""
    try:
        data = res.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        found = data.get("error") or data.get("message")
        if isinstance(found, str):
            return found[:160]
    return " ".join(res.text.split())[:160]


async def _post(http: httpx.AsyncClient, url: str, *, quote: bool = True, **request: Any) -> None:
    try:
        res = await http.post(url, **request)
    except httpx.TimeoutException:
        raise SendError(f"{_host(url)} did not answer in time") from None
    except httpx.HTTPError as exc:
        raise SendError(f"could not reach {_host(url)}: {type(exc).__name__}") from None
    if res.status_code >= 400:
        # ntfy's and Bark's replies say what was wrong; a webhook's could
        # echo anything, so ``quote=False`` gives only the status.
        said = _said(res) if quote else ""
        raise SendError(f"{_host(url)} answered {res.status_code}" + (f": {said}" if said else ""))


async def _ntfy(http: httpx.AsyncClient, settings: Settings, notice: Notice) -> None:
    ntfy = settings.ntfy
    # JSON publishing: the title travels as UTF-8, which a header cannot.
    body: dict[str, Any] = {"topic": ntfy.topic, "title": notice.title, "message": notice.body}
    if notice.url:
        body["click"] = notice.url
    if notice.event == "waiting":
        body["priority"] = 4
    headers = {"Authorization": f"Bearer {ntfy.token}"} if ntfy.token else None
    await _post(http, ntfy.server.rstrip("/"), json=body, headers=headers)


async def _bark(http: httpx.AsyncClient, settings: Settings, notice: Notice) -> None:
    bark = settings.bark
    # POST /push: the device key goes in the body, never in a URL a log keeps.
    body: dict[str, Any] = {
        "device_key": bark.key,
        "title": notice.title,
        "body": notice.body,
        "group": "lovia",
    }
    if notice.url:
        body["url"] = notice.url
    if notice.event == "waiting":
        body["level"] = "timeSensitive"
    await _post(http, f"{bark.server.rstrip('/')}/push", json=body)


async def _webhook(http: httpx.AsyncClient, settings: Settings, notice: Notice) -> None:
    await _post(http, settings.webhook.url or "", quote=False, json=asdict(notice))


SENDERS = {"ntfy": _ntfy, "bark": _bark, "webhook": _webhook}


@dataclass
class Outcome:
    at: float
    error: str | None = None


async def send(
    http: httpx.AsyncClient, settings: Settings, name: Channel, notice: Notice
) -> Outcome:
    try:
        await SENDERS[name](http, settings, notice)
    except SendError as exc:
        log.warning("notify: %s: %s", name, exc)
        return Outcome(time.time(), str(exc))
    return Outcome(time.time())


async def deliver(
    http: httpx.AsyncClient, settings: Settings, notice: Notice
) -> dict[Channel, Outcome]:
    """``notice`` to every channel that is on; how each went."""
    names = settings.active()
    outcomes = await asyncio.gather(*(send(http, settings, n, notice) for n in names))
    return dict(zip(names, outcomes, strict=True))
