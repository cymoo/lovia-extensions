"""A WeChat backend for tests: the iLink bot API and its media CDN, in
process. It keeps what it was sent, so a test reads the bridge's side of the
protocol off it; its AES is its own, not the bridge's."""

from __future__ import annotations

import asyncio
import base64
import os
from typing import Any

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import FastAPI, Request, Response

OWNER = "owner@im.wechat"
STRANGER = "stranger@im.wechat"
TOKEN = "bot-token-secret"


def aes_encrypt(plain: bytes, key: bytes) -> bytes:
    padder = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return enc.update(padder.update(plain) + padder.finalize()) + enc.finalize()


def aes_decrypt(cipher: bytes, key: bytes) -> bytes:
    dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(dec.update(cipher) + dec.finalize()) + unpadder.finalize()


class FakeILink:
    def __init__(self) -> None:
        self.app = FastAPI()
        #: Every request: ``(method, host, path, query, headers, json body)``.
        self.requests: list[dict[str, Any]] = []
        # -- login --
        self.qrcodes = 0
        #: How many of the first QR codes expire when polled.
        self.expire = 0
        #: The number the phone would show; ``None`` asks for none.
        self.pin: str | None = None
        self.pin_tries: list[str] = []
        self.scanned = False
        self.said_scanned = False
        self.redirect_to: str | None = None
        self.bot_id = "bot-1"
        # -- messages --
        self.inbox: list[dict[str, Any]] = []
        self.arrived = asyncio.Event()
        self.cursors: list[str] = []
        #: Answers ``getupdates`` gives before it works again.
        self.update_errors: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.typing: list[int] = []
        self.notified: list[str] = []
        self.hold = 0.05
        # -- CDN --
        self.uploads: dict[str, dict[str, Any]] = {}
        self.cdn: dict[str, bytes] = {}
        self._routes()

    def transport(self) -> httpx.ASGITransport:
        return httpx.ASGITransport(app=self.app)

    # ------------------------------------------------------------- helpers -

    def scan(self) -> None:
        self.scanned = True

    def says(self, *items: dict[str, Any], sender: str = OWNER, **fields: Any) -> None:
        """A message arrives from ``sender``."""
        seq = len(self.inbox) + 1
        self.inbox.append(
            {
                "seq": seq,
                "message_id": 7000000000000000000 + seq,
                "from_user_id": sender,
                "to_user_id": self.bot_id,
                "message_type": 1,
                "message_state": 2,
                "item_list": list(items),
                "context_token": f"ctx-{seq}",
                **fields,
            }
        )
        self.arrived.set()

    def says_text(self, text: str, **kw: Any) -> None:
        self.says({"type": 1, "text_item": {"text": text}}, **kw)

    def put_media(self, plain: bytes, *, key: bytes | None = None) -> tuple[str, bytes]:
        """Store ``plain`` on the CDN, encrypted; its download param and key."""
        key = key or os.urandom(16)
        param = f"dl-{len(self.cdn) + 1}"
        self.cdn[param] = aes_encrypt(plain, key)
        return param, key

    def texts(self, to: str = OWNER) -> list[str]:
        return [
            item["text_item"]["text"]
            for message in self.sent
            if message["to_user_id"] == to
            for item in message["item_list"]
            if item["type"] == 1
        ]

    def calls(self, path: str) -> list[dict[str, Any]]:
        return [r for r in self.requests if r["path"].endswith(path)]

    # -------------------------------------------------------------- routes -

    def _routes(self) -> None:
        app = self.app

        @app.middleware("http")
        async def record(request: Request, call_next: Any) -> Response:
            body = await request.body()
            json_body = None
            if request.headers.get("content-type") == "application/json" and body:
                json_body = await request.json()
            self.requests.append(
                {
                    "method": request.method,
                    "host": request.url.hostname,
                    "path": request.url.path,
                    "query": dict(request.query_params),
                    "headers": dict(request.headers),
                    "json": json_body,
                }
            )
            return await call_next(request)

        def authorised(request: Request) -> bool:
            return request.headers.get("authorization") == f"Bearer {TOKEN}"

        @app.post("/ilink/bot/get_bot_qrcode")
        async def get_bot_qrcode() -> dict[str, Any]:
            self.qrcodes += 1
            self.scanned = self.said_scanned = False
            return {
                "qrcode": f"qr-{self.qrcodes}",
                "qrcode_img_content": f"https://liteapp.weixin.qq.com/q/{self.qrcodes}",
            }

        @app.get("/ilink/bot/get_qrcode_status")
        async def get_qrcode_status(qrcode: str, verify_code: str | None = None) -> dict[str, Any]:
            number = int(qrcode.split("-")[1])
            if number != self.qrcodes:
                return {"status": "expired"}
            if number <= self.expire:
                return {"status": "expired"}
            if not self.scanned:
                await asyncio.sleep(self.hold)
                return {"status": "wait"}
            if self.redirect_to:
                host, self.redirect_to = self.redirect_to, None
                return {"status": "scaned_but_redirect", "redirect_host": host}
            if self.pin is not None:
                if verify_code is None:
                    return {"status": "need_verifycode"}
                self.pin_tries.append(verify_code)
                if verify_code != self.pin:
                    return {"status": "need_verifycode"}
                self.pin = None
                return {"status": "scaned"}
            if not self.said_scanned:
                self.said_scanned = True
                return {"status": "scaned"}
            return {
                "status": "confirmed",
                "bot_token": TOKEN,
                "ilink_bot_id": self.bot_id,
                "baseurl": "https://bot.example.test",
                "ilink_user_id": OWNER,
            }

        @app.post("/ilink/bot/getupdates")
        async def getupdates(request: Request) -> dict[str, Any]:
            if not authorised(request):
                return {"ret": -1, "errmsg": "bad token"}
            cursor = (await request.json()).get("get_updates_buf", "")
            self.cursors.append(cursor)
            if self.update_errors:
                return self.update_errors.pop(0)
            seen = int(cursor or 0)
            if len(self.inbox) <= seen:
                self.arrived.clear()
                try:
                    await asyncio.wait_for(self.arrived.wait(), self.hold)
                except asyncio.TimeoutError:
                    pass
            return {
                "ret": 0,
                "msgs": self.inbox[seen:],
                "get_updates_buf": str(len(self.inbox)),
                "longpolling_timeout_ms": 35000,
            }

        @app.post("/ilink/bot/sendmessage")
        async def sendmessage(request: Request) -> dict[str, Any]:
            if not authorised(request):
                return {"ret": -1, "errmsg": "bad token"}
            self.sent.append((await request.json())["msg"])
            return {"ret": 0, "errmsg": ""}

        @app.post("/ilink/bot/getconfig")
        async def getconfig() -> dict[str, Any]:
            return {"ret": 0, "typing_ticket": base64.b64encode(b"ticket").decode()}

        @app.post("/ilink/bot/sendtyping")
        async def sendtyping(request: Request) -> dict[str, Any]:
            self.typing.append((await request.json())["status"])
            return {"ret": 0}

        @app.post("/ilink/bot/msg/notifystart")
        async def notifystart() -> dict[str, Any]:
            self.notified.append("start")
            return {"ret": 0, "errmsg": ""}

        @app.post("/ilink/bot/msg/notifystop")
        async def notifystop() -> dict[str, Any]:
            self.notified.append("stop")
            return {"ret": 0, "errmsg": ""}

        @app.post("/ilink/bot/getuploadurl")
        async def getuploadurl(request: Request) -> dict[str, Any]:
            body = await request.json()
            self.uploads[body["filekey"]] = body
            return {"upload_param": f"up-{body['filekey']}"}

        @app.post("/c2c/upload")
        async def upload(request: Request, encrypted_query_param: str, filekey: str) -> Response:
            asked = self.uploads.get(filekey)
            cipher = await request.body()
            if (
                asked is None
                or encrypted_query_param != f"up-{filekey}"
                or request.headers.get("content-type") != "application/octet-stream"
                or len(cipher) != asked["filesize"]
            ):
                return Response(status_code=400, headers={"x-error-message": "bad upload"})
            param = f"dl-up-{filekey}"
            self.cdn[param] = cipher
            return Response(status_code=200, headers={"x-encrypted-param": param})

        @app.get("/c2c/download")
        async def download(encrypted_query_param: str) -> Response:
            data = self.cdn.get(encrypted_query_param)
            if data is None:
                return Response(status_code=404)
            return Response(content=data, media_type="application/octet-stream")
