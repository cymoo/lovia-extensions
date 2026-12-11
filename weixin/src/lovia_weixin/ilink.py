"""The iLink bot API: what WeChat's ClawBot plugin speaks.

A port of the client side of Tencent's ``openclaw-weixin`` (MIT), protocol
3.0.0: the request headers and ``base_info``, QR login, ``getupdates``,
``sendmessage``, typing, and the CDN's AES-128-ECB media. One :class:`ILink`
is one bot account's view of it; nothing here keeps state between calls.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from . import __version__

log = logging.getLogger("lovia_weixin")

API_BASE_URL = "https://ilinkai.weixin.qq.com"
CDN_BASE_URL = "https://novac2c.cdn.weixin.qq.com/c2c"

#: The openclaw-weixin version this client was ported from. The backend reads
#: the first three numbers of ``channel_version`` as the protocol version and
#: takes the rest as the host's own.
PROTOCOL_VERSION = "3.0.0"
CHANNEL_VERSION = f"{PROTOCOL_VERSION}/lovia-weixin-{__version__}"
BOT_AGENT = f"lovia-weixin/{__version__}"
APP_ID = "bot"
BOT_TYPE = "3"

LONG_POLL_TIMEOUT = 35.0
API_TIMEOUT = 15.0
CONFIG_TIMEOUT = 10.0
MEDIA_TIMEOUT = 120.0
#: The largest inbound media the reference client keeps.
MEDIA_MAX_BYTES = 100 * 1024 * 1024
UPLOAD_ATTEMPTS = 3

#: ``ret`` / ``errcode`` of a bot session the server wants left alone a while.
SESSION_PAUSED = -14

ITEM_TEXT, ITEM_IMAGE, ITEM_VOICE, ITEM_FILE, ITEM_VIDEO = 1, 2, 3, 4, 5
MEDIA_IMAGE, MEDIA_VIDEO, MEDIA_FILE = 1, 2, 3
MESSAGE_USER, MESSAGE_BOT = 1, 2
STATE_FINISH = 2
TYPING, TYPING_CANCEL = 1, 2


class ILinkError(Exception):
    """A request the server answered, but refused."""


def client_version(version: str = PROTOCOL_VERSION) -> int:
    """``iLink-App-ClientVersion``: ``major.minor.patch`` as ``0x00MMNNPP``."""
    parts = [int(m.group()) if (m := re.match(r"\d+", p)) else 0 for p in version.split(".")]
    major, minor, patch = (parts + [0, 0, 0])[:3]
    return ((major & 0xFF) << 16) | ((minor & 0xFF) << 8) | (patch & 0xFF)


def base_info() -> dict[str, str]:
    return {"channel_version": CHANNEL_VERSION, "bot_agent": BOT_AGENT}


def _app_headers() -> dict[str, str]:
    return {
        "iLink-App-Id": APP_ID,
        "iLink-App-ClientVersion": str(client_version()),
    }


def _post_headers(token: str | None) -> dict[str, str]:
    uin = str(int.from_bytes(os.urandom(4), "big"))
    headers = {
        "Content-Type": "application/json",
        "AuthorizationType": "ilink_bot_token",
        "X-WECHAT-UIN": base64.b64encode(uin.encode()).decode(),
        **_app_headers(),
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def client_id() -> str:
    """A message's ``client_id``, shaped as the reference client's."""
    return f"lovia-weixin:{int(time.time() * 1000)}-{secrets.token_hex(4)}"


# ---------------------------------------------------------------- AES-ECB -


def encrypt(plain: bytes, key: bytes) -> bytes:
    padder = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()  # noqa: S305 - the CDN's own scheme
    return enc.update(padder.update(plain) + padder.finalize()) + enc.finalize()


def decrypt(cipher: bytes, key: bytes) -> bytes:
    dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()  # noqa: S305 - the CDN's own scheme
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(dec.update(cipher) + dec.finalize()) + unpadder.finalize()


def padded_size(size: int) -> int:
    """The ciphertext's size: PKCS#7 always pads, to the next 16 bytes."""
    return (size // 16 + 1) * 16


def parse_aes_key(aes_key: str) -> bytes:
    """``CDNMedia.aes_key`` as 16 raw bytes: it is base64 of either the key
    itself or of its 32 hex characters."""
    decoded = base64.b64decode(aes_key)
    if len(decoded) == 16:
        return decoded
    if len(decoded) == 32 and re.fullmatch(rb"[0-9a-fA-F]{32}", decoded):
        return bytes.fromhex(decoded.decode())
    raise ILinkError(f"aes_key decodes to {len(decoded)} bytes, not a key")


@dataclass(frozen=True)
class Uploaded:
    """A file on the CDN, as a message item refers to it."""

    download_param: str
    aes_key_hex: str
    size: int
    cipher_size: int

    def media(self) -> dict[str, Any]:
        return {
            "encrypt_query_param": self.download_param,
            # The reference client sends base64 of the hex text, not of the key.
            "aes_key": base64.b64encode(self.aes_key_hex.encode()).decode(),
            "encrypt_type": 1,
        }


# ------------------------------------------------------------------ client -


class ILink:
    """One bot account's calls. ``token`` is empty until a login confirms."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        base_url: str = API_BASE_URL,
        token: str = "",
        cdn_base_url: str = CDN_BASE_URL,
    ) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.cdn_base_url = cdn_base_url.rstrip("/")

    async def _post(
        self,
        endpoint: str,
        body: dict[str, Any],
        *,
        timeout: float,
        base_url: str | None = None,
        bare: bool = False,
    ) -> dict[str, Any]:
        """POST JSON; ``bare`` leaves ``base_info`` out (the QR request)."""
        payload = {k: v for k, v in body.items() if v is not None}
        if not bare:
            payload["base_info"] = base_info()
        res = await self.http.post(
            f"{(base_url or self.base_url).rstrip('/')}/{endpoint}",
            content=json.dumps(payload, ensure_ascii=False).encode(),
            headers=_post_headers(None if bare else self.token),
            timeout=timeout,
        )
        if res.status_code >= 400:
            raise ILinkError(f"{endpoint}: HTTP {res.status_code}")
        if not res.content.strip():
            raise ILinkError(f"{endpoint}: empty response")
        found = res.json()
        return found if isinstance(found, dict) else {}

    # ---- login ----

    async def get_bot_qrcode(self, local_tokens: list[str]) -> dict[str, Any]:
        """A binding QR code: ``qrcode`` (polled) and ``qrcode_img_content``
        (the text the QR picture encodes). Always asked of the fixed host."""
        return await self._post(
            f"ilink/bot/get_bot_qrcode?bot_type={BOT_TYPE}",
            {"local_token_list": local_tokens},
            timeout=API_TIMEOUT,
            base_url=API_BASE_URL,
            bare=True,
        )

    async def get_qrcode_status(
        self, qrcode: str, *, base_url: str, verify_code: str | None = None
    ) -> dict[str, Any]:
        """One long poll of a binding; any failure reads as ``wait``."""
        url = f"{base_url.rstrip('/')}/ilink/bot/get_qrcode_status?qrcode={quote(qrcode, safe='')}"
        if verify_code:
            url += f"&verify_code={quote(verify_code, safe='')}"
        try:
            res = await self.http.get(url, headers=_app_headers(), timeout=LONG_POLL_TIMEOUT)
            if res.status_code >= 400:
                raise ILinkError(f"HTTP {res.status_code}")
            found = res.json()
        except (httpx.HTTPError, ILinkError, ValueError) as exc:
            log.debug("qr status poll failed, waiting on: %s", type(exc).__name__)
            return {"status": "wait"}
        return found if isinstance(found, dict) else {"status": "wait"}

    # ---- bot API ----

    async def get_updates(
        self, cursor: str, *, timeout: float = LONG_POLL_TIMEOUT
    ) -> dict[str, Any]:
        """Long-poll for messages. A client-side timeout is an empty answer."""
        try:
            return await self._post(
                "ilink/bot/getupdates", {"get_updates_buf": cursor}, timeout=timeout
            )
        except httpx.TimeoutException:
            return {"ret": 0, "msgs": [], "get_updates_buf": cursor}

    async def send_message(
        self, to: str, item: dict[str, Any], *, context_token: str | None
    ) -> dict[str, Any]:
        """Send one item; the reference client never puts two in a message."""
        found = await self._post(
            "ilink/bot/sendmessage",
            {
                "msg": {
                    "from_user_id": "",
                    "to_user_id": to,
                    "client_id": client_id(),
                    "message_type": MESSAGE_BOT,
                    "message_state": STATE_FINISH,
                    "item_list": [item],
                    **({"context_token": context_token} if context_token else {}),
                }
            },
            timeout=API_TIMEOUT,
        )
        if found.get("ret"):
            raise ILinkError(f"sendmessage: ret={found['ret']} {found.get('errmsg') or ''}".strip())
        return found

    async def send_text(self, to: str, text: str, *, context_token: str | None) -> None:
        item = {"type": ITEM_TEXT, "text_item": {"text": text}}
        await self.send_message(to, item, context_token=context_token)

    async def get_config(self, user_id: str, context_token: str | None) -> dict[str, Any]:
        return await self._post(
            "ilink/bot/getconfig",
            {"ilink_user_id": user_id, "context_token": context_token},
            timeout=CONFIG_TIMEOUT,
        )

    async def send_typing(self, user_id: str, ticket: str, status: int) -> None:
        await self._post(
            "ilink/bot/sendtyping",
            {"ilink_user_id": user_id, "typing_ticket": ticket, "status": status},
            timeout=CONFIG_TIMEOUT,
        )

    async def notify_start(self) -> dict[str, Any]:
        return await self._post("ilink/bot/msg/notifystart", {}, timeout=CONFIG_TIMEOUT)

    async def notify_stop(self) -> dict[str, Any]:
        return await self._post("ilink/bot/msg/notifystop", {}, timeout=CONFIG_TIMEOUT)

    # ---- CDN ----

    async def upload(self, data: bytes, *, to: str, media_type: int) -> Uploaded:
        """Encrypt ``data``, put it on the CDN, and say how to refer to it."""
        key = os.urandom(16)
        filekey = secrets.token_hex(16)
        cipher_size = padded_size(len(data))
        found = await self._post(
            "ilink/bot/getuploadurl",
            {
                "filekey": filekey,
                "media_type": media_type,
                "to_user_id": to,
                "rawsize": len(data),
                "rawfilemd5": hashlib.md5(data).hexdigest(),  # noqa: S324 - the API's checksum
                "filesize": cipher_size,
                "no_need_thumb": True,
                "aeskey": key.hex(),
            },
            timeout=API_TIMEOUT,
        )
        url = str(found.get("upload_full_url") or "").strip()
        if not url:
            param = found.get("upload_param")
            if not param:
                raise ILinkError("getuploadurl: no upload URL")
            url = (
                f"{self.cdn_base_url}/upload?encrypted_query_param="
                f"{quote(str(param), safe='')}&filekey={quote(filekey, safe='')}"
            )
        cipher = encrypt(data, key)
        problem: Exception = ILinkError("CDN upload failed")
        for _ in range(UPLOAD_ATTEMPTS):
            try:
                res = await self.http.post(
                    url,
                    content=cipher,
                    headers={"Content-Type": "application/octet-stream"},
                    timeout=MEDIA_TIMEOUT,
                )
            except httpx.HTTPError as exc:
                problem = ILinkError(f"CDN upload: {type(exc).__name__}")
                continue
            if 400 <= res.status_code < 500:
                said = res.headers.get("x-error-message") or f"HTTP {res.status_code}"
                raise ILinkError(f"CDN upload refused: {said}")
            param = res.headers.get("x-encrypted-param")
            if res.status_code == 200 and param:
                return Uploaded(param, key.hex(), len(data), cipher_size)
            problem = ILinkError(
                f"CDN upload: HTTP {res.status_code}"
                if res.status_code != 200
                else "CDN upload: no x-encrypted-param in the answer"
            )
        raise problem

    async def download(self, media: dict[str, Any], *, key: bytes | None) -> bytes:
        """A CDN file's bytes, decrypted with ``key`` (``None``: sent plain)."""
        url = str(media.get("full_url") or "")
        if not url:
            param = str(media.get("encrypt_query_param") or "")
            if not param:
                raise ILinkError("media has no download address")
            url = f"{self.cdn_base_url}/download?encrypted_query_param={quote(param, safe='')}"
        chunks: list[bytes] = []
        size = 0
        async with self.http.stream("GET", url, timeout=MEDIA_TIMEOUT) as res:
            if res.status_code >= 400:
                raise ILinkError(f"CDN download: HTTP {res.status_code}")
            async for chunk in res.aiter_bytes():
                size += len(chunk)
                if size > MEDIA_MAX_BYTES:
                    raise ILinkError("media is over 100 MB")
                chunks.append(chunk)
        data = b"".join(chunks)
        return decrypt(data, key) if key is not None else data


def media_key(item: dict[str, Any], kind: str) -> tuple[dict[str, Any], bytes | None]:
    """The CDN reference of an inbound ``kind`` item and its key. An image's
    own hex ``aeskey`` wins over ``media.aes_key``, and an image with neither
    was sent plain; any other kind without a key is refused."""
    body = item.get(f"{kind}_item") or {}
    media = body.get("media") or {}
    if not (media.get("encrypt_query_param") or media.get("full_url")):
        raise ILinkError(f"{kind} has no download address")
    if kind == "image" and body.get("aeskey"):
        return media, bytes.fromhex(str(body["aeskey"]))
    if media.get("aes_key"):
        return media, parse_aes_key(str(media["aes_key"]))
    if kind == "image":
        return media, None
    raise ILinkError(f"{kind} has no key")
