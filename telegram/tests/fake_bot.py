"""A fake Telegram Bot API: enough of ``getUpdates``, messages, buttons and
files for the bridge, as an httpx transport. It checks what the real one
would refuse: a bad token, HTML it cannot parse, a message over 4096
characters, an edit that changes nothing."""

from __future__ import annotations

import asyncio
import email
import html
import inspect
import json
import re
import time
from typing import Any

import httpx

TOKEN = "123456789:AAFakeTokenForTestsOnly_abcdefghijk"
OWNER = 1001
STRANGER = 2002

_TAG = re.compile(r"<(/?)([a-z-]+)((?:\s[^>]*)?)>")
_ALLOWED = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "code", "pre", "a",
            "blockquote", "tg-spoiler", "span"}  # fmt: skip


def _visible(text: str) -> str | None:
    """The text Telegram would show for HTML, or None when it would refuse it."""
    stack: list[str] = []
    for match in _TAG.finditer(text):
        closing, name = match.group(1), match.group(2)
        if name not in _ALLOWED:
            return None
        if not closing:
            stack.append(name)
        elif not stack or stack.pop() != name:
            return None
    if stack:
        return None
    bare = _TAG.sub("", text)
    if "<" in bare or ">" in bare or re.search(r"&(?!(amp|lt|gt|quot);)", bare):
        return None
    return html.unescape(bare)


def _utf16(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _fail(code: int, description: str, **parameters: Any) -> httpx.Response:
    body: dict[str, Any] = {"ok": False, "error_code": code, "description": description}
    if parameters:
        body["parameters"] = parameters
    return httpx.Response(code, json=body)


class FakeBot:
    bot_id = 123456789
    username = "lovia_test_bot"

    def __init__(self) -> None:
        self.token = TOKEN
        self.updates: list[dict[str, Any]] = []
        self.next_update = 1
        #: Each getUpdates call's offset, in order.
        self.offsets: list[int] = []
        #: Every method call, in order: ``(method, params, at)``.
        self.log: list[tuple[str, dict[str, Any], float]] = []
        #: The bot's messages by id: ``{chat_id, text, html, markup}``.
        self.messages: dict[int, dict[str, Any]] = {}
        self.next_message = 100
        self.files: dict[str, tuple[str, bytes]] = {}
        self.commands: list[dict[str, str]] | None = None
        self.webhook = False
        #: A 429 for the next call of a method: method → retry_after.
        self.limit: dict[str, int] = {}
        self.reject_html = False
        self.sent_files: list[dict[str, Any]] = []
        self._next_message_from_user = 1

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    # ------------------------------------------------------------- the user -

    def _update(self, **body: Any) -> dict[str, Any]:
        update = {"update_id": self.next_update, **body}
        self.next_update += 1
        self.updates.append(update)
        return update

    def says(
        self,
        text: str | None = None,
        *,
        sender: int = OWNER,
        chat_type: str = "private",
        chat_id: int | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        message: dict[str, Any] = {
            "message_id": self._next_message_from_user,
            "from": {"id": sender, "is_bot": False, "first_name": "Someone"},
            "chat": {"id": chat_id if chat_id is not None else sender, "type": chat_type},
            "date": int(time.time()),
            **extra,
        }
        self._next_message_from_user += 1
        if text is not None:
            message["text"] = text
        return self._update(message=message)

    def put_file(self, data: bytes, path: str) -> str:
        file_id = f"file-{len(self.files) + 1}"
        self.files[file_id] = (path, data)
        return file_id

    def says_photo(self, data: bytes, caption: str | None = None, **extra: Any) -> None:
        big = self.put_file(data, "photos/file_1.jpg")
        small = self.put_file(b"thumbnail", "photos/file_0.jpg")
        sizes = [
            {"file_id": small, "file_unique_id": "s", "width": 90, "height": 90, "file_size": 9},
            {"file_id": big, "file_unique_id": "b", "width": 800, "height": 800,
             "file_size": len(data)},
        ]  # fmt: skip
        if caption is not None:
            extra["caption"] = caption
        self.says(photo=sizes, **extra)

    def says_document(self, data: bytes, name: str, mime: str = "text/csv") -> None:
        file_id = self.put_file(data, f"documents/{name}")
        self.says(
            document={
                "file_id": file_id,
                "file_name": name,
                "mime_type": mime,
                "file_size": len(data),
            }  # fmt: skip
        )

    def says_voice(self, data: bytes) -> None:
        file_id = self.put_file(data, "voice/file_9.oga")
        self.says(voice={"file_id": file_id, "duration": 2, "mime_type": "audio/ogg",
                         "file_size": len(data)})  # fmt: skip

    def taps(self, message_id: int, data: str, sender: int = OWNER) -> None:
        self._update(
            callback_query={
                "id": f"cb-{self.next_update}",
                "from": {"id": sender, "is_bot": False, "first_name": "Someone"},
                "message": {"message_id": message_id, "chat": {"id": sender, "type": "private"}},
                "data": data,
            }
        )

    # ------------------------------------------------------------ reading -

    def calls(self, method: str) -> list[dict[str, Any]]:
        return [params for name, params, _ in self.log if name == method]

    def texts(self, chat_id: int = OWNER) -> list[str]:
        """What the chat shows now, the bot's messages in order."""
        return [m["text"] for _, m in sorted(self.messages.items()) if m["chat_id"] == chat_id]

    def last(self, chat_id: int = OWNER) -> dict[str, Any]:
        return [m for _, m in sorted(self.messages.items()) if m["chat_id"] == chat_id][-1]

    def buttons(self, message: dict[str, Any]) -> list[tuple[str, str]]:
        markup = message.get("markup") or {}
        return [(b["text"], b["callback_data"]) for row in markup.get("inline_keyboard", [])
                for b in row]  # fmt: skip

    # ------------------------------------------------------------ the API -

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/file/bot"):
            token, _, file_path = path[len("/file/bot") :].partition("/")
            if token != self.token:
                return httpx.Response(401)
            for stored, data in self.files.values():
                if stored == file_path:
                    return httpx.Response(200, content=data)
            return httpx.Response(404)
        found = re.fullmatch(r"/bot([^/]+)/(\w+)", path)
        if found is None:
            return httpx.Response(404)
        if found.group(1) != self.token:
            return _fail(401, "Unauthorized")
        method = found.group(2)
        params = self._params(request)
        self.log.append((method, params, asyncio.get_running_loop().time()))
        if (retry := self.limit.pop(method, None)) is not None:
            return _fail(429, f"Too Many Requests: retry after {retry}", retry_after=retry)
        handler = getattr(self, f"_{method}", None)
        if handler is None:
            return _fail(404, "Not Found: method not found")
        result = handler(params)
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, httpx.Response):
            return result
        return httpx.Response(200, json={"ok": True, "result": result})

    def _params(self, request: httpx.Request) -> dict[str, Any]:
        kind = request.headers.get("content-type", "")
        body = request.read()
        if kind.startswith("multipart/"):
            parsed = email.message_from_bytes(f"Content-Type: {kind}\r\n\r\n".encode() + body)
            out: dict[str, Any] = {}
            for part in parsed.get_payload():
                name = part.get_param("name", header="content-disposition")
                if part.get_filename():
                    out[name] = {
                        "filename": part.get_filename(),
                        "data": part.get_payload(decode=True),
                        "mime": part.get_content_type(),
                    }
                else:
                    out[name] = part.get_payload(decode=True).decode()
            return out
        return json.loads(body) if body else {}

    async def _getUpdates(self, params: dict[str, Any]) -> Any:
        offset = int(params.get("offset") or 0)
        self.offsets.append(offset)
        if self.webhook:
            return _fail(409, "Conflict: can't use getUpdates method while webhook is active")
        # Earlier updates are confirmed: Telegram forgets them.
        self.updates = [u for u in self.updates if u["update_id"] >= offset]
        deadline = asyncio.get_running_loop().time() + min(float(params.get("timeout") or 0), 0.3)
        # Polled: tests append updates from plain code, with no event to set.
        while not self.updates and asyncio.get_running_loop().time() < deadline:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        return list(self.updates)

    def _getMe(self, params: dict[str, Any]) -> Any:
        return {"id": self.bot_id, "is_bot": True, "first_name": "Lovia",
                "username": self.username}  # fmt: skip

    def _deleteWebhook(self, params: dict[str, Any]) -> Any:
        self.webhook = False
        return True

    def _setMyCommands(self, params: dict[str, Any]) -> Any:
        self.commands = params["commands"]
        return True

    def _text(self, params: dict[str, Any]) -> str | httpx.Response:
        text = str(params.get("text") or "")
        if params.get("parse_mode") == "HTML":
            shown = None if self.reject_html else _visible(text)
            if shown is None:
                return _fail(400, "Bad Request: can't parse entities: unsupported start tag")
            text = shown
        if not text.strip():
            return _fail(400, "Bad Request: message text is empty")
        if _utf16(text) > 4096:
            return _fail(400, "Bad Request: message is too long")
        return text

    def _sendMessage(self, params: dict[str, Any]) -> Any:
        text = self._text(params)
        if isinstance(text, httpx.Response):
            return text
        message_id = self.next_message
        self.next_message += 1
        self.messages[message_id] = {
            "chat_id": int(params["chat_id"]),
            "text": text,
            "html": params.get("parse_mode") == "HTML",
            "markup": params.get("reply_markup"),
        }
        return {"message_id": message_id, "chat": {"id": params["chat_id"]}, "text": text}

    def _editMessageText(self, params: dict[str, Any]) -> Any:
        message = self.messages.get(int(params["message_id"]))
        if message is None:
            return _fail(400, "Bad Request: message to edit not found")
        text = self._text(params)
        if isinstance(text, httpx.Response):
            return text
        markup = params.get("reply_markup")
        if text == message["text"] and markup == message["markup"]:
            return _fail(400, "Bad Request: message is not modified")
        message.update(text=text, markup=markup, html=params.get("parse_mode") == "HTML")
        return {"message_id": params["message_id"], "text": text}

    def _deleteMessage(self, params: dict[str, Any]) -> Any:
        self.messages.pop(int(params["message_id"]), None)
        return True

    def _sendChatAction(self, params: dict[str, Any]) -> Any:
        return True

    def _answerCallbackQuery(self, params: dict[str, Any]) -> Any:
        return True

    def _getFile(self, params: dict[str, Any]) -> Any:
        stored = self.files.get(params["file_id"])
        if stored is None:
            return _fail(400, "Bad Request: invalid file_id")
        return {"file_id": params["file_id"], "file_unique_id": "u", "file_size": len(stored[1]),
                "file_path": stored[0]}  # fmt: skip

    def _send_file(self, kind: str, params: dict[str, Any]) -> Any:
        upload = params[kind]
        message_id = self.next_message
        self.next_message += 1
        self.sent_files.append({"kind": kind, "caption": params.get("caption"), **upload})
        self.messages[message_id] = {
            "chat_id": int(params["chat_id"]),
            "text": f"[{kind}: {upload['filename']}]",
            "html": False,
            "markup": None,
        }
        return {"message_id": message_id}

    def _sendPhoto(self, params: dict[str, Any]) -> Any:
        return self._send_file("photo", params)

    def _sendDocument(self, params: dict[str, Any]) -> Any:
        return self._send_file("document", params)
