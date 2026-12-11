"""Everything the bridge says in one Telegram chat, in order and paced.

A streamed answer is one :class:`Stream`: the run's reader appends to it and
moves on, never waiting on Telegram; the outbox's own task edits the message
at most once per :attr:`Outbox.gap`, so a fast answer costs a handful of
edits, not one per token. A card or a notice queued after a stream is sent
after the stream's last edit.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from .botapi import BotAPI, BotAPIError
from .text import split, to_html

log = logging.getLogger("lovia_telegram")


@dataclass
class Stream:
    """One answer as it grows; shown in one message, or several past the limit."""

    text: str = ""
    sealed: bool = False
    born: float = 0.0
    ids: list[int] = field(default_factory=list)
    shown: list[str] = field(default_factory=list)
    failures: int = 0


@dataclass
class _Send:
    text: str
    markdown: bool = False
    html: bool = False
    markup: dict[str, Any] | None = None
    done: asyncio.Future[int | None] | None = None


@dataclass
class _Edit:
    message_id: Callable[[], int | None]
    text: str
    html: bool = False
    markup: dict[str, Any] | None = None


@dataclass
class _Call:
    fn: Callable[[BotAPI], Awaitable[Any]]
    done: asyncio.Future[Any]


_Item = Stream | _Send | _Edit | _Call


class Outbox:
    #: Seconds between two calls in this chat: Telegram's pace for one chat.
    gap = 1.1

    def __init__(self, bot: Callable[[], BotAPI | None], chat_id: int) -> None:
        self._bot = bot
        self.chat_id = chat_id
        self._items: deque[_Item] = deque()
        self._wake = asyncio.Event()
        self._last = 0.0
        self._task: asyncio.Task[None] | None = None

    def _put(self, item: _Item) -> None:
        self._items.append(item)
        self._wake.set()
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        for item in self._items:
            if isinstance(item, (_Send, _Call)) and item.done and not item.done.done():
                item.done.cancel()
        self._items.clear()

    # -------------------------------------------------------------- queue -

    def stream(self) -> Stream:
        found = Stream(born=asyncio.get_running_loop().time())
        self._put(found)
        return found

    def touch(self) -> None:
        """A stream changed: let the next pass see it."""
        self._wake.set()

    def say(
        self,
        text: str,
        *,
        markdown: bool = False,
        html: bool = False,
        markup: dict[str, Any] | None = None,
    ) -> asyncio.Future[int | None]:
        """Queue a message; the future is its id (``None`` when it failed)."""
        done: asyncio.Future[int | None] = asyncio.get_running_loop().create_future()
        self._put(_Send(text, markdown=markdown, html=html, markup=markup, done=done))
        return done

    def edit(
        self,
        message_id: Callable[[], int | None],
        text: str,
        *,
        html: bool = False,
        markup: dict[str, Any] | None = None,
    ) -> None:
        """Queue an edit of a message this outbox sent, maybe not yet."""
        self._put(_Edit(message_id, text, html=html, markup=markup))

    def call(self, fn: Callable[[BotAPI], Awaitable[Any]]) -> asyncio.Future[Any]:
        """Queue any call, in turn; the future is its result or its error."""
        done: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._put(_Call(fn, done))
        return done

    # ------------------------------------------------------------- the task -

    async def _run(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._items:
                item = self._items[0]
                try:
                    if isinstance(item, Stream) and not await self._sync(item):
                        break  # still growing: wait for more
                    if isinstance(item, _Send):
                        sent = await self._send(item)
                        if item.done and not item.done.done():
                            item.done.set_result(sent)
                            await asyncio.sleep(0)  # its callbacks see the id first
                    elif isinstance(item, _Edit):
                        await self._edit(item)
                    elif isinstance(item, _Call):
                        await self._paced()
                        bot = self._bot()
                        if bot is None:
                            raise BotAPIError("call", 0, "the bot is disconnected")
                        result = await item.fn(bot)
                        if not item.done.done():
                            item.done.set_result(result)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # one message never stops the chat
                    _log_failure(exc)
                    if isinstance(item, Stream):
                        item.failures += 1
                        if item.failures < 3:
                            # Telegram away for a moment: the answer goes on.
                            await asyncio.sleep(self.gap)
                            continue
                    elif isinstance(item, _Call) and not item.done.done():
                        item.done.set_exception(exc)
                    elif isinstance(item, _Send) and item.done and not item.done.done():
                        item.done.set_result(None)
                self._items.popleft()

    async def _paced(self) -> None:
        loop = asyncio.get_running_loop()
        wait = self._last + self.gap - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last = loop.time()

    async def _sync(self, stream: Stream) -> bool:
        """Bring the stream's messages up to its text; true once it is
        sealed and all of it is shown."""
        loop = asyncio.get_running_loop()
        if not stream.sealed:
            # A first message of one word, edited a moment later, flickers.
            wait = stream.born + self.gap - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
        while True:
            text = stream.text
            parts = split(text)
            for i, part in enumerate(parts):
                if i < len(stream.ids):
                    if stream.shown[i] != part:
                        await self._paced()
                        stream.ids[i] = await self._put_text(
                            part, markdown=True, edit=stream.ids[i]
                        )
                        stream.shown[i] = part
                else:
                    await self._paced()
                    stream.ids.append(await self._put_text(part, markdown=True))
                    stream.shown.append(part)
            for message_id in stream.ids[len(parts) :]:
                # The run took back what it had said (output_discarded).
                await self._paced()
                await self._quietly_delete(message_id)
            del stream.ids[len(parts) :], stream.shown[len(parts) :]
            if stream.text == text:
                return stream.sealed
            if not stream.sealed:
                return False

    async def _send(self, item: _Send) -> int | None:
        # Markup of our own is short; what came from elsewhere may not be.
        parts = [item.text] if item.html else split(item.text)
        sent: int | None = None
        for n, part in enumerate(parts, 1):
            await self._paced()
            sent = await self._put_text(
                part,
                markdown=item.markdown,
                html=item.html,
                markup=item.markup if n == len(parts) else None,
            )
        return sent

    async def _edit(self, item: _Edit) -> None:
        message_id = item.message_id()
        if message_id is None:
            return
        await self._paced()
        await self._put_text(item.text, html=item.html, markup=item.markup, edit=message_id)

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
        bot = self._bot()
        if bot is None:
            raise BotAPIError("send", 0, "the bot is disconnected")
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
        bot = self._bot()
        if bot is not None:
            try:
                await bot.delete_message(self.chat_id, message_id)
            except (BotAPIError, httpx.HTTPError) as exc:
                _log_failure(exc)


def _strip_tags(html: str) -> str:
    text = re.sub(r"<[^>]+>", "", html)
    for entity, char in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&amp;", "&")):
        text = text.replace(entity, char)
    return text


def _log_failure(exc: BaseException) -> None:
    # httpx's own messages may hold the URL, and the URL holds the token.
    if isinstance(exc, BotAPIError):
        log.warning("Telegram refused a message: %s", exc)
    else:
        log.warning("could not reach Telegram: %s", type(exc).__name__)
