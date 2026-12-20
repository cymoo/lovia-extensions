"""The bridge: one Telegram bot on one side, lovia's own bridge on the other.

The page hands it a bot token; the first Telegram user who sends the bot the
pairing code becomes its owner, and only the owner is served. The bridge
long-polls the bot's updates and hands each message to
:class:`lovia.web.bridge.Bridge`, which talks to the owner's lovia chat. What
comes back is drawn here: an answer streams by editing one Telegram message;
approvals and questions come as cards with buttons.

All state lives on one :class:`Bridge`, which the extension's routes,
lifespan and tool share.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from lovia.web import bridge as core

from .botapi import DOWNLOAD_LIMIT, TOKEN, BotAPI, BotAPIError
from .outbox import Outbox, Stream, log_failure
from .store import Account, Store
from .text import escape

log = logging.getLogger("lovia_telegram")

HELP = (
    "可以发的指令：\n/new 开新对话\n/stop 停止回答\n/help 看这份说明\n\n"
    "发图片、文件、语音，助手都收得到。"
)
WELCOME = "已连接。直接发消息就能和助手聊天。"
COMMANDS = [("new", "开新对话"), ("stop", "停止回答"), ("help", "看看能发什么")]
OVER = "这个请求已经结束了。"
_PAIR = re.compile(r"/pair(?:@\w+)?\s+(\d{6})")
_COMMAND = re.compile(r"/([A-Za-z_]+)(?:@\w+)?(?:\s.*)?", re.S)

#: lovia's notices in the extension's words; one with a ``detail`` says it
#: after a colon.
_NOTICES = {
    "new_chat": "已开新对话。",
    "stopped": "已停止。",
    "idle": "现在没有在进行的回答。",
    "empty": "这种消息还收不了，请发文字、图片、文件或语音。",
    "error": "出错了",
    "file_unread": "没能从 Telegram 取到这个文件",
    "file_too_large": "文件太大",
    "file_unsupported": "这种文件收不了",
    "file_failed": "文件没存下来",
}
#: How a card's first line reads once it is over.
_CLOSED = {
    "approved": "已同意：",
    "denied": "已拒绝：",
    "answered": "已回答：",
    "stopped": "已停止：",
}


def new_http_client() -> httpx.AsyncClient:
    """The client for Telegram's servers, through lovia's own proxy and TLS
    settings; tests put a fake behind it."""
    from lovia import client_options

    return httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0), **client_options())


def _new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


@dataclass(frozen=True)
class _Say:
    """Words of the extension's own, in order with the rest."""

    text: str


@dataclass(frozen=True)
class _Upload:
    name: str
    data: bytes
    caption: str


def _keyboard(*rows: list[tuple[str, str]]) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": data} for label, data in row] for row in rows
        ]
    }


def _head(ask: core.Ask) -> str:
    if ask.kind != "approval":
        return escape(ask.title or "助手有个问题要问你。")
    head = f"<b>{escape(ask.title)}</b>"
    if ask.detail:
        head += f"\n<pre>{escape(ask.detail)}</pre>"
    if ask.reason:
        head += f"\n<i>{escape(ask.reason)}</i>"
    return head


def _card(ask: core.Ask) -> tuple[str, dict[str, Any]]:
    """An open ask's card: its text, and its buttons."""
    if ask.kind == "approval":
        buttons = _keyboard([("同意", f"ap:{ask.id}:y"), ("拒绝", f"ap:{ask.id}:n")])
        return f"需要你同意：{_head(ask)}", buttons
    hint = "点一个选项，或直接回复。" if ask.options else "直接回复即可。"
    buttons = _keyboard(*([(label[:60], f"q:{ask.id}:{n}")] for n, label in enumerate(ask.options)))
    return f"{_head(ask)}\n\n<i>{hint}</i>", buttons


def _closed(ask: core.Ask) -> str:
    text = _CLOSED.get(ask.outcome or "", "已结束：") + _head(ask)
    if ask.answer is not None:
        text += f"\n\n你的回答：{escape(ask.answer)}"
    return text


def _notice(notice: core.Notice) -> str:
    words = _NOTICES.get(notice.code)
    if words is None:  # a notice newer than this extension
        return notice.text
    if notice.detail:
        return f"{words}：{notice.detail}"
    return words if words.endswith("。") else f"{words}。"


def _media(message: dict[str, Any]) -> list[dict[str, Any]]:
    """The files a message carries: ``{file_id, size, name, mime}``, and a
    voice's ``duration``."""
    found: list[dict[str, Any]] = []
    photos = [p for p in message.get("photo") or [] if isinstance(p, dict)]
    if photos:
        # Telegram sends each photo in several sizes: the largest is the original's.
        best = max(
            photos, key=lambda p: (p.get("width", 0) * p.get("height", 0), p.get("file_size", 0))
        )
        found.append(_file(best, "photo.jpg", "image/jpeg"))
    if isinstance(voice := message.get("voice"), dict):
        found.append(
            {
                "duration": float(voice.get("duration") or 0),
                **_file(voice, "voice.ogg", "audio/ogg"),
            }
        )
    for key, name, mime in (
        ("document", "file", "application/octet-stream"),
        ("audio", "audio.mp3", "audio/mpeg"),
        ("video", "video.mp4", "video/mp4"),
        ("video_note", "video.mp4", "video/mp4"),
    ):
        if isinstance(item := message.get(key), dict):
            found.append(_file(item, name, mime))
    return found


def _file(item: dict[str, Any], name: str, mime: str) -> dict[str, Any]:
    return {
        "file_id": str(item.get("file_id") or ""),
        "size": int(item.get("file_size") or 0),
        "name": str(item.get("file_name") or name),
        "mime": str(item.get("mime_type") or mime),
    }


def _quoted(message: dict[str, Any]) -> str:
    """The message a reply answers, as a line above it."""
    ref = message.get("reply_to_message") or {}
    quoted = str(ref.get("text") or ref.get("caption") or "").strip()
    if len(quoted) > 200:
        quoted = quoted[:199] + "…"
    return f"「引用：{quoted}」\n" if quoted else ""


class Bridge:
    # Timings, in seconds; tests shorten them.
    album_window = 1.0
    retry_delay = 2.0
    backoff_delay = 30.0
    #: Wrong pairing codes before the code is replaced.
    pairing_tries = 5

    def __init__(self, data: Path, api: httpx.AsyncClient) -> None:
        self.store = Store(data)
        self.account: Account | None = self.store.account()
        #: Peers are Telegram chat ids, as text.
        self.core = core.Bridge(api, data, self._send, partials=True, interim=True)
        self.http: httpx.AsyncClient | None = None
        self.bot: BotAPI | None = None
        self._poller: asyncio.Task[None] | None = None
        self._outboxes: dict[int, Outbox] = {}
        #: An album's messages, by ``media_group_id``, until it is complete.
        self._albums: dict[str, tuple[str, list[dict[str, Any]]]] = {}
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._error: str | None = None
        #: Telegram no longer takes the token: polling has stopped for good.
        self._refused = False
        self._misses = 0

    # ------------------------------------------------------------ lifecycle -

    @asynccontextmanager
    async def lifespan(self, app: Any) -> AsyncIterator[None]:
        self.http = new_http_client()
        try:
            async with self.core:
                if self.account is not None:
                    self.bot = BotAPI(self.http, self.account.token)
                    self._start_poller()
                try:
                    yield
                finally:
                    await self._stop_poller()
                    for timer in self._timers.values():
                        timer.cancel()
                    tasks = list(self._tasks)
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            self.bot = None
            await self.http.aclose()
            self.http = None

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # --------------------------------------------------------------- status -

    def status(self) -> dict[str, Any]:
        account = self.account
        if account is None:
            return {"state": "setup"}
        out: dict[str, Any] = {"bot": account.username}
        if account.owner is None:
            out.update(state="pairing", code=f"/pair {account.code}")
        else:
            out["state"] = "connected"
            if (at := self.store.state.last_message_at) is not None:
                out["last_message_at"] = at
            if session_id := self.core.chat_of(str(account.owner)):
                out["session_id"] = session_id
        if self._error:
            out["error"] = self._error
        return out

    def needs_setup(self) -> bool:
        """No token, nobody paired, or a token only a new one can replace.
        An outage is not among them: it ends by itself."""
        return self.account is None or self.account.owner is None or self._refused

    # ---------------------------------------------------------------- setup -

    async def connect(self, token: str) -> str | None:
        """Take a bot token: checked with getMe, then polled. What went
        wrong, or ``None``. Another bot's chats and owner are forgotten; the
        same bot's new token keeps them."""
        token = token.strip()
        if not TOKEN.fullmatch(token):
            return "这不像 BotFather 给的 token，请检查后重新粘贴。"
        assert self.http is not None
        try:
            me = await BotAPI(self.http, token).get_me()
        except BotAPIError as exc:
            if exc.code in (401, 404):
                return "Telegram 不认这个 token，请检查后重新粘贴。"
            return f"Telegram 拒绝了：{exc.description}"
        except httpx.HTTPError as exc:
            log.warning("could not reach Telegram: %s", type(exc).__name__)
            return "连不上 Telegram，请检查网络或代理后重试。"
        bot_id, username = int(me.get("id") or 0), str(me.get("username") or "")
        await self._stop_poller()
        previous = self.account
        if previous is not None and previous.bot_id == bot_id:
            account = Account(token, bot_id, username, previous.owner, previous.code)
        else:
            await self._forget_chats()
            self.store.forget()
            account = Account(token, bot_id, username, code=_new_code())
        self.store.save_account(account)
        self.store.save()
        self.account, self.bot = account, BotAPI(self.http, token)
        self._error, self._refused, self._misses = None, False, 0
        try:
            await self.bot.set_my_commands(COMMANDS)
        except (BotAPIError, httpx.HTTPError) as exc:
            log.warning("could not set the bot's commands: %s", type(exc).__name__)
        log.info("connected to Telegram as @%s", username)
        self._start_poller()
        return None

    async def disconnect(self) -> None:
        """Forget the token, the owner and the chats, and stop."""
        await self._stop_poller()
        await self._forget_chats()
        self.account, self.bot, self._error, self._refused = None, None, None, False
        self.store.forget()

    async def _forget_chats(self) -> None:
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()
        self._albums.clear()
        await self.core.forget()
        self._outboxes.clear()

    # -------------------------------------------------------------- polling -

    def _start_poller(self) -> None:
        self._poller = self._spawn(self._poll())

    async def _stop_poller(self) -> None:
        poller, self._poller = self._poller, None
        if poller is not None:
            poller.cancel()
            with suppress(asyncio.CancelledError):
                await poller

    async def _poll(self) -> None:
        bot = self.bot
        assert bot is not None
        state = self.store.state
        failures = 0
        webhook_cleared = False
        while True:
            try:
                updates = await bot.get_updates(state.offset)
            except BotAPIError as exc:
                if exc.code == 401:
                    self._refused = True
                    self._error = (
                        "Telegram 不再认这个 token（可能在 BotFather 里重置过），请断开后重新连接。"
                    )
                    log.error("Telegram refused the token; polling stopped")
                    return
                if exc.code == 409 and "webhook" in exc.description and not webhook_cleared:
                    # getUpdates and a webhook exclude each other: this bot is ours now.
                    webhook_cleared = True
                    with suppress(BotAPIError, httpx.HTTPError):
                        await bot.delete_webhook()
                    continue
                if exc.code == 409:
                    self._error = "另一个程序也在用这个机器人收消息，请先停掉它。"
                failures += 1
                log.warning("getUpdates failed: %s", exc)
                await asyncio.sleep(self.backoff_delay if failures >= 3 else self.retry_delay)
                continue
            except httpx.HTTPError as exc:
                failures += 1
                log.warning("could not reach Telegram: %s", type(exc).__name__)
                await asyncio.sleep(self.backoff_delay if failures >= 3 else self.retry_delay)
                continue
            failures, self._error = 0, None
            ids = [u["update_id"] for u in updates if isinstance(u.get("update_id"), int)]
            if ids:
                # Saved before the updates are handled: a restart never replays
                # one, at the price of dropping what a crash cut off.
                state.offset = max(ids) + 1
                self.store.save()
            for update in updates:
                try:
                    self._receive(update)
                except Exception:  # one update never stops the loop
                    log.exception("could not take an update in")

    # -------------------------------------------------------------- inbound -

    def _receive(self, update: dict[str, Any]) -> None:
        """Sort one update: who sent it, and what it is."""
        account = self.account
        if account is None:
            return
        if isinstance(query := update.get("callback_query"), dict):
            self._spawn(self._on_button(query))
            return
        message = update.get("message")
        if not isinstance(message, dict):
            return
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        if (
            chat.get("type") != "private"
            or not isinstance(chat.get("id"), int)
            or sender.get("is_bot")
            or not isinstance(sender.get("id"), int)
        ):
            log.debug("ignored a message in chat %s", chat.get("id"))
            return
        if account.owner is None:
            self._pair(account, message, sender["id"])
            return
        if sender["id"] != account.owner:
            log.debug("ignored a message from %s", sender["id"])
            return
        self.store.state.last_message_at = time.time()
        self.store.save()
        peer = str(chat["id"])
        if group := message.get("media_group_id"):
            # An album comes as one message per item: wait for its last.
            group = str(group)
            self._albums.setdefault(group, (peer, []))[1].append(message)
            if timer := self._timers.get(group):
                timer.cancel()
            self._timers[group] = asyncio.get_running_loop().call_later(
                self.album_window, self._flush_album, group
            )
            return
        for group in list(self._albums):
            self._flush_album(group)
        command = _COMMAND.fullmatch(str(message.get("text") or "").strip())
        name = command.group(1).lower() if command else ""
        if name in ("help", "start"):
            self._say(peer, HELP)
        elif name == "pair":
            self._say(peer, "已经连接好了，直接发消息就行。")
        elif name in ("new", "stop"):
            self.core.receive(peer, f"/{name}")
        else:
            self._take(peer, [message])

    def _flush_album(self, group: str) -> None:
        if timer := self._timers.pop(group, None):
            timer.cancel()
        if found := self._albums.pop(group, None):
            self._take(*found)

    def _take(self, peer: str, batch: list[dict[str, Any]]) -> None:
        """One message, or an album's, as text and files."""
        texts: list[str] = []
        files: list[core.File] = []
        skipped = False
        for message in batch:
            if said := str(message.get("text") or message.get("caption") or "").strip():
                texts.append(_quoted(message) + said)
            for item in _media(message):
                if item["size"] > DOWNLOAD_LIMIT:
                    skipped = True
                    self._say(peer, f"文件太大，Telegram 只让机器人取 20 MB 以内的：{item['name']}")
                    continue
                files.append(
                    core.File(
                        item["name"],
                        lambda file_id=item["file_id"]: self._download(file_id),
                        item["mime"],
                        voice=item.get("duration"),
                    )
                )
        said = "\n".join(texts).strip()
        if said or files or not skipped:
            self.core.receive(peer, said, files)

    async def _download(self, file_id: str) -> bytes:
        bot = self.bot
        if bot is None:
            raise BotAPIError("getFile", 0, "the bot is disconnected")
        found = await bot.get_file(file_id)
        return await bot.download(str(found.get("file_path") or ""))

    def _pair(self, account: Account, message: dict[str, Any], sender: int) -> None:
        found = _PAIR.fullmatch(str(message.get("text") or "").strip())
        if found is None or account.code is None:
            log.debug("ignored a message from %s: not paired yet", sender)
            return
        if not secrets.compare_digest(found.group(1), account.code):
            self._misses += 1
            log.debug("a wrong pairing code from %s", sender)
            if self._misses >= self.pairing_tries:
                # Guessing a fresh code starts over.
                account.code, self._misses = _new_code(), 0
                self.store.save_account(account)
                log.info("pairing code replaced after %d wrong tries", self.pairing_tries)
            return
        account.owner, account.code = sender, None
        self.store.save_account(account)
        self.store.state.last_message_at = time.time()
        self.store.save()
        log.info("paired with the bot's owner")
        self._say(str(message["chat"]["id"]), f"{WELCOME}\n\n{HELP}")

    async def _on_button(self, query: dict[str, Any]) -> None:
        """A tap on a card's button."""
        account, bot = self.account, self.bot
        if account is None or bot is None:
            return
        reply: str | None = None
        try:
            sender = (query.get("from") or {}).get("id")
            kind, ask_id, choice = (str(query.get("data") or "").split(":") + ["", ""])[:3]
            if sender != account.owner:
                log.debug("ignored a button from %s", sender)
            elif kind == "ap":
                if not await self.core.decide(ask_id, approve=choice == "y"):
                    reply = OVER
            elif kind == "q":
                asks = self.core.asks(str(account.owner))
                ask = next((a for a in asks if a.id == ask_id), None)
                n = int(choice) if choice.isdigit() else -1
                if ask is None or not 0 <= n < len(ask.options):
                    reply = OVER
                elif not await self.core.answer(ask_id, ask.options[n]):
                    reply = OVER
        except Exception:  # a tap never stops the bridge
            log.exception("could not handle a button")
        with suppress(BotAPIError, httpx.HTTPError):
            await bot.answer_callback_query(str(query.get("id") or ""), reply)

    # ------------------------------------------------------------- outbound -

    def _say(self, peer: str, text: str) -> None:
        self._spawn(self._post(peer, _Say(text)))

    async def _post(self, peer: str, out: object) -> None:
        try:
            await self.core.post(peer, out)
        except Exception as exc:
            log_failure(exc)

    def _outbox(self, chat_id: int) -> Outbox:
        found = self._outboxes.get(chat_id)
        if found is None:
            found = self._outboxes[chat_id] = Outbox(lambda: self.bot, chat_id)
        return found

    async def _send(self, peer: str, out: object) -> object:
        """Draw what lovia's bridge sends; what it returns comes back as the
        ``ref`` of the next one about the same thing."""
        chat_id = int(peer)
        match out:
            case core.Typing(on=on):
                # Telegram lets "typing" lapse after five seconds, or at the
                # next message: there is nothing to turn off.
                if on and (bot := self.bot) is not None:
                    with suppress(BotAPIError, httpx.HTTPError):
                        await bot.send_chat_action(chat_id, "typing")
            case core.Text():
                return await self._show(self._outbox(chat_id), out)
            case core.Ask(outcome=None):
                text, buttons = _card(out)
                return await self._outbox(chat_id).say(text, html=True, markup=buttons)
            case core.Ask(ref=int(message_id)):
                await self._outbox(chat_id).edit(message_id, _closed(out), html=True)
            case core.Notice():
                await self._outbox(chat_id).say(_notice(out))
            case _Say(text=text):
                await self._outbox(chat_id).say(text)
            case _Upload():
                await self._outbox(chat_id).upload(out.name, out.data, out.caption)
        return None

    async def _show(self, outbox: Outbox, out: core.Text) -> Stream:
        if out.ref is None and not out.final:
            # A first message of one word, edited a moment later, flickers:
            # give the answer a moment first. What came meanwhile waits in
            # lovia's bridge, and its next Text edits it in.
            await asyncio.sleep(Outbox.gap)
        stream = out.ref if isinstance(out.ref, Stream) else Stream()
        tries = 3 if out.final else 1
        for attempt in range(1, tries + 1):
            try:
                await outbox.show(stream, out.text, markdown=out.markdown)
                break
            except (BotAPIError, httpx.HTTPError) as exc:
                if attempt == tries and out.final:
                    raise
                log_failure(exc)
                if attempt < tries:
                    # Telegram away for a moment: the answer goes on.
                    await asyncio.sleep(Outbox.gap)
        # Kept on a failed partial too: the next Text edits what was sent.
        return stream

    async def send_file(self, peer: str, name: str, data: bytes, caption: str = "") -> None:
        """Send ``data`` to a chat as a photo or a document, after what the
        chat was told before it."""
        await self.core.post(peer, _Upload(name, data, caption))
