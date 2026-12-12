"""How the bridge writes in one Telegram chat: paced to Telegram's rate for
one chat, Markdown as HTML with plain text when Telegram refuses it, long
text in parts, and an edit whose message is gone sent again as a new one.

What to write, and in what order, is lovia's bridge's: it calls one method at
a time per chat.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from .botapi import CAPTION_LIMIT, PHOTO_LIMIT, BotAPI, BotAPIError
from .text import split, to_html

log = logging.getLogger("lovia_telegram")

#: Images Telegram shows as a photo; any other file goes as a document.
_PHOTOS = ("image/jpeg", "image/png", "image/webp")


@dataclass
class Stream:
    """The messages one answer is shown in: one, or several past the limit."""

    ids: list[int] = field(default_factory=list)
    shown: list[str] = field(default_factory=list)


class Outbox:
    #: Seconds between two calls in this chat: Telegram's pace for one chat.
    gap = 1.1

    def __init__(self, bot: Callable[[], BotAPI | None], chat_id: int) -> None:
        self._bot = bot
        self.chat_id = chat_id
        self._last = 0.0

    async def say(
        self,
        text: str,
        *,
        markdown: bool = False,
        html: bool = False,
        markup: dict[str, Any] | None = None,
    ) -> int | None:
        """Send a message; the id of its last part."""
        # Markup of our own is short; what came from elsewhere may not be.
        parts = [text] if html else split(text)
        sent: int | None = None
        for n, part in enumerate(parts, 1):
            await self._paced()
            sent = await self._put_text(
                part,
                markdown=markdown,
                html=html,
                markup=markup if n == len(parts) else None,
            )
        return sent

    async def edit(self, message_id: int, text: str, *, html: bool = False) -> None:
        """Replace a message's text; its buttons go."""
        await self._paced()
        await self._put_text(text, html=html, edit=message_id)

    async def show(self, stream: Stream, text: str, *, markdown: bool = True) -> None:
        """Bring the stream's messages up to ``text``: edit those that
        changed, send what is new, delete what was taken back."""
        parts = split(text)
        for i, part in enumerate(parts):
            if i < len(stream.ids):
                if stream.shown[i] != part:
                    await self._paced()
                    stream.ids[i] = await self._put_text(
                        part, markdown=markdown, edit=stream.ids[i]
                    )
                    stream.shown[i] = part
            else:
                await self._paced()
                stream.ids.append(await self._put_text(part, markdown=markdown))
                stream.shown.append(part)
        while len(stream.ids) > len(parts):
            await self._paced()
            await self._quietly_delete(stream.ids.pop())
            stream.shown.pop()

    async def upload(self, name: str, data: bytes, caption: str = "") -> None:
        """A file as a photo or a document; a caption too long for one goes
        as a message before it."""
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        kind = "photo" if mime in _PHOTOS and len(data) <= PHOTO_LIMIT else "document"
        caption = caption.strip()
        if len(caption) > CAPTION_LIMIT:
            await self.say(caption)
            caption = ""
        await self._paced()
        bot = self._connected()
        try:
            await bot.send_file(self.chat_id, kind, name, data, mime, caption)
        except BotAPIError as exc:
            if kind != "photo" or exc.code != 400:
                raise
            # A photo Telegram will not take (its size or shape) goes as a file.
            await bot.send_file(self.chat_id, "document", name, data, mime, caption)

    # ------------------------------------------------------------ internals -

    def _connected(self) -> BotAPI:
        bot = self._bot()
        if bot is None:
            raise BotAPIError("send", 0, "the bot is disconnected")
        return bot

    async def _paced(self) -> None:
        loop = asyncio.get_running_loop()
        wait = self._last + self.gap - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last = loop.time()

    async def _put_text(
        self,
        text: str,
        *,
        markdown: bool = False,
        html: bool = False,
        markup: dict[str, Any] | None = None,
        edit: int | None = None,
    ) -> int:
        """Send or edit one message; HTML that Telegram refuses goes again as
        plain text. The message's id: an edit whose message is gone sends
        a new one."""
        bot = self._connected()
        body = to_html(text) if markdown else text
        rich = markdown or html
        try:
            return await self._write(bot, body, rich, markup, edit)
        except BotAPIError as exc:
            if exc.not_modified and edit is not None:
                return edit
            if exc.gone and edit is not None:
                return await self._write(bot, body, rich, markup, None)
            if not (exc.parse_error and rich):
                raise
            log.info("Telegram refused the HTML; sending plain text")
        plain = text if markdown else _strip_tags(text)
        try:
            return await self._write(bot, plain, False, markup, edit)
        except BotAPIError as exc:
            if exc.not_modified and edit is not None:
                return edit
            raise

    async def _write(
        self,
        bot: BotAPI,
        text: str,
        html: bool,
        markup: dict[str, Any] | None,
        edit: int | None,
    ) -> int:
        if edit is None:
            return await bot.send_message(self.chat_id, text, html=html, markup=markup)
        await bot.edit_message_text(self.chat_id, edit, text, html=html, markup=markup)
        return edit

    async def _quietly_delete(self, message_id: int) -> None:
        try:
            await self._connected().delete_message(self.chat_id, message_id)
        except (BotAPIError, httpx.HTTPError) as exc:
            log_failure(exc)


def _strip_tags(html: str) -> str:
    text = re.sub(r"<[^>]+>", "", html)
    for entity, char in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&amp;", "&")):
        text = text.replace(entity, char)
    return text


def log_failure(exc: BaseException) -> None:
    # httpx's own messages may hold the URL, and the URL holds the token.
    if isinstance(exc, BotAPIError):
        log.warning("Telegram refused a message: %s", exc)
    else:
        log.warning("could not reach Telegram: %s", type(exc).__name__)
