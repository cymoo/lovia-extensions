"""The bridge: one Telegram bot on one side, lovia's HTTP API on the other.

The page hands it a bot token; the first Telegram user who sends the bot the
pairing code becomes its owner, and only the owner is served. The bridge
long-polls the bot's updates and gives each message to the owner's lovia
chat through ``ctx.api``, as the web composer would: a first message starts
a run, one that finds a run live steers it. The run's answer streams back by
editing one Telegram message; approvals and questions come as cards with
buttons.

All state lives on one :class:`Bridge`, which the extension's routes,
lifespan and tool share.
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import re
import secrets
import shutil
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .botapi import CAPTION_LIMIT, DOWNLOAD_LIMIT, PHOTO_LIMIT, TOKEN, BotAPI, BotAPIError
from .outbox import Outbox, Stream
from .store import Account, Store
from .text import escape

log = logging.getLogger("lovia_telegram")

HELP = (
    "可以发的指令：\n/new 开新对话\n/stop 停止回答\n/help 看这份说明\n\n"
    "发图片、文件、语音，助手都收得到。"
)
WELCOME = "已连接。直接发消息就能和助手聊天。"
COMMANDS = [("new", "开新对话"), ("stop", "停止回答"), ("help", "看看能发什么")]
_PAIR = re.compile(r"/pair(?:@\w+)?\s+(\d{6})")
_COMMAND = re.compile(r"/([A-Za-z_]+)(?:@\w+)?(?:\s.*)?", re.S)
#: Images Telegram shows as a photo; any other file goes as a document.
_PHOTOS = ("image/jpeg", "image/png", "image/webp")


def new_http_client() -> httpx.AsyncClient:
    """The client for Telegram's servers, through lovia's own proxy and TLS
    settings; tests put a fake behind it."""
    from lovia.http_config import client_options

    return httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0), **client_options())


def _new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


@dataclass
class _Run:
    """One followed stream of a chat's run."""

    session_id: str
    waiting: bool = False  # on the person: no typing meanwhile
    done: bool = False
    suspended: bool = False
    error: dict[str, Any] | None = None
    stream: Stream | None = None
    #: After a reconnect, the turn being replayed, rebuilt here until it has
    #: caught up with what the message already shows.
    replay: str | None = None


@dataclass
class _Follower:
    session_id: str
    task: asyncio.Task[None]

    def live(self) -> bool:
        return not self.task.done()


@dataclass
class _Chat:
    id: int
    outbox: Outbox
    queue: asyncio.Queue[list[dict[str, Any]]] = field(default_factory=asyncio.Queue)
    worker: asyncio.Task[None] | None = None
    busy: bool = False  # the worker has a batch in hand
    #: An album's messages, by ``media_group_id``, until it is complete.
    albums: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    timers: dict[str, asyncio.TimerHandle] = field(default_factory=dict)
    follower: _Follower | None = None
    #: Answers already shown: a reconnect's replay says none of them twice.
    shown: deque[str] = field(default_factory=lambda: deque(maxlen=64))


def _summary(arguments: str, limit: int = 300) -> str:
    """A tool call's arguments, short enough to read on a card."""
    try:
        args = json.loads(arguments)
    except ValueError:
        args = arguments
    if isinstance(args, dict):
        said = "\n".join(
            f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}"
            for k, v in args.items()
        )
    else:
        said = str(args)
    return said if len(said) <= limit else said[: limit - 1] + "…"


async def _sse(response: httpx.Response) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    event = ""
    async for line in response.aiter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:") and event:
            try:
                data = json.loads(line[5:])
            except ValueError:
                continue
            if isinstance(data, dict):
                yield event, data


def _api_error(response: httpx.Response) -> tuple[str, str]:
    """An API error's ``(code, message)``, whatever shape it came in."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, dict):
        return str(detail.get("code") or ""), str(detail.get("message") or "")
    return "", f"HTTP {response.status_code}"


def _keyboard(*rows: list[tuple[str, str]]) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": data} for label, data in row] for row in rows
        ]
    }


def _media(message: dict[str, Any]) -> list[dict[str, Any]]:
    """The files a message carries: ``{kind, file_id, size, name, mime}``."""
    found: list[dict[str, Any]] = []
    photos = [p for p in message.get("photo") or [] if isinstance(p, dict)]
    if photos:
        # Telegram sends each photo in several sizes: the largest is the original's.
        best = max(
            photos, key=lambda p: (p.get("width", 0) * p.get("height", 0), p.get("file_size", 0))
        )
        found.append({"kind": "photo", **_file(best, "photo.jpg", "image/jpeg")})
    if isinstance(voice := message.get("voice"), dict):
        found.append(
            {
                "kind": "voice",
                "duration": voice.get("duration") or 0,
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
            found.append({"kind": "file", **_file(item, name, mime)})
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
    typing_interval = 4.0
    retry_delay = 2.0
    backoff_delay = 30.0
    #: Wrong pairing codes before the code is replaced.
    pairing_tries = 5

    def __init__(self, data: Path, api: httpx.AsyncClient) -> None:
        self.api = api
        self.store = Store(data)
        self.account: Account | None = self.store.account()
        self.http: httpx.AsyncClient | None = None
        self.bot: BotAPI | None = None
        self._poller: asyncio.Task[None] | None = None
        self._chats: dict[int, _Chat] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._error: str | None = None
        self._misses = 0
        #: Calls whose card was answered here: a resumed run asks none again.
        self._answered: deque[str] = deque(maxlen=256)
        #: Whether lovia's lifecycle events are being read.
        self.watching = False

    # ------------------------------------------------------------ lifecycle -

    @asynccontextmanager
    async def lifespan(self, app: Any) -> AsyncIterator[None]:
        self.http = new_http_client()
        if self.account is not None:
            self.bot = BotAPI(self.http, self.account.token)
            self._start_poller()
        self._spawn(self._watch())
        try:
            yield
        finally:
            await self._stop_poller()
            await self._drop_chats()
            for task in list(self._tasks):
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self.bot = None
            await self.http.aclose()
            self.http = None

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _watch(self) -> None:
        """Follow the runs lovia starts in a Telegram chat by itself — a
        schedule's fire, a background task's report — so their answers reach
        Telegram too. A run a person started from the page is the page's."""
        while True:
            try:
                async with self.api.stream("GET", "/api/events") as res:
                    self.watching = res.status_code < 400
                    async for event, data in _sse(res):
                        if event != "run_started" or data.get("source") == "user":
                            continue
                        session_id = str(data.get("session_id") or "")
                        chat_id = self.chat_of(session_id)
                        if chat_id is not None:
                            self._reconnect(self._chat(chat_id), session_id)
            except httpx.HTTPError as exc:
                log.debug("lost lovia's events: %s", type(exc).__name__)
            self.watching = False
            await asyncio.sleep(self.retry_delay)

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
            state = self.store.state
            if state.last_message_at is not None:
                out["last_message_at"] = state.last_message_at
            if session_id := state.chats.get(str(account.owner)):
                out["session_id"] = session_id
        if self._error:
            out["error"] = self._error
        return out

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
            await self._drop_chats()
            self.store.forget()
            account = Account(token, bot_id, username, code=_new_code())
        self.store.save_account(account)
        self.store.save()
        self.account, self.bot = account, BotAPI(self.http, token)
        self._error, self._misses = None, 0
        try:
            await self.bot.set_my_commands(COMMANDS)
        except (BotAPIError, httpx.HTTPError) as exc:
            log.warning("could not set the bot's commands: %s", type(exc).__name__)
        log.info("connected to Telegram as @%s", username)
        self._start_poller()
        return None

    async def disconnect(self) -> None:
        """Forget the token, the owner and the chats' mapping, and stop."""
        await self._stop_poller()
        await self._drop_chats()
        self.account, self.bot, self._error = None, None, None
        self.store.forget()

    async def _drop_chats(self) -> None:
        chats, self._chats = list(self._chats.values()), {}
        for chat in chats:
            for timer in chat.timers.values():
                timer.cancel()
            tasks = [chat.worker, chat.follower.task if chat.follower else None]
            for task in tasks:
                if task is not None:
                    task.cancel()
            await asyncio.gather(*(t for t in tasks if t is not None), return_exceptions=True)
            await chat.outbox.close()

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

    def _chat(self, chat_id: int) -> _Chat:
        chat = self._chats.get(chat_id)
        if chat is None:
            chat = self._chats[chat_id] = _Chat(chat_id, Outbox(lambda: self.bot, chat_id))
            chat.worker = self._spawn(self._work(chat))
        return chat

    def _receive(self, update: dict[str, Any]) -> None:
        """Sort one update: who sent it, and when its turn starts."""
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
        target = self._chat(int(chat["id"]))
        if group := message.get("media_group_id"):
            # An album comes as one message per item: wait for its last.
            group = str(group)
            target.albums.setdefault(group, []).append(message)
            if timer := target.timers.get(group):
                timer.cancel()
            target.timers[group] = asyncio.get_running_loop().call_later(
                self.album_window, self._flush_album, target, group
            )
            return
        for group in list(target.albums):
            self._flush_album(target, group)
        target.queue.put_nowait([message])

    def _flush_album(self, chat: _Chat, group: str) -> None:
        if timer := chat.timers.pop(group, None):
            timer.cancel()
        if batch := chat.albums.pop(group, None):
            chat.queue.put_nowait(batch)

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
        self._chat(int(message["chat"]["id"])).outbox.say(f"{WELCOME}\n\n{HELP}")

    async def _work(self, chat: _Chat) -> None:
        """A chat's messages, one batch at a time, in order."""
        while True:
            batch = await chat.queue.get()
            chat.busy = True
            try:
                await self._handle(chat, batch)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("could not handle a message")
                chat.outbox.say("出错了，这条消息没处理成。")
            finally:
                chat.busy = False

    async def _handle(self, chat: _Chat, batch: list[dict[str, Any]]) -> None:
        first = batch[0]
        command = _COMMAND.fullmatch(str(first.get("text") or "").strip())
        if len(batch) == 1 and command is not None:
            name = command.group(1).lower()
            if name == "new":
                return await self._new_chat(chat)
            if name == "stop":
                return await self._stop_run(chat)
            if name in ("help", "start"):
                chat.outbox.say(HELP)
                return
            if name == "pair":
                chat.outbox.say("已经连接好了，直接发消息就行。")
                return
        texts: list[str] = []
        media: list[dict[str, Any]] = []
        for message in batch:
            if said := str(message.get("text") or message.get("caption") or "").strip():
                texts.append(_quoted(message) + said)
            media += _media(message)
        said = "\n".join(texts).strip()
        if not said and not media:
            chat.outbox.say("这种消息还收不了，请发文字、图片、文件或语音。")
            return
        if not media and (question := self._open_question(chat)) is not None:
            if await self._answer(chat, *question, said):
                return
        session_id = self._session(chat)
        attachments: list[dict[str, Any]] = []
        for item in media:
            if item["kind"] == "voice" and (heard := await self._hear(item)):
                said = f"{said}\n{heard}".strip()
                continue
            if (found := await self._attach(chat, session_id, item)) is not None:
                attachments.append(found)
        if said or attachments:
            await self._deliver(chat, session_id, said, attachments)

    def _session(self, chat: _Chat) -> str:
        chats = self.store.state.chats
        if str(chat.id) not in chats:
            chats[str(chat.id)] = uuid.uuid4().hex
            self.store.save()
        return chats[str(chat.id)]

    async def _download(self, item: dict[str, Any]) -> bytes:
        if "data" not in item:
            assert self.bot is not None
            found = await self.bot.get_file(item["file_id"])
            item["data"] = await self.bot.download(str(found.get("file_path") or ""))
        return bytes(item["data"])

    async def _attach(
        self, chat: _Chat, session_id: str, item: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Bring one file over as a chat attachment."""
        name = item["name"]
        if item["size"] > DOWNLOAD_LIMIT:
            chat.outbox.say(f"文件太大，Telegram 只让机器人取 20 MB 以内的：{name}")
            return None
        try:
            data = await self._download(item)
        except (BotAPIError, httpx.HTTPError) as exc:
            log.warning("could not download a file: %s", type(exc).__name__)
            chat.outbox.say(f"没能从 Telegram 取到这个文件：{name}")
            return None
        mime = item["mime"] or mimetypes.guess_type(name)[0] or "application/octet-stream"
        res = await self.api.post(
            f"/api/sessions/{session_id}/attachments", files={"file": (name, data, mime)}
        )
        if res.status_code >= 400:
            code, message = _api_error(res)
            why = {
                "file_too_large": "文件太大",
                "unsupported_file_type": "这种文件收不了",
            }.get(code, message or "没存下来")
            chat.outbox.say(f"{why}：{name}")
            return None
        saved = res.json()
        return {"name": saved["name"], "mime": saved["mime"], "kind": saved["kind"]}

    async def _hear(self, item: dict[str, Any]) -> str | None:
        """A voice message as text, when lovia transcribes and ffmpeg can make
        the WAV it takes; else ``None``, and the voice goes as a file."""
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            return None
        res = await self.api.get("/api/info")
        info = res.json() if res.status_code < 400 else {}
        if not (info.get("features") or {}).get("transcription"):
            return None
        longest = info.get("take_seconds")
        if isinstance(longest, (int, float)) and item.get("duration", 0) > longest:
            return None
        try:
            wav = await _to_wav(ffmpeg, await self._download(item))
        except (BotAPIError, httpx.HTTPError, OSError, asyncio.TimeoutError) as exc:
            log.warning("could not prepare a voice message: %s", type(exc).__name__)
            return None
        if wav is None:
            return None
        res = await self.api.post(
            "/api/transcribe", content=wav, headers={"Content-Type": "audio/wav"}
        )
        if res.status_code >= 400:
            log.warning("transcription failed: %s", _api_error(res)[1])
            return None
        return str(res.json().get("text") or "").strip() or None

    # ---------------------------------------------------------------- chats -

    async def _deliver(
        self, chat: _Chat, session_id: str, said: str, attachments: list[dict[str, Any]]
    ) -> None:
        """Give the chat a message: steer its live run, else start one."""
        body: dict[str, Any] = {"session_id": session_id, "message": said}
        if attachments:
            body["attachments"] = attachments
        follower = chat.follower
        if follower is not None and follower.live() and follower.session_id == session_id:
            res = await self.api.post("/api/chat/inject", json=body)
            if res.status_code < 400 and res.json().get("accepted"):
                return
            if res.status_code >= 400:
                chat.outbox.say(f"出错了：{_api_error(res)[1]}")
                return
            # The run ended as the message came: let its answer out first.
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(follower.task), 10)
        # Read by lovia only when this message makes the chat; ignored after.
        body.update(self.store.state.carried.get(str(chat.id), {}))
        self._follow(chat, session_id, "/api/chat/stream", json=body)

    def _follow(self, chat: _Chat, session_id: str, path: str, **request: Any) -> None:
        task = self._spawn(self._stream(chat, session_id, path, request))
        chat.follower = _Follower(session_id, task)

    def _reconnect(self, chat: _Chat, session_id: str) -> None:
        # A run with no client attached: one an answer resumed, or one lovia
        # started. Whoever hears of it first follows it; nobody twice.
        if chat.follower is not None and chat.follower.live():
            return
        self._follow(chat, session_id, "/api/chat/reconnect", params={"session_id": session_id})

    async def _stream(
        self, chat: _Chat, session_id: str, path: str, request: dict[str, Any]
    ) -> None:
        """Follow one run of the chat to its end, relaying what it says."""
        run = _Run(session_id)
        typing = self._spawn(self._typing(chat, run))
        try:
            drops = waits = 0
            while True:
                code = message = ""
                async with self.api.stream("POST", path, **request) as res:
                    if res.status_code < 400:
                        async for event, data in _sse(res):
                            self._on_event(chat, run, event, data)
                    else:
                        await res.aread()
                        code, message = _api_error(res)
                if not code:
                    if run.done or run.suspended or run.error is not None or drops >= 5:
                        break
                    # The server drops a reader that fell behind; the run goes
                    # on. Reconnecting replays what the turn has said so far.
                    drops += 1
                    path, request = "/api/chat/reconnect", {"params": {"session_id": session_id}}
                elif code == "run_stopping" and waits < 20:
                    waits += 1  # a stop still winding down: soon
                    await asyncio.sleep(0.5)
                elif path == "/api/chat/reconnect":
                    # The run ended before this got back to it: its answer is
                    # in the chat.
                    run.done = True
                    found = await self.api.get(f"/api/sessions/{session_id}")
                    if found.status_code < 400:
                        self._catch_up(chat, run, found.json().get("entries") or [])
                    break
                else:
                    run.done = True
                    chat.outbox.say(f"出错了：{message}")
                    break
        except httpx.HTTPError as exc:
            log.warning("lost the chat's stream: %s", type(exc).__name__)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("could not follow the run")
        finally:
            typing.cancel()
            self._seal(chat, run)
        if run.suspended:
            return  # its cards still wait for an answer
        error = run.error
        if not run.done and error is not None and error.get("code") != "cancelled":
            chat.outbox.say(f"出错了：{error.get('message') or error.get('code')}")

    def _seal(self, chat: _Chat, run: _Run) -> None:
        """The streamed turn is over: its message gets its last edit."""
        if run.stream is not None:
            run.stream.sealed = True
            run.stream = None
            chat.outbox.touch()
        run.replay = None

    def _shown(self, chat: _Chat, run: _Run, content: str) -> None:
        """A whole turn's text: into the message streaming it, else a new one."""
        if run.stream is not None:
            run.stream.text = content
            self._seal(chat, run)
        else:
            chat.outbox.say(content, markdown=True)
        chat.shown.append(content)

    def _on_event(self, chat: _Chat, run: _Run, event: str, data: dict[str, Any]) -> None:
        """One event of the run. Never waits on Telegram: the outbox does."""
        if event != "error":
            run.error = None  # the last one was a tool's: the run went on
        if event == "text_delta":
            delta = str(data.get("delta") or "")
            if run.stream is None:
                run.stream = chat.outbox.stream()
            if run.replay is None:
                run.stream.text += delta
            else:
                run.replay += delta
                if len(run.replay) < len(run.stream.text):
                    return
                run.stream.text, run.replay = run.replay, None
            chat.outbox.touch()
        elif event == "output_discarded":
            if run.stream is not None:
                run.stream.text, run.replay = "", None
                chat.outbox.touch()
        elif event == "message_completed":
            content = (data.get("message") or {}).get("content")
            run.replay = None
            if isinstance(content, str) and content.strip():
                self._shown(chat, run, content)
            else:
                self._seal(chat, run)
        elif event == "snapshot":
            self._catch_up(chat, run, data.get("entries") or [])
            if run.stream is not None:
                run.replay = ""  # the turn in flight is replayed from its start
        elif event == "approval_required":
            if not data.get("granted"):
                self._approval_card(chat, run, data)
        elif event == "approval_resolved":
            run.waiting = False
            if data.get("approved"):
                outcome = "已同意："
            else:
                outcome = "已停止：" if data.get("cause") == "cancel" else "已拒绝："
            self._close_call(run.session_id, str(data.get("id") or ""), outcome)
        elif event == "tool_call" and data.get("name") == "ask_human":
            self._question_card(chat, run, data)
        elif event == "tool_result":
            if self._close_call(run.session_id, str(data.get("id") or ""), "已回答：", "question"):
                run.waiting = False
        elif event == "suspended":
            run.suspended = True
        elif event == "error":
            run.error = data
        elif event == "done":
            run.done = True
            output = data.get("output")
            if output is None:
                return
            if not isinstance(output, str):
                output = f"```json\n{json.dumps(output, ensure_ascii=False, indent=2)}\n```"
            if output.strip() and output not in chat.shown:
                self._shown(chat, run, output)

    def _catch_up(self, chat: _Chat, run: _Run, entries: list[dict[str, Any]]) -> None:
        """Show what ``entries`` say that Telegram has not had: the assistant's
        words after the last thing the user said."""
        tail: list[dict[str, Any]] = []
        for entry in entries:
            tail = [] if entry.get("role") == "user" else [*tail, entry]
        for entry in tail:
            content = entry.get("content")
            if (
                entry.get("role") == "assistant"
                and isinstance(content, str)
                and content.strip()
                and content not in chat.shown
            ):
                self._shown(chat, run, content)

    # ---------------------------------------------------------------- cards -

    def _open_card(
        self,
        chat: _Chat,
        card: dict[str, Any],
        text: str,
        buttons: Callable[[str], dict[str, Any]],
    ) -> str | None:
        """Send a card with buttons, unless one for its call is open already
        (a reconnect replays the request); the key its buttons carry."""
        cards = self.store.state.cards
        call = (card["session_id"], card["call_id"])
        if card["call_id"] in self._answered or any(
            (c["session_id"], c["call_id"]) == call for c in cards.values()
        ):
            return None
        key = secrets.token_hex(4)
        cards[key] = card
        self.store.save()
        sent = chat.outbox.say(text, html=True, markup=buttons(key))

        def keep_id(done: asyncio.Future[int | None]) -> None:
            if not done.cancelled() and done.result() is not None:
                card["message_id"] = done.result()
                if key in self.store.state.cards:
                    self.store.save()

        sent.add_done_callback(keep_id)
        return key

    def _approval_card(self, chat: _Chat, run: _Run, data: dict[str, Any]) -> None:
        head = (
            f"<b>{escape(str(data.get('name') or ''))}</b>\n"
            f"<pre>{escape(_summary(str(data.get('arguments') or '')))}</pre>"
        )
        if reason := str(data.get("reason") or "").strip():
            head += f"\n<i>{escape(reason)}</i>"
        card = {
            "kind": "approval",
            "chat": chat.id,
            "session_id": run.session_id,
            "call_id": str(data.get("id") or ""),
            "head": head,
            "message_id": None,
        }
        run.waiting = True
        self._open_card(
            chat,
            card,
            f"需要你同意：{head}",
            lambda key: _keyboard([("同意", f"ap:{key}:y"), ("拒绝", f"ap:{key}:n")]),
        )

    def _question_card(self, chat: _Chat, run: _Run, data: dict[str, Any]) -> None:
        try:
            args = json.loads(str(data.get("arguments") or "{}"))
        except ValueError:
            args = {}
        if not isinstance(args, dict):
            args = {}
        options = [
            str(o.get("label") if isinstance(o, dict) else o) for o in args.get("options") or []
        ]
        head = escape(str(args.get("question") or "助手有个问题要问你。"))
        card = {
            "kind": "question",
            "chat": chat.id,
            "session_id": run.session_id,
            "call_id": str(data.get("id") or ""),
            "head": head,
            "options": options,
            "message_id": None,
        }
        run.waiting = True
        hint = "点一个选项，或直接回复。" if options else "直接回复即可。"
        self._open_card(
            chat,
            card,
            f"{head}\n\n<i>{hint}</i>",
            lambda key: _keyboard(
                *([(label[:60], f"q:{key}:{n}")] for n, label in enumerate(options))
            ),
        )

    def _close(self, key: str, outcome: str, answer: str | None = None) -> None:
        """Take a card's buttons away and say how it ended."""
        card = self.store.state.cards.pop(key, None)
        if card is None:
            return
        self.store.save()
        text = f"{outcome}{card['head']}"
        if answer is not None:
            text += f"\n\n你的回答：{escape(answer)}"
        self._chat(int(card["chat"])).outbox.edit(lambda: card.get("message_id"), text, html=True)

    def _close_call(
        self, session_id: str, call_id: str, outcome: str, kind: str | None = None
    ) -> bool:
        for key, card in list(self.store.state.cards.items()):
            if card["session_id"] == session_id and card["call_id"] == call_id:
                if kind is None or card["kind"] == kind:
                    self._close(key, outcome)
                    return True
        return False

    def _open_question(self, chat: _Chat) -> tuple[str, dict[str, Any]] | None:
        session_id = self.store.state.chats.get(str(chat.id))
        for key, card in self.store.state.cards.items():
            if card["kind"] == "question" and card["session_id"] == session_id:
                return key, card
        return None

    async def _answer(self, chat: _Chat, key: str, card: dict[str, Any], said: str) -> bool:
        """Answer a card's question; false when it no longer waits."""
        res = await self.api.post(
            "/api/chat/answer", json={"session_id": card["session_id"], "answer": said}
        )
        if res.status_code >= 400:
            self._close(key, "已结束：")
            return False
        self._answered.append(card["call_id"])
        self._close(key, "已回答：", said)
        if res.json().get("resumed"):
            self._reconnect(chat, card["session_id"])
        return True

    async def _on_button(self, query: dict[str, Any]) -> None:
        """A tap on a card's button."""
        account, bot = self.account, self.bot
        if account is None or bot is None:
            return
        reply: str | None = None
        try:
            sender = (query.get("from") or {}).get("id")
            kind, key, choice = (str(query.get("data") or "").split(":") + ["", "", ""])[:3]
            card = self.store.state.cards.get(key)
            if sender != account.owner:
                log.debug("ignored a button from %s", sender)
            elif card is None:
                reply = "这个请求已经结束了。"
            elif kind == "ap" and card["kind"] == "approval":
                reply = await self._decide(card, key, approve=choice == "y")
            elif kind == "q" and card["kind"] == "question" and choice.isdigit():
                options = card.get("options") or []
                if int(choice) < len(options):
                    chat = self._chat(int(card["chat"]))
                    if not await self._answer(chat, key, card, options[int(choice)]):
                        reply = "这个问题已经结束了。"
        except Exception:  # a tap never stops the bridge
            log.exception("could not handle a button")
        with suppress(BotAPIError, httpx.HTTPError):
            await bot.answer_callback_query(str(query.get("id") or ""), reply)

    async def _decide(self, card: dict[str, Any], key: str, *, approve: bool) -> str | None:
        res = await self.api.post(
            "/api/chat/approve",
            json={
                "session_id": card["session_id"],
                "call_id": card["call_id"],
                "decision": "approve" if approve else "deny",
            },
        )
        if res.status_code >= 400:
            self._close(key, "已失效：")
            return "这个请求已经不在等回复了。"
        self._answered.append(card["call_id"])
        self._close(key, "已同意：" if approve else "已拒绝：")
        if res.json().get("resumed"):
            self._reconnect(self._chat(int(card["chat"])), card["session_id"])
        return None

    # ------------------------------------------------------------- commands -

    async def _forget_follower(self, chat: _Chat) -> bool:
        """Stop hearing the chat's run (it goes on in lovia); whether one was live."""
        follower, chat.follower = chat.follower, None
        if follower is None or not follower.live():
            return False
        follower.task.cancel()
        await asyncio.gather(follower.task, return_exceptions=True)
        return True

    async def _new_chat(self, chat: _Chat) -> None:
        for group in list(chat.albums):
            self._flush_album(chat, group)
        await self._forget_follower(chat)
        state, key = self.store.state, str(chat.id)
        old = state.chats.get(key)
        # The new chat works where the old one did, as freely: a mode set on
        # the page once holds for every Telegram chat after it.
        settings: dict[str, str] = {}
        if old is not None:
            with suppress(httpx.HTTPError, ValueError):
                res = await self.api.get(f"/api/sessions/{old}")
                if res.status_code < 400:
                    found = res.json()
                    settings = {
                        name: found[name]
                        for name in ("workspace_mode", "workspace_root")
                        if found.get(name)
                    }
        state.chats[key] = uuid.uuid4().hex
        if settings:
            state.carried[key] = settings
        else:
            state.carried.pop(key, None)
        self.store.save()
        chat.outbox.say("已开新对话。")

    async def _stop_run(self, chat: _Chat) -> None:
        session_id = self.store.state.chats.get(str(chat.id))
        live = await self._forget_follower(chat)
        if session_id is not None:
            # A run suspended on a card is stopped too.
            await self.api.post("/api/chat/cancel", params={"session_id": session_id})
            for key, card in list(self.store.state.cards.items()):
                if card["session_id"] == session_id:
                    live = True
                    self._close(key, "已停止：")
        chat.outbox.say("已停止。" if live else "现在没有在进行的回答。")

    # ------------------------------------------------------------- outbound -

    async def _typing(self, chat: _Chat, run: _Run) -> None:
        """Show "typing" while the run works: Telegram lets it lapse after
        five seconds, or at the next message."""
        while True:
            bot = self.bot
            if bot is not None and not run.waiting:
                with suppress(BotAPIError, httpx.HTTPError):
                    await bot.send_chat_action(chat.id, "typing")
            await asyncio.sleep(self.typing_interval)

    def chat_of(self, session_id: str | None) -> int | None:
        """The Telegram chat whose lovia chat ``session_id`` is, if any."""
        if session_id is None or self.account is None or self.account.owner is None:
            return None
        for chat_id, chat in self.store.state.chats.items():
            if chat == session_id:
                return int(chat_id)
        return None

    async def send_file(self, chat_id: int, name: str, data: bytes, caption: str = "") -> None:
        """Send ``data`` to a chat as a photo or a document, after what the
        chat was told before it."""
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        kind = "photo" if mime in _PHOTOS and len(data) <= PHOTO_LIMIT else "document"
        chat = self._chat(chat_id)
        caption = caption.strip()
        if len(caption) > CAPTION_LIMIT:
            chat.outbox.say(caption)
            caption = ""

        async def send(bot: BotAPI) -> None:
            try:
                await bot.send_file(chat_id, kind, name, data, mime, caption)
            except BotAPIError as exc:
                if kind != "photo" or exc.code != 400:
                    raise
                # A photo Telegram will not take (its size or shape) goes as a file.
                await bot.send_file(chat_id, "document", name, data, mime, caption)

        await chat.outbox.call(send)


async def _to_wav(ffmpeg: str, data: bytes) -> bytes | None:
    """Telegram's OGG/Opus voice as the 16 kHz mono WAV lovia transcribes."""
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-loglevel", "error", "-i", "pipe:0",
        "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    try:
        out, _ = await asyncio.wait_for(proc.communicate(data), 60)
    finally:
        if proc.returncode is None:
            proc.kill()
    return out if proc.returncode == 0 and out else None
