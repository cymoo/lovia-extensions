from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from lovia import Usage
from lovia.exceptions import ContextOverflowError, ProviderError
from lovia.testing import call, text


class Overflow:
    """A scripted turn the provider refuses: the request is over its window."""


class Busy:
    """A scripted turn the provider fails once, to be tried again."""


def _reported(made: Any, inp: int, out: int, read: int, write: int, took: float, why: str) -> Any:
    usage = Usage(
        input_tokens=inp, output_tokens=out, cache_read_tokens=read, cache_write_tokens=write
    )
    made = dataclasses.replace(made, usage=usage, finish_reason=why)
    made.took = took
    return made


class Turn:
    """Scripted turns with the usage a provider would report, answered after
    ``took`` seconds."""

    overflow = Overflow
    busy = Busy

    @staticmethod
    def said(
        words: str,
        inp: int = 1,
        out: int = 1,
        read: int = 0,
        write: int = 0,
        took: float = 0,
        finish: str = "stop",
    ) -> Any:
        return _reported(text(words), inp, out, read, write, took, finish)

    @staticmethod
    def called(
        name: str,
        args: dict[str, Any],
        inp: int = 1,
        out: int = 1,
        read: int = 0,
        write: int = 0,
        took: float = 0,
    ) -> Any:
        return _reported(call(name, args), inp, out, read, write, took, "tool_calls")


@pytest.fixture
def turn(script: Any) -> type[Turn]:
    """``turn.said(...)`` and ``turn.called(...)``; ``turn.overflow()``: a
    call the provider refuses as over its window; ``turn.busy()``: one it
    fails for the run to retry."""
    stream = script.model.stream

    async def refusing(entries: Any, **kwargs: Any) -> Any:
        if script and isinstance(script[0], Overflow | Busy):
            script.model.entries.append(list(entries))
            if isinstance(script.pop(0), Overflow):
                raise ContextOverflowError("prompt is too long")
            raise ProviderError("Overloaded", status_code=529, retryable=True, retry_after=0.05)
        if script and getattr(script[0], "took", 0):
            await asyncio.sleep(script[0].took)
        async for delta in stream(entries, **kwargs):
            yield delta

    script.model.stream = refusing
    return Turn


class Inspected:
    """The extension on a running ``lovia web``, as a test drives it."""

    def __init__(self, served: Any) -> None:
        self.served = served
        self.client = served.client

    async def chat(self, message: str, session_id: str | None = None) -> str:
        body: dict[str, Any] = {"message": message}
        if session_id:
            body["session_id"] = session_id
        res = await self.client.post("/api/chat", json=body)
        assert res.status_code == 200, res.text
        return str(res.json()["session_id"])

    async def approving(self, message: str, session_id: str | None = None) -> str:
        """Send ``message`` and approve the call that asks; the chat, once
        its run has ended."""
        body: dict[str, Any] = {"message": message}
        if session_id:
            body["session_id"] = session_id
        session = call_id = None
        async with self.client.stream("POST", "/api/chat/stream", json=body) as run:
            async for line in run.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = json.loads(line[5:])
                session = data.get("session_id", session)
                if "expires_at" in data and call_id is None:  # approval_required
                    call_id = data["id"]
                    res = await self.client.post(
                        "/api/chat/approve",
                        json={"session_id": session, "call_id": call_id, "decision": "approve"},
                    )
                    assert res.status_code == 200, res.text
        assert session is not None and call_id is not None
        return str(session)

    async def messages(self, session_id: str) -> list[dict[str, Any]]:
        res = await self.client.get(f"/api/sessions/{session_id}")
        assert res.status_code == 200, res.text
        return list(res.json()["entries"])

    async def listing(self, session_id: str, **entry: Any) -> dict[str, Any]:
        res = await self.client.get(f"/ext/inspector/chats/{session_id}", params=entry)
        assert res.status_code == 200, res.text
        return dict(res.json())

    async def calls(self, session_id: str) -> list[dict[str, Any]]:
        found = await self.listing(session_id)
        return [i for g in found["groups"] for i in g["items"] if i["kind"] == "call"]

    async def detail(self, call_id: int, **params: Any) -> dict[str, Any]:
        res = await self.client.get(f"/ext/inspector/calls/{call_id}", params=params)
        assert res.status_code == 200, res.text
        return dict(res.json())

    async def body(self, digest: str) -> Any:
        res = await self.client.get(f"/ext/inspector/blobs/{digest}")
        assert res.status_code == 200, res.text
        return res.json()["body"]


@pytest.fixture
async def inspected(lovia_web: Any) -> Inspected:
    return Inspected(await lovia_web())


@pytest.fixture
def until() -> Callable[..., Awaitable[Any]]:
    """``await until(fn)``: poll until ``fn()`` (sync or async) is truthy."""

    async def wait(fn: Callable[[], Any], seconds: float = 5.0) -> Any:
        for _ in range(int(seconds / 0.02)):
            got = fn()
            if asyncio.iscoroutine(got):
                got = await got
            if got:
                return got
            await asyncio.sleep(0.02)
        raise AssertionError("never happened")

    return wait
