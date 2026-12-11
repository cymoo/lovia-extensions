"""The bridge: one WeChat account on one side, lovia's HTTP API on the other.

It logs the account in with a QR code, long-polls its messages, and gives
each to the owner's lovia chat through ``ctx.api`` — as the web composer
would: a first message starts a run, one that finds a run live steers it.
The run's answers, approval requests and questions go back as WeChat
messages.

All state lives on one :class:`Bridge`, which the extension's routes,
lifespan and tool share.
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import time
import uuid
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import segno

from . import ilink
from .ilink import ILink, ILinkError
from .store import Account, Store
from .text import split, to_plain

log = logging.getLogger("lovia_weixin")

QR_REFRESHES = 3
HELP = "可以发的指令：\n/new 开新对话\n/stop 停止回答\n/help 看这份说明"


def new_http_client() -> httpx.AsyncClient:
    """The client for WeChat's servers; tests put a fake behind it."""
    return httpx.AsyncClient(follow_redirects=True)


@dataclass
class _Login:
    qrcode: str
    qr: str
    base_url: str = ilink.API_BASE_URL
    need_pin: bool = False
    #: The PIN sent with each poll until the server accepts it.
    code: str | None = None
    entered: asyncio.Event = field(default_factory=asyncio.Event)
    refreshes: int = 1
    task: asyncio.Task[None] | None = None


@dataclass
class _Pending:
    """What the next reply from a peer answers."""

    kind: str  # "approval" | "question"
    session_id: str
    call_id: str
    #: A question's choices: a bare number in reply picks one.
    options: list[str] = field(default_factory=list)


@dataclass
class _Run:
    """One followed stream."""

    waiting: bool = False  # on the person: no typing meanwhile
    done: bool = False
    suspended: bool = False
    error: dict[str, Any] | None = None


@dataclass
class _Peer:
    id: str
    queue: asyncio.Queue[list[dict[str, Any]]] = field(default_factory=asyncio.Queue)
    worker: asyncio.Task[None] | None = None
    busy: bool = False  # the worker has a batch in hand
    #: Images still inside their quiet window.
    open: list[dict[str, Any]] = field(default_factory=list)
    timer: asyncio.TimerHandle | None = None
    follower: asyncio.Task[None] | None = None
    pending: _Pending | None = None
    #: The last answer relayed: a replay of it is not sent twice.
    said: str | None = None
    answered: set[str] = field(default_factory=set)
    ticket: str = ""
    ticket_at: float = 0.0  # when to ask for the typing ticket again
    ticket_retry: float = 2.0


def qr_data_url(content: str) -> str:
    """``qrcode_img_content`` is the text a QR code holds, not a picture."""
    return str(segno.make(content, error="m").svg_data_uri(scale=6, border=2))


def _is_command(message: dict[str, Any]) -> bool:
    items = message.get("item_list") or []
    return (
        len(items) == 1
        and items[0].get("type") == ilink.ITEM_TEXT
        and str((items[0].get("text_item") or {}).get("text") or "").lstrip().startswith("/")
    )


def _is_images(message: dict[str, Any]) -> bool:
    items = message.get("item_list") or []
    return bool(items) and all(i.get("type") == ilink.ITEM_IMAGE for i in items)


def _image_name(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image.png"
    if data.startswith(b"GIF8"):
        return "image.gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image.webp"
    return "image.jpg"


def _summary(arguments: str, limit: int = 300) -> str:
    """A tool call's arguments, short enough to read in a chat bubble."""
    try:
        args = json.loads(arguments)
    except ValueError:
        args = arguments
    if isinstance(args, dict):
        lines = [
            f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}"
            for k, v in args.items()
        ]
        said = "\n".join(lines)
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


class Bridge:
    # Timings, in seconds; tests shorten them.
    batch_window = 3.0
    typing_interval = 5.0
    qr_poll_gap = 1.0
    login_timeout = 480.0
    retry_delay = 2.0
    backoff_delay = 30.0
    pause_seconds = 3600.0

    def __init__(self, data: Path, api: httpx.AsyncClient) -> None:
        self.api = api
        self.store = Store(data)
        self.account: Account | None = self.store.account()
        self.http: httpx.AsyncClient | None = None
        self._login: _Login | None = None
        self._error: str | None = None
        self._poller: asyncio.Task[None] | None = None
        self._peers: dict[str, _Peer] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        #: Whether lovia's lifecycle events are being read (not yet in the
        #: first moments after a start: the server listens after the lifespan).
        self.watching = False

    # ------------------------------------------------------------ lifecycle -

    @asynccontextmanager
    async def lifespan(self, app: Any) -> AsyncIterator[None]:
        self.http = new_http_client()
        if self.account is not None:
            self._start_poller()
        if self.api is not None:
            self._spawn(self._watch())
        try:
            yield
        finally:
            await self._stop_login()
            await self._stop_poller()
            for task in list(self._tasks):
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            for peer in self._peers.values():
                if peer.timer is not None:
                    peer.timer.cancel()
            self._peers.clear()
            await self.http.aclose()
            self.http = None

    async def _watch(self) -> None:
        """Follow the runs lovia starts in a WeChat chat by itself — a
        schedule's fire, a background task's report — so their answers reach
        WeChat too. A run a person started from the page is the page's."""
        while True:
            try:
                async with self.api.stream("GET", "/api/events") as res:
                    self.watching = res.status_code < 400
                    async for event, data in _sse(res):
                        if event != "run_started" or data.get("source") == "user":
                            continue
                        session_id = str(data.get("session_id") or "")
                        peer_id = self.peer_of(session_id)
                        if peer_id is None:
                            continue
                        peer = self._peer(peer_id)
                        if peer.follower is None or peer.follower.done():
                            self._reconnect(peer, session_id)
            except httpx.HTTPError as exc:
                log.debug("lost lovia's events: %s", type(exc).__name__)
            self.watching = False
            await asyncio.sleep(self.retry_delay)

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _link(self) -> ILink:
        assert self.http is not None
        account = self.account
        if account is None:
            return ILink(self.http)
        return ILink(self.http, base_url=account.base_url, token=account.token)

    def _paused(self) -> bool:
        until = self.store.state.pause_until
        return until is not None and until > time.time()

    # --------------------------------------------------------------- status -

    def status(self) -> dict[str, Any]:
        state = self.store.state
        out: dict[str, Any] = {"state": "disconnected"}
        if self._login is not None:
            out["state"] = "need_pin" if self._login.need_pin else "scanning"
            out["qr"] = self._login.qr
        elif self.account is not None:
            out["state"] = "paused" if self._paused() else "connected"
            if self._paused():
                out["pause_until"] = state.pause_until
            if state.last_message_at is not None:
                out["last_message_at"] = state.last_message_at
            if session_id := state.chats.get(self.account.owner):
                out["session_id"] = session_id
        elif self._error:
            out["state"] = "error"
        if self._error:
            out["error"] = self._error
        return out

    # ---------------------------------------------------------------- login -

    async def start_login(self) -> None:
        """Fetch a binding QR code and start polling it. An account already
        connected stays so until the new binding is confirmed."""
        await self._stop_login()
        self._error = None
        try:
            self._login = await self._new_qr(None)
        except (httpx.HTTPError, ILinkError, ValueError) as exc:
            log.warning("could not get a QR code: %s", type(exc).__name__)
            self._error = "拿不到二维码，请检查网络后重试。"
            return
        self._login.task = self._spawn(self._run_login(self._login))

    async def _new_qr(self, login: _Login | None) -> _Login:
        assert self.http is not None
        tokens = [self.account.token] if self.account is not None else []
        found = await ILink(self.http).get_bot_qrcode(tokens)
        qrcode = str(found.get("qrcode") or "")
        content = str(found.get("qrcode_img_content") or "")
        if not qrcode or not content:
            raise ILinkError("get_bot_qrcode: no QR code in the answer")
        if login is None:
            return _Login(qrcode=qrcode, qr=qr_data_url(content))
        login.qrcode, login.qr = qrcode, qr_data_url(content)
        login.need_pin, login.code = False, None
        login.entered.clear()
        return login

    def submit_pin(self, code: str) -> bool:
        """The number the phone shows; sent with the next poll."""
        login = self._login
        if login is None or not login.need_pin or not code.strip():
            return False
        login.code = code.strip()
        login.entered.set()
        return True

    async def cancel_login(self) -> None:
        await self._stop_login()
        self._error = None

    async def _stop_login(self) -> None:
        login, self._login = self._login, None
        if login is not None and login.task is not None:
            login.task.cancel()
            with suppress(asyncio.CancelledError):
                await login.task

    async def _run_login(self, login: _Login) -> None:
        try:
            self._error = await self._poll_login(login)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the login must end in a state the page shows
            log.exception("login failed")
            self._error = f"连接失败：{type(exc).__name__}"
        finally:
            if self._login is login:
                self._login = None

    async def _poll_login(self, login: _Login) -> str | None:
        """Poll the binding to its end; what went wrong, or ``None``."""
        assert self.http is not None
        link = ILink(self.http)
        deadline = time.monotonic() + self.login_timeout
        while time.monotonic() < deadline:
            found = await link.get_qrcode_status(
                login.qrcode, base_url=login.base_url, verify_code=login.code
            )
            status = str(found.get("status") or "wait")
            if "need_verifycode" in status:
                # Still asked after a number was sent: it did not match.
                self._error = "数字不对，请再输一次。" if login.code else None
                login.need_pin, login.code = True, None
                login.entered.clear()
                try:
                    left = max(deadline - time.monotonic(), 0)
                    await asyncio.wait_for(login.entered.wait(), left)
                except asyncio.TimeoutError:
                    break
                self._error = None
                continue
            if status == "scaned":
                login.need_pin, login.code = False, None
            elif status in ("expired", "verify_code_blocked"):
                login.refreshes += 1
                if login.refreshes > QR_REFRESHES:
                    return (
                        "二维码多次失效，请稍后再试。"
                        if status == "expired"
                        else "数字多次输错，请稍后再试。"
                    )
                try:
                    await self._new_qr(login)
                except (httpx.HTTPError, ILinkError, ValueError):
                    return "刷新二维码失败，请重试。"
                login.base_url = ilink.API_BASE_URL
            elif status == "scaned_but_redirect":
                if host := str(found.get("redirect_host") or ""):
                    login.base_url = f"https://{host}"
            elif status == "binded_redirect":
                # Already bound to this client: no new credentials come.
                if self.account is not None:
                    return None
                return (
                    "这个微信已经连接过，但这里没有它的凭证。请在微信里解除 ClawBot 的连接后重试。"
                )
            elif status == "confirmed":
                return await self._confirmed(found)
            await asyncio.sleep(self.qr_poll_gap)
        return "连接超时，请重试。"

    async def _confirmed(self, found: dict[str, Any]) -> str | None:
        token = str(found.get("bot_token") or "")
        bot_id = str(found.get("ilink_bot_id") or "")
        owner = str(found.get("ilink_user_id") or "")
        if not token or not bot_id or not owner:
            return "连接失败：微信没有返回完整的账号信息。"
        account = Account(
            token=token,
            bot_id=bot_id,
            base_url=str(found.get("baseurl") or "").strip() or ilink.API_BASE_URL,
            owner=owner,
        )
        previous = self.account
        await self._stop_poller()
        if previous is None or (previous.bot_id, previous.owner) != (bot_id, owner):
            # Another bot's cursor and tokens mean nothing to this one.
            self.store.forget()
        self.store.state.pause_until = None
        self.store.save_account(account)
        self.store.save()
        self.account = account
        log.info("connected to WeChat as bot %s", bot_id)
        self._start_poller()
        return None

    async def logout(self) -> None:
        """Forget the account, its chats' mapping included, and stop."""
        await self._stop_login()
        await self._stop_poller()
        for peer in self._peers.values():
            if peer.timer is not None:
                peer.timer.cancel()
            for task in (peer.worker, peer.follower):
                if task is not None:
                    task.cancel()
        self._peers.clear()
        self.account = None
        self._error = None
        self.store.forget()

    # -------------------------------------------------------------- polling -

    def _start_poller(self) -> None:
        self._poller = self._spawn(self._poll())

    async def _stop_poller(self) -> None:
        poller, self._poller = self._poller, None
        if poller is None:
            return
        poller.cancel()
        with suppress(asyncio.CancelledError):
            await poller
        if self.account is not None and self.http is not None:
            await self._notify("notify_stop")

    async def _notify(self, what: str) -> None:
        try:
            found = await getattr(self._link(), what)()
            if found.get("ret"):
                log.warning("%s: ret=%s", what, found.get("ret"))
        except (httpx.HTTPError, ILinkError, ValueError) as exc:
            log.warning("%s failed (ignored): %s", what, type(exc).__name__)

    async def _poll(self) -> None:
        state = self.store.state
        if self._paused():
            await asyncio.sleep(max((state.pause_until or 0) - time.time(), 0))
        await self._notify("notify_start")
        link = self._link()
        timeout = ilink.LONG_POLL_TIMEOUT
        failures = 0
        while True:
            try:
                found = await link.get_updates(state.cursor, timeout=timeout)
            except (httpx.HTTPError, ILinkError, ValueError) as exc:
                found = {"ret": -1, "errmsg": type(exc).__name__}
            suggested = found.get("longpolling_timeout_ms")
            if isinstance(suggested, (int, float)) and suggested > 0:
                timeout = suggested / 1000
            ret, errcode = found.get("ret") or 0, found.get("errcode") or 0
            if ilink.SESSION_PAUSED in (ret, errcode):
                state.pause_until = time.time() + self.pause_seconds
                self.store.save()
                log.error("WeChat asked for a pause; polling again in an hour")
                failures = 0
                await asyncio.sleep(self.pause_seconds)
                state.pause_until = None
                self.store.save()
                continue
            if ret or errcode:
                failures += 1
                log.warning(
                    "getupdates failed: ret=%s errcode=%s %s",
                    ret,
                    errcode,
                    found.get("errmsg") or "",
                )
                if failures >= 3:
                    failures = 0
                    await asyncio.sleep(self.backoff_delay)
                else:
                    await asyncio.sleep(self.retry_delay)
                continue
            failures = 0
            cursor = found.get("get_updates_buf")
            if isinstance(cursor, str) and cursor and cursor != state.cursor:
                # Saved before the messages are handled: a restart never
                # replays one, at the price of dropping what a crash cut off.
                state.cursor = cursor
                self.store.save()
            for message in found.get("msgs") or []:
                try:
                    self._receive(message)
                except Exception:  # one message never stops the loop
                    log.exception("could not take a message in")

    # -------------------------------------------------------------- inbound -

    def _peer(self, peer_id: str) -> _Peer:
        peer = self._peers.get(peer_id)
        if peer is None:
            peer = self._peers[peer_id] = _Peer(peer_id)
            peer.worker = self._spawn(self._work(peer))
        return peer

    def _receive(self, message: dict[str, Any]) -> None:
        """Sort one update: who sent it, and when its turn starts."""
        account = self.account
        sender = str(message.get("from_user_id") or "")
        if account is None or message.get("message_type") == ilink.MESSAGE_BOT:
            return
        if message.get("group_id") or sender != account.owner:
            log.debug("ignored a message from %s", sender or "(nobody)")
            return
        state = self.store.state
        state.last_message_at = time.time()
        if token := message.get("context_token"):
            state.context_tokens[sender] = str(token)
        self.store.save()
        peer = self._peer(sender)
        if _is_images(message):
            # A send of several images comes as several messages: wait for
            # the burst to end. Anything else that comes joins it and goes.
            peer.open.append(message)
            if peer.timer is not None:
                peer.timer.cancel()
            loop = asyncio.get_running_loop()
            peer.timer = loop.call_later(self.batch_window, self._flush, peer)
            return
        if _is_command(message):
            self._flush(peer)
            peer.queue.put_nowait([message])
            return
        peer.open.append(message)
        self._flush(peer)

    def _flush(self, peer: _Peer) -> None:
        if peer.timer is not None:
            peer.timer.cancel()
            peer.timer = None
        if peer.open:
            batch, peer.open = peer.open, []
            peer.queue.put_nowait(batch)

    async def _work(self, peer: _Peer) -> None:
        """A peer's messages, one batch at a time, in order."""
        while True:
            batch = await peer.queue.get()
            peer.busy = True
            try:
                await self._handle(peer, batch)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("could not handle a message")
                await self._say(peer, "出错了，这条消息没处理成。")
            finally:
                peer.busy = False

    async def _handle(self, peer: _Peer, batch: list[dict[str, Any]]) -> None:
        if len(batch) == 1 and _is_command(batch[0]):
            words = str(batch[0]["item_list"][0]["text_item"]["text"]).split()
            command = words[0].lower() if words else ""
            if command == "/new":
                return await self._new_chat(peer)
            if command == "/stop":
                return await self._stop_run(peer)
            if command == "/help":
                return await self._say(peer, HELP)
        texts: list[str] = []
        media: list[tuple[str, dict[str, Any]]] = []
        for message in batch:
            for item in message.get("item_list") or []:
                kind = item.get("type")
                if kind == ilink.ITEM_TEXT:
                    if said := str((item.get("text_item") or {}).get("text") or ""):
                        texts.append(_quoted(item) + said)
                elif kind == ilink.ITEM_VOICE:
                    if said := str((item.get("voice_item") or {}).get("text") or ""):
                        texts.append(said)
                    else:
                        await self._say(peer, "这条语音没能转成文字，请发文字。")
                elif kind == ilink.ITEM_IMAGE:
                    media.append(("image", item))
                elif kind == ilink.ITEM_FILE:
                    media.append(("file", item))
                elif kind == ilink.ITEM_VIDEO:
                    media.append(("video", item))
        said = "\n".join(texts).strip()
        if not said and not media:
            return
        pending = peer.pending
        if pending is not None and not media:
            if pending.kind == "approval" and said in ("1", "2"):
                return await self._decide(peer, pending, approve=said == "1")
            if pending.kind == "question" and await self._answer(peer, pending, said):
                return
        session_id = self._chat(peer)
        attachments = [
            found
            for kind, item in media
            if (found := await self._attach(peer, session_id, kind, item)) is not None
        ]
        if said or attachments:
            await self._deliver(peer, session_id, said, attachments)

    def _chat(self, peer: _Peer) -> str:
        chats = self.store.state.chats
        if peer.id not in chats:
            chats[peer.id] = uuid.uuid4().hex
            self.store.save()
        return chats[peer.id]

    async def _attach(
        self, peer: _Peer, session_id: str, kind: str, item: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Bring one media item over as a chat attachment."""
        name = {"image": "image.jpg", "video": "video.mp4"}.get(kind) or str(
            (item.get("file_item") or {}).get("file_name") or "file.bin"
        )
        try:
            media, key = ilink.media_key(item, kind)
            data = await self._link().download(media, key=key)
        except (httpx.HTTPError, ILinkError, ValueError) as exc:
            log.warning("could not download a %s: %s", kind, exc)
            await self._say(peer, f"没能从微信取到这个文件：{name}")
            return None
        if kind == "image":
            name = _image_name(data)
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        res = await self.api.post(
            f"/api/sessions/{session_id}/attachments", files={"file": (name, data, mime)}
        )
        if res.status_code >= 400:
            code, message = _api_error(res)
            why = {
                "file_too_large": "文件太大",
                "unsupported_file_type": "这种文件收不了",
            }.get(code, message or "没存下来")
            await self._say(peer, f"{why}：{name}")
            return None
        saved = res.json()
        return {"name": saved["name"], "mime": saved["mime"], "kind": saved["kind"]}

    # ---------------------------------------------------------------- chats -

    async def _deliver(
        self, peer: _Peer, session_id: str, said: str, attachments: list[dict[str, Any]]
    ) -> None:
        """Give the chat a message: steer its live run, else start one."""
        body: dict[str, Any] = {"session_id": session_id, "message": said}
        if attachments:
            body["attachments"] = attachments
        follower = peer.follower
        if follower is not None and not follower.done():
            res = await self.api.post("/api/chat/inject", json=body)
            if res.status_code < 400 and res.json().get("accepted"):
                return
            if res.status_code >= 400:
                return await self._say(peer, f"出错了：{_api_error(res)[1]}")
            # The run ended as the message came: let its answer out first.
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(follower), 10)
        # Read by lovia only when this message makes the chat; ignored after.
        body.update(self.store.state.carried.get(peer.id, {}))
        self._follow(peer, session_id, "/api/chat/stream", json=body)

    def _follow(self, peer: _Peer, session_id: str, path: str, **request: Any) -> None:
        peer.follower = self._spawn(self._stream(peer, session_id, path, request))

    async def _stream(
        self, peer: _Peer, session_id: str, path: str, request: dict[str, Any]
    ) -> None:
        """Follow one run of the chat to its end, relaying what it says."""
        run = _Run()
        typing = self._spawn(self._typing(peer, run))
        try:
            drops = waits = 0
            while True:
                code = message = ""
                async with self.api.stream("POST", path, **request) as res:
                    if res.status_code < 400:
                        async for event, data in _sse(res):
                            await self._on_event(peer, session_id, run, event, data)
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
                    # The run ended before this got back to it: its answer
                    # is in the chat.
                    run.done = True
                    found = await self.api.get(f"/api/sessions/{session_id}")
                    if found.status_code < 400:
                        await self._catch_up(peer, found.json().get("entries") or [])
                    break
                else:
                    run.done = True
                    await self._say(peer, f"出错了：{message}")
                    break
        except httpx.HTTPError as exc:
            log.warning("lost the chat's stream: %s", type(exc).__name__)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("could not follow the run")
        finally:
            typing.cancel()
            with suppress(Exception):
                await self._stop_typing(peer)
        if run.suspended:
            return  # its card still waits for an answer
        pending = peer.pending
        if pending is not None and pending.session_id == session_id:
            peer.pending = None
        error = run.error
        if not run.done and error is not None and error.get("code") != "cancelled":
            await self._say(peer, f"出错了：{error.get('message') or error.get('code')}")

    async def _on_event(
        self, peer: _Peer, session_id: str, run: _Run, event: str, data: dict[str, Any]
    ) -> None:
        if event != "error":
            run.error = None  # the last one was a tool's: the run went on
        if event == "message_completed":
            # A turn that calls no tool is an answer; a steer may follow it
            # with more turns, so each is sent as it comes.
            peer.said = None  # live: the same words twice are two answers
            await self._catch_up(peer, [data.get("message") or {}])
        elif event == "snapshot":
            await self._catch_up(peer, data.get("entries") or [])
        elif event == "approval_required":
            if data.get("granted"):
                return
            call_id = str(data.get("id") or "")
            peer.pending = _Pending("approval", session_id, call_id)
            run.waiting = True
            lines = [f"需要你同意：{data.get('name')}", _summary(str(data.get("arguments") or ""))]
            if reason := data.get("reason"):
                lines.append(str(reason))
            lines.append("回复 1 同意，2 拒绝")
            await self._say(peer, "\n".join(lines))
        elif event == "approval_resolved":
            pending = peer.pending
            if pending and pending.kind == "approval" and pending.call_id == data.get("id"):
                peer.pending = None
            run.waiting = False
        elif event == "tool_call" and data.get("name") == "ask_human":
            call_id = str(data.get("id") or "")
            if call_id in peer.answered:  # asked again by a resumed run
                return
            said, options = _question(str(data.get("arguments") or ""))
            peer.pending = _Pending("question", session_id, call_id, options)
            run.waiting = True
            await self._say(peer, said)
        elif event == "tool_result":
            pending = peer.pending
            if pending and pending.kind == "question" and pending.call_id == data.get("id"):
                peer.pending = None
                run.waiting = False
        elif event == "suspended":
            run.suspended = True
        elif event == "error":
            run.error = data
        elif event == "done":
            run.done = True
            output = data.get("output")
            if output is None or output == peer.said:
                return
            if not isinstance(output, str):
                output = json.dumps(output, ensure_ascii=False, indent=2)
            if output.strip():
                await self._say(peer, output, markdown=not data.get("direct"))

    async def _catch_up(self, peer: _Peer, entries: list[dict[str, Any]]) -> None:
        """Send the answer among ``entries`` that WeChat has not had: an
        assistant turn with no tool call, after the last thing the user said."""
        tail: list[dict[str, Any]] = []
        for entry in entries:
            tail = [] if entry.get("role") == "user" else [*tail, entry]
        for entry in tail:
            content = entry.get("content")
            if (
                entry.get("role") == "assistant"
                and not entry.get("tool_calls")
                and isinstance(content, str)
                and content.strip()
                and content != peer.said
            ):
                peer.said = content
                await self._say(peer, content, markdown=True)

    async def _decide(self, peer: _Peer, pending: _Pending, *, approve: bool) -> None:
        res = await self.api.post(
            "/api/chat/approve",
            json={
                "session_id": pending.session_id,
                "call_id": pending.call_id,
                "decision": "approve" if approve else "deny",
            },
        )
        if peer.pending is pending:
            peer.pending = None
        if res.status_code >= 400:
            return await self._say(peer, "这个请求已经不在等回复了。")
        peer.answered.add(pending.call_id)
        if res.json().get("resumed"):
            self._reconnect(peer, pending.session_id)

    async def _answer(self, peer: _Peer, pending: _Pending, said: str) -> bool:
        """Answer the chat's question; false when it no longer waits."""
        if said.isdigit() and 0 < int(said) <= len(pending.options):
            said = pending.options[int(said) - 1]
        res = await self.api.post(
            "/api/chat/answer", json={"session_id": pending.session_id, "answer": said}
        )
        if peer.pending is pending:
            peer.pending = None
        if res.status_code >= 400:
            return False
        peer.answered.add(pending.call_id)
        if res.json().get("resumed"):
            self._reconnect(peer, pending.session_id)
        return True

    def _reconnect(self, peer: _Peer, session_id: str) -> None:
        # A run with no client attached: one an answer resumed, or one lovia
        # started. Whoever hears of it first follows it; nobody twice.
        if peer.follower is not None and not peer.follower.done():
            return
        self._follow(peer, session_id, "/api/chat/reconnect", params={"session_id": session_id})

    async def _new_chat(self, peer: _Peer) -> None:
        self._flush(peer)
        if peer.follower is not None:
            # The old chat's run goes on in lovia; WeChat stops hearing it.
            peer.follower.cancel()
            peer.follower = None
        peer.pending = None
        state = self.store.state
        old = state.chats.get(peer.id)
        # The new chat works where the old one did, as freely: a mode set on
        # the page once holds for every WeChat chat after it.
        settings: dict[str, str] = {}
        if old is not None:
            with suppress(httpx.HTTPError, ValueError):
                res = await self.api.get(f"/api/sessions/{old}")
                if res.status_code < 400:
                    found = res.json()
                    settings = {
                        key: found[key]
                        for key in ("workspace_mode", "workspace_root")
                        if found.get(key)
                    }
        state.chats[peer.id] = uuid.uuid4().hex
        if settings:
            state.carried[peer.id] = settings
        else:
            state.carried.pop(peer.id, None)
        self.store.save()
        await self._say(peer, "已开新对话。")

    async def _stop_run(self, peer: _Peer) -> None:
        session_id = self.store.state.chats.get(peer.id)
        live = peer.pending is not None or (peer.follower is not None and not peer.follower.done())
        if session_id is not None:
            await self.api.post("/api/chat/cancel", params={"session_id": session_id})
        if peer.follower is not None:
            # Whatever the stopped run still says is not for WeChat.
            peer.follower.cancel()
            peer.follower = None
        peer.pending = None
        await self._say(peer, "已停止。" if live else "现在没有在进行的回答。")

    # ------------------------------------------------------------- outbound -

    async def _say(self, peer: _Peer, text: str, *, markdown: bool = False) -> None:
        """Send text to a peer; a failure is logged, never raised."""
        if self.account is None or self._paused():
            return
        token = self.store.state.context_tokens.get(peer.id)
        try:
            for part in split(to_plain(text) if markdown else text):
                await self._link().send_text(peer.id, part, context_token=token)
        except (httpx.HTTPError, ILinkError, ValueError) as exc:
            log.warning("could not send a message: %s", exc)

    async def _typing(self, peer: _Peer, run: _Run) -> None:
        """Show "typing" while the run works, refreshed as WeChat lets it lapse."""
        with suppress(httpx.HTTPError, ILinkError, ValueError):
            await self._ticket(peer)
        shown = False
        while peer.ticket:
            with suppress(httpx.HTTPError, ILinkError, ValueError):
                if not run.waiting:
                    await self._link().send_typing(peer.id, peer.ticket, ilink.TYPING)
                    shown = True
                elif shown:
                    await self._stop_typing(peer)
                    shown = False
            await asyncio.sleep(self.typing_interval)

    async def _stop_typing(self, peer: _Peer) -> None:
        if peer.ticket and self.account is not None and not self._paused():
            await self._link().send_typing(peer.id, peer.ticket, ilink.TYPING_CANCEL)

    async def _ticket(self, peer: _Peer) -> None:
        """The peer's typing ticket: kept a day, asked again sooner after a
        failure, backing off."""
        now = time.monotonic()
        if now < peer.ticket_at or self._paused():
            return
        peer.ticket_at = now + peer.ticket_retry
        peer.ticket_retry = min(peer.ticket_retry * 2, 3600.0)
        token = self.store.state.context_tokens.get(peer.id)
        found = await self._link().get_config(peer.id, token)
        if found.get("ret") == 0:
            peer.ticket = str(found.get("typing_ticket") or "")
            peer.ticket_at, peer.ticket_retry = now + 24 * 3600, 2.0

    # ----------------------------------------------------------- for the tool -

    def peer_of(self, session_id: str | None) -> str | None:
        """The WeChat peer whose chat ``session_id`` is, if any."""
        if session_id is None or self.account is None:
            return None
        for peer, chat in self.store.state.chats.items():
            if chat == session_id:
                return peer
        return None

    async def send_file(self, peer_id: str, name: str, data: bytes, caption: str = "") -> None:
        """Send ``data`` to a peer as an image, a video or a file, by its name."""
        if self._paused():
            raise ILinkError("WeChat asked this bot to pause for now; try again later")
        mime = mimetypes.guess_type(name)[0] or ""
        link = self._link()
        token = self.store.state.context_tokens.get(peer_id)
        item: dict[str, Any]
        if mime.startswith("video/"):
            up = await link.upload(data, to=peer_id, media_type=ilink.MEDIA_VIDEO)
            item = {
                "type": ilink.ITEM_VIDEO,
                "video_item": {"media": up.media(), "video_size": up.cipher_size},
            }
        elif mime.startswith("image/"):
            up = await link.upload(data, to=peer_id, media_type=ilink.MEDIA_IMAGE)
            item = {
                "type": ilink.ITEM_IMAGE,
                "image_item": {"media": up.media(), "mid_size": up.cipher_size},
            }
        else:
            up = await link.upload(data, to=peer_id, media_type=ilink.MEDIA_FILE)
            item = {
                "type": ilink.ITEM_FILE,
                "file_item": {"media": up.media(), "file_name": name, "len": str(up.size)},
            }
        # The caption goes first, as its own message, as the reference client's.
        if caption.strip():
            await link.send_text(peer_id, caption.strip(), context_token=token)
        await link.send_message(peer_id, item, context_token=token)


def _quoted(item: dict[str, Any]) -> str:
    """The message a text replies to, as a line above it."""
    ref = item.get("ref_msg") or {}
    quoted = str(
        ((ref.get("message_item") or {}).get("text_item") or {}).get("text")
        or ref.get("title")
        or ""
    ).strip()
    return f"「引用：{quoted}」\n" if quoted else ""


def _question(arguments: str) -> tuple[str, list[str]]:
    """An ``ask_human`` call as a message, and its choices' labels."""
    try:
        args = json.loads(arguments)
    except ValueError:
        args = {}
    if not isinstance(args, dict):
        args = {}
    lines = [str(args.get("question") or "助手有个问题要问你。")]
    options = [
        str(option.get("label") if isinstance(option, dict) else option)
        for option in args.get("options") or []
    ]
    lines += [f"{n}. {label}" for n, label in enumerate(options, 1)]
    lines.append("回复序号，或直接回答。" if options else "直接回复即可。")
    return "\n".join(lines), options
