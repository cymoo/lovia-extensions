"""WeChat's side of the bridge: one WeChat account on one side,
:class:`lovia.web.bridge.Bridge` on the other.

It logs the account in with a QR code, long-polls its messages, turns each
of the owner's into text and files for lovia's bridge, and draws what comes
back as plain WeChat text. Which chat a message goes to, following the run,
``/new``, ``/stop``, approvals and questions are lovia's bridge's.

All state lives on one :class:`WeChat`, which the extension's routes,
lifespan and tool share.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import time
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import segno
from lovia.web.bridge import Ask, Bridge, File, Notice, Text, Typing

from . import ilink
from .ilink import ILink, ILinkError
from .store import Account, Store
from .text import split, to_plain

log = logging.getLogger("lovia_weixin")

QR_REFRESHES = 3
HELP = "可以发的指令：\n/new 开新对话\n/stop 停止回答\n/help 看这份说明"
UNHEARD = "这条语音没能转成文字，请发文字。"

#: lovia's bridge's notices, in this extension's words; ``{}`` is the detail.
NOTICES = {
    "new_chat": "已开新对话。",
    "stopped": "已停止。",
    "idle": "现在没有在进行的回答。",
    "empty": "这条消息里没有能读的内容。",
    "error": "出错了：{}",
    "file_unread": "没能从微信取到这个文件：{}",
    "file_too_large": "文件太大：{}",
    "file_unsupported": "这种文件收不了：{}",
    "file_failed": "没存下来：{}",
}

_MEDIA = {ilink.ITEM_IMAGE: "image", ilink.ITEM_FILE: "file", ilink.ITEM_VIDEO: "video"}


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
class _Peer:
    id: str
    #: Images still inside their quiet window.
    open: list[dict[str, Any]] = field(default_factory=list)
    timer: asyncio.TimerHandle | None = None
    ticket: str = ""
    ticket_at: float = 0.0  # when to ask for the typing ticket again
    ticket_retry: float = 2.0


@dataclass(frozen=True)
class _Upload:
    """A file the assistant sends, through :meth:`Bridge.post`."""

    name: str
    data: bytes
    caption: str


def qr_data_url(content: str) -> str:
    """``qrcode_img_content`` is the text a QR code holds, not a picture."""
    return str(segno.make(content, error="m").svg_data_uri(scale=6, border=2))


def _command(message: dict[str, Any]) -> str | None:
    """``/new``, ``/stop`` or ``/help``, when the message is one."""
    items = message.get("item_list") or []
    if len(items) != 1 or items[0].get("type") != ilink.ITEM_TEXT:
        return None
    words = str((items[0].get("text_item") or {}).get("text") or "").split()
    command = words[0].lower() if words else ""
    return command if command in ("/new", "/stop", "/help") else None


def _is_images(message: dict[str, Any]) -> bool:
    items = message.get("item_list") or []
    return bool(items) and all(i.get("type") == ilink.ITEM_IMAGE for i in items)


def _quoted(item: dict[str, Any]) -> str:
    """The message a text replies to, as a line above it."""
    ref = item.get("ref_msg") or {}
    quoted = str(
        ((ref.get("message_item") or {}).get("text_item") or {}).get("text")
        or ref.get("title")
        or ""
    ).strip()
    return f"「引用：{quoted}」\n" if quoted else ""


def _drawn(ask: Ask) -> str:
    """An open request as WeChat text: :attr:`Ask.text`, in Chinese."""
    if ask.kind == "approval":
        lines = [f"需要你同意：{ask.title}", ask.detail, ask.reason, "回复 1 同意，2 拒绝"]
    else:
        question = ask.title or "助手有个问题要问你。"
        lines = [question, *(f"{n}. {o}" for n, o in enumerate(ask.options, 1))]
        lines.append("回复序号，或直接回答。" if ask.options else "直接回复即可。")
    return "\n".join(line for line in lines if line)


def _notice(notice: Notice) -> str:
    words = NOTICES.get(notice.code)
    if words is None:
        return notice.text
    return words.format(notice.detail) if notice.detail else words.replace("：{}", "。")


class WeChat:
    # Timings, in seconds; tests shorten them.
    batch_window = 3.0
    qr_poll_gap = 1.0
    login_timeout = 480.0
    retry_delay = 2.0
    backoff_delay = 30.0
    pause_seconds = 3600.0

    def __init__(self, data: Path, api: httpx.AsyncClient) -> None:
        self.store = Store(data)
        # No buttons, and only answers: a typed number answers a request.
        self.bridge = Bridge(api, data, self._send, interim=False, typed=True)
        self.account: Account | None = self.store.account()
        self.http: httpx.AsyncClient | None = None
        self._login: _Login | None = None
        self._error: str | None = None
        self._poller: asyncio.Task[None] | None = None
        self._peers: dict[str, _Peer] = {}
        self._tasks: set[asyncio.Task[Any]] = set()

    # ------------------------------------------------------------ lifecycle -

    @asynccontextmanager
    async def lifespan(self, app: Any) -> AsyncIterator[None]:
        self.http = new_http_client()
        try:
            async with self.bridge:
                if self.account is not None:
                    self._start_poller()
                try:
                    yield
                finally:
                    await self._stop_login()
                    await self._stop_poller()
                    for task in list(self._tasks):
                        task.cancel()
                    await asyncio.gather(*self._tasks, return_exceptions=True)
                    self._drop_peers()
        finally:
            await self.http.aclose()
            self.http = None

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _drop_peers(self) -> None:
        for peer in self._peers.values():
            if peer.timer is not None:
                peer.timer.cancel()
        self._peers.clear()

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
            if session_id := self.bridge.chat_of(self.account.owner):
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
            # Another bot's cursor, tokens and chats mean nothing to this one.
            self.store.forget()
            await self.bridge.forget()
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
        self._drop_peers()
        await self.bridge.forget()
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
        down = False  # an outage is logged once, when it starts and when it ends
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
                detail = f"ret={ret} errcode={errcode} {found.get('errmsg') or ''}".rstrip()
                if down:
                    log.debug("getupdates failed: %s", detail)
                else:
                    log.warning("getupdates failed, retrying until it works: %s", detail)
                    down = True
                if failures >= 3:
                    failures = 0
                    await asyncio.sleep(self.backoff_delay)
                else:
                    await asyncio.sleep(self.retry_delay)
                continue
            if down:
                log.warning("getupdates works again")
                down = False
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
        return peer

    def _receive(self, message: dict[str, Any]) -> None:
        """Sort one update: who sent it, and when it goes to lovia."""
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
        if command := _command(message):
            self._flush(peer)
            if command == "/help":
                self._say(peer.id, HELP)
            else:
                self.bridge.receive(peer.id, command)
            return
        peer.open.append(message)
        self._flush(peer)

    def _flush(self, peer: _Peer) -> None:
        """Give lovia what the peer sent, as one message."""
        if peer.timer is not None:
            peer.timer.cancel()
            peer.timer = None
        batch, peer.open = peer.open, []
        texts: list[str] = []
        files: list[File] = []
        for message in batch:
            for item in message.get("item_list") or []:
                kind = item.get("type")
                if kind == ilink.ITEM_TEXT:
                    if said := str((item.get("text_item") or {}).get("text") or ""):
                        texts.append(_quoted(item) + said)
                elif kind == ilink.ITEM_VOICE:
                    # WeChat's voice is SILK, which no transcriber reads: its
                    # own transcript, or nothing.
                    if said := str((item.get("voice_item") or {}).get("text") or ""):
                        texts.append(said)
                    else:
                        self._say(peer.id, UNHEARD)
                elif kind in _MEDIA:
                    files.append(self._file(item, _MEDIA[kind]))
        said = "\n".join(texts).strip()
        if said or files:
            self.bridge.receive(peer.id, said, files)

    def _file(self, item: dict[str, Any], kind: str) -> File:
        # WeChat does not say an image's type: with no extension, lovia's
        # bridge names it from its bytes.
        name = {"image": "image", "video": "video.mp4"}.get(kind) or str(
            (item.get("file_item") or {}).get("file_name") or "file.bin"
        )

        async def read() -> bytes:
            media, key = ilink.media_key(item, kind)
            return await self._link().download(media, key=key)

        return File(name, read)

    # ------------------------------------------------------------- outbound -

    def _say(self, peer_id: str, words: str) -> None:
        """Words of the extension's own, in order with the chat's."""

        async def post() -> None:
            try:
                await self.bridge.post(peer_id, words)
            except Exception as exc:
                log.warning("could not send a message: %s", type(exc).__name__)

        self._spawn(post())

    async def _send(self, peer_id: str, out: object) -> None:
        """What lovia's bridge sends the peer, drawn for WeChat."""
        if isinstance(out, Typing):
            with suppress(httpx.HTTPError, ILinkError, ValueError):
                await self._typing(self._peer(peer_id), out.on)
            return
        if isinstance(out, _Upload):
            return await self._upload(peer_id, out)
        if self.account is None or self._paused():
            return
        if isinstance(out, Text):
            words = to_plain(out.text) if out.markdown else out.text
        elif isinstance(out, Ask) and out.outcome is None:
            words = _drawn(out)
        elif isinstance(out, Notice):
            words = _notice(out)
        elif isinstance(out, str):
            words = out
        else:
            return  # a closed request: WeChat has no card to update
        token = self.store.state.context_tokens.get(peer_id)
        for part in split(words):
            await self._link().send_text(peer_id, part, context_token=token)

    async def _typing(self, peer: _Peer, on: bool) -> None:
        if self.account is None or self._paused():
            return
        if on:
            await self._ticket(peer)
        if peer.ticket:
            status = ilink.TYPING if on else ilink.TYPING_CANCEL
            await self._link().send_typing(peer.id, peer.ticket, status)

    async def _ticket(self, peer: _Peer) -> None:
        """The peer's typing ticket: kept a day, asked again sooner after a
        failure, backing off."""
        now = time.monotonic()
        if now < peer.ticket_at:
            return
        peer.ticket_at = now + peer.ticket_retry
        peer.ticket_retry = min(peer.ticket_retry * 2, 3600.0)
        token = self.store.state.context_tokens.get(peer.id)
        found = await self._link().get_config(peer.id, token)
        if found.get("ret") == 0:
            peer.ticket = str(found.get("typing_ticket") or "")
            peer.ticket_at, peer.ticket_retry = now + 24 * 3600, 2.0

    async def send_file(self, peer_id: str, name: str, data: bytes, caption: str = "") -> None:
        """Send ``data`` to a peer as an image, a video or a file, by its
        name, after what the peer was told before it."""
        await self.bridge.post(peer_id, _Upload(name, data, caption))

    async def _upload(self, peer_id: str, out: _Upload) -> None:
        if self._paused():
            raise ILinkError("WeChat asked this bot to pause for now; try again later")
        mime = mimetypes.guess_type(out.name)[0] or ""
        link = self._link()
        token = self.store.state.context_tokens.get(peer_id)
        item: dict[str, Any]
        if mime.startswith("video/"):
            up = await link.upload(out.data, to=peer_id, media_type=ilink.MEDIA_VIDEO)
            item = {
                "type": ilink.ITEM_VIDEO,
                "video_item": {"media": up.media(), "video_size": up.cipher_size},
            }
        elif mime.startswith("image/"):
            up = await link.upload(out.data, to=peer_id, media_type=ilink.MEDIA_IMAGE)
            item = {
                "type": ilink.ITEM_IMAGE,
                "image_item": {"media": up.media(), "mid_size": up.cipher_size},
            }
        else:
            up = await link.upload(out.data, to=peer_id, media_type=ilink.MEDIA_FILE)
            item = {
                "type": ilink.ITEM_FILE,
                "file_item": {"media": up.media(), "file_name": out.name, "len": str(up.size)},
            }
        # The caption goes first, as its own message, as the reference client's.
        if out.caption.strip():
            await link.send_text(peer_id, out.caption.strip(), context_token=token)
        await link.send_message(peer_id, item, context_token=token)
