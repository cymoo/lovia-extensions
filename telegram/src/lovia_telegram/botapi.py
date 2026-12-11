"""The few Telegram Bot API methods the bridge uses, over httpx.

The token is part of every URL (``/bot<token>/<method>``): it never reaches a
log line. httpx logs each request's URL, so a filter on its loggers rewrites
any token in a record to ``bot<token>``; this module's own errors carry
Telegram's description, never the URL.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import httpx

API_BASE = "https://api.telegram.org"
#: What BotFather hands out: the bot's id, a colon, then the secret.
TOKEN = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")
#: A message's text, after entities are parsed, in UTF-16 code units.
TEXT_LIMIT = 4096
CAPTION_LIMIT = 1024
#: What a bot may download with getFile.
DOWNLOAD_LIMIT = 20 * 1024 * 1024
#: What a bot may upload: a photo, and any other file.
PHOTO_LIMIT = 10 * 1024 * 1024
UPLOAD_LIMIT = 50 * 1024 * 1024
#: Seconds a getUpdates call waits for an update.
POLL_TIMEOUT = 30

_SECRET = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if _SECRET.search(message):
            record.msg, record.args = _SECRET.sub("bot<token>", message), None
        return True


def _redact_http_logs() -> None:
    for name in ("httpx", "httpcore"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, _Redact) for f in logger.filters):
            logger.addFilter(_Redact())


_redact_http_logs()


class BotAPIError(Exception):
    """Telegram answered ``ok: false``, or not in its own shape."""

    def __init__(
        self, method: str, code: int, description: str, retry_after: float | None = None
    ) -> None:
        super().__init__(f"{method}: {code} {description}")
        self.method = method
        self.code = code
        self.description = description
        self.retry_after = retry_after

    @property
    def parse_error(self) -> bool:
        """The HTML did not parse: send it as plain text instead."""
        return self.code == 400 and "parse entities" in self.description

    @property
    def not_modified(self) -> bool:
        return self.code == 400 and "not modified" in self.description

    @property
    def gone(self) -> bool:
        """The message to edit or delete is no longer there."""
        return self.code == 400 and (
            "not found" in self.description or "can't be edited" in self.description
        )


def _form(params: dict[str, Any]) -> dict[str, str]:
    return {
        k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items() if v is not None
    }


class BotAPI:
    #: Seconds per unit of a 429's ``retry_after``; tests shorten it.
    retry_unit = 1.0
    retries = 3
    #: The longest wait a 429 is retried after; longer ones are raised.
    max_wait = 120.0

    def __init__(self, http: httpx.AsyncClient, token: str, base: str = API_BASE) -> None:
        self.http = http
        self._token = token
        self._base = base.rstrip("/")

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        timeout: float = 30.0,
    ) -> Any:
        """One method's ``result``. A 429 is waited out and retried."""
        url = f"{self._base}/bot{self._token}/{method}"
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        attempt = 0
        while True:
            if files:
                res = await self.http.post(url, data=_form(clean), files=files, timeout=timeout)
            else:
                res = await self.http.post(url, json=clean, timeout=timeout)
            try:
                body = res.json()
            except ValueError:
                body = None
            if not isinstance(body, dict):
                raise BotAPIError(method, res.status_code, "the answer is not Telegram's")
            if body.get("ok"):
                return body.get("result")
            extra = body.get("parameters") or {}
            retry_after = extra.get("retry_after") if isinstance(extra, dict) else None
            error = BotAPIError(
                method,
                int(body.get("error_code") or res.status_code),
                str(body.get("description") or ""),
                float(retry_after) if isinstance(retry_after, (int, float)) else None,
            )
            wait = error.retry_after
            if error.code != 429 or wait is None or attempt >= self.retries or wait > self.max_wait:
                raise error
            attempt += 1
            await asyncio.sleep(wait * self.retry_unit)

    # ------------------------------------------------------------ methods -

    async def get_me(self) -> dict[str, Any]:
        return dict(await self.call("getMe"))

    async def get_updates(self, offset: int, timeout: int = POLL_TIMEOUT) -> list[dict[str, Any]]:
        found = await self.call(
            "getUpdates",
            {
                "offset": offset or None,
                "timeout": timeout,
                "allowed_updates": ["message", "callback_query"],
            },
            timeout=timeout + 15,
        )
        return [u for u in found or [] if isinstance(u, dict)]

    async def delete_webhook(self) -> None:
        await self.call("deleteWebhook", {"drop_pending_updates": False})

    async def set_my_commands(self, commands: list[tuple[str, str]]) -> None:
        await self.call(
            "setMyCommands",
            {"commands": [{"command": c, "description": d} for c, d in commands]},
        )

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        html: bool = False,
        markup: dict[str, Any] | None = None,
    ) -> int:
        found = await self.call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML" if html else None,
                "reply_markup": markup,
                "link_preview_options": {"is_disabled": True},
            },
        )
        return int(found["message_id"])

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        html: bool = False,
        markup: dict[str, Any] | None = None,
    ) -> None:
        await self.call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "parse_mode": "HTML" if html else None,
                # Left out, an edit takes the buttons away: what a closed card wants.
                "reply_markup": markup,
                "link_preview_options": {"is_disabled": True},
            },
        )

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        await self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    async def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        await self.call("sendChatAction", {"chat_id": chat_id, "action": action})

    async def answer_callback_query(self, query_id: str, text: str | None = None) -> None:
        await self.call("answerCallbackQuery", {"callback_query_id": query_id, "text": text})

    async def get_file(self, file_id: str) -> dict[str, Any]:
        return dict(await self.call("getFile", {"file_id": file_id}))

    async def download(self, file_path: str, max_bytes: int = DOWNLOAD_LIMIT) -> bytes:
        url = f"{self._base}/file/bot{self._token}/{file_path}"
        async with self.http.stream("GET", url, timeout=120.0) as res:
            if res.status_code >= 400:
                raise BotAPIError("download", res.status_code, "the file could not be fetched")
            data = bytearray()
            async for chunk in res.aiter_bytes():
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise BotAPIError("download", 413, "the file is too large")
        return bytes(data)

    async def send_file(
        self,
        chat_id: int,
        kind: str,
        name: str,
        data: bytes,
        mime: str,
        caption: str = "",
    ) -> int:
        """``kind`` is ``photo`` or ``document``: sendPhoto or sendDocument."""
        method = "sendPhoto" if kind == "photo" else "sendDocument"
        found = await self.call(
            method,
            {"chat_id": chat_id, "caption": caption or None},
            files={kind: (name, data, mime)},
            timeout=300.0,
        )
        return int(found["message_id"])
