"""The settings: which events notify, where they go, and the secrets that
get them there — one JSON file, readable by its owner only."""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

log = logging.getLogger("lovia_notify")

Channel = Literal["ntfy", "bark", "webhook"]
CHANNELS: tuple[Channel, ...] = ("ntfy", "bark", "webhook")
#: The fields that are secrets: never sent back to the page, only masked.
SECRETS: dict[Channel, str] = {"ntfy": "token", "bark": "key", "webhook": "url"}

_TOPIC = re.compile(r"[A-Za-z0-9_-]{1,64}")


class Events(BaseModel):
    finished: bool = True
    failed: bool = True
    waiting: bool = True


class Ntfy(BaseModel):
    on: bool = False
    server: str = Field(default="https://ntfy.sh", max_length=500)
    topic: str = Field(default="", max_length=64)
    #: A secret, as the other two in ``SECRETS``: ``None`` (unset, or left
    #: out of a change from the page) keeps the saved one.
    token: str | None = Field(default=None, max_length=500)


class Bark(BaseModel):
    on: bool = False
    server: str = Field(default="https://api.day.app", max_length=500)
    key: str | None = Field(default=None, max_length=200)


class Webhook(BaseModel):
    on: bool = False
    url: str | None = Field(default=None, max_length=2000)


class Settings(BaseModel):
    events: Events = Field(default_factory=Events)
    #: Runs shorter than this send nothing; an approval waits this long.
    min_seconds: int = Field(default=30, ge=0, le=86_400)
    #: Where the phone opens lovia, for the link back; empty sends none.
    address: str = Field(default="", max_length=500)
    #: The page's language when last saved: the words lovia adds go in it.
    lang: str = Field(default="en", max_length=16)
    ntfy: Ntfy = Field(default_factory=Ntfy)
    bark: Bark = Field(default_factory=Bark)
    webhook: Webhook = Field(default_factory=Webhook)

    def channel(self, name: Channel) -> Ntfy | Bark | Webhook:
        return getattr(self, name)  # type: ignore[no-any-return]

    def active(self) -> list[Channel]:
        return [name for name in CHANNELS if self.channel(name).on]

    def merged(self, saved: Settings) -> Settings:
        """These settings, with each secret left out (``None``) taken from
        ``saved``."""
        out = self.model_copy(deep=True)
        for name, field in SECRETS.items():
            if getattr(out.channel(name), field) is None:
                setattr(out.channel(name), field, getattr(saved.channel(name), field))
        return out

    def masked(self) -> dict[str, object]:
        """What the page is sent: each secret only as a hint that it is set."""
        out = self.model_dump()
        for name, field in SECRETS.items():
            out[name][field] = mask(getattr(self.channel(name), field) or "")
        return out


def mask(secret: str) -> str:
    """A saved secret as the page shows it: a URL by its host, a key by its
    last four characters."""
    if not secret:
        return ""
    if "://" in secret:
        parts = urlsplit(secret)
        return f"{parts.scheme}://{parts.netloc}/…"
    return "••••" + secret[-4:] if len(secret) > 8 else "••••"


def _is_url(value: str) -> bool:
    parts = urlsplit(value)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def problem(settings: Settings, only: Channel | None = None) -> str | None:
    """What stops ``settings`` from working, as a code the page words;
    ``None`` if nothing. ``only`` checks that one channel, on or off."""
    if only is None and settings.address and not _is_url(settings.address):
        return "address"
    for name in [only] if only else settings.active():
        if name == "ntfy":
            if not _is_url(settings.ntfy.server):
                return "ntfy_server"
            if not _TOPIC.fullmatch(settings.ntfy.topic):
                return "ntfy_topic"
        elif name == "bark":
            if not _is_url(settings.bark.server):
                return "bark_server"
            if not settings.bark.key:
                return "bark_key"
        elif not settings.webhook.url or not _is_url(settings.webhook.url):
            return "webhook_url"
    return None


class Store:
    def __init__(self, data: Path) -> None:
        self.path = data / "settings.json"
        self.settings = self._load()

    def _load(self) -> Settings:
        try:
            return Settings.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return Settings()
        except (OSError, ValidationError) as exc:
            log.warning("notify: settings unreadable, using defaults: %s", type(exc).__name__)
            return Settings()

    def save(self, settings: Settings) -> None:
        # Created 0600, so no other user of the machine ever reads the secrets.
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(settings.model_dump(), out, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)  # a leftover .tmp keeps the mode it was made with
        os.replace(tmp, self.path)
        self.settings = settings
