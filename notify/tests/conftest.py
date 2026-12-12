"""A fake push server on loopback, standing in for ntfy, Bark and a webhook,
beside the real ``lovia web`` of the repository's conftest.

Run from the repository root: ``pytest notify``.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import time
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


@dataclass
class Push:
    """What the fake received, by service, in order."""

    url: str
    ntfy: list[dict[str, Any]] = field(default_factory=list)
    bark: list[dict[str, Any]] = field(default_factory=list)
    webhook: list[dict[str, Any]] = field(default_factory=list)
    #: The ``Authorization`` header of each ntfy publish.
    auth: list[str | None] = field(default_factory=list)

    def all(self) -> list[dict[str, Any]]:
        return [*self.ntfy, *self.bark, *self.webhook]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
async def push() -> AsyncIterator[Push]:
    """ntfy at ``/`` (topic ``denied``: 403), Bark at ``/push`` (key
    ``bad``: 400), a webhook at ``/hook`` and one that fails at ``/broken``."""
    port = _free_port()
    got = Push(url=f"http://127.0.0.1:{port}")
    app = FastAPI()

    @app.post("/")
    async def ntfy(request: Request) -> Any:
        body = await request.json()
        if body.get("topic") == "denied":
            return JSONResponse({"code": 40301, "http": 403, "error": "forbidden"}, 403)
        got.ntfy.append(body)
        got.auth.append(request.headers.get("authorization"))
        return {"id": "x", "event": "message"}

    @app.post("/push")
    async def bark(request: Request) -> Any:
        body = await request.json()
        if body.get("device_key") == "bad":
            return JSONResponse({"code": 400, "message": "failed to get device token"}, 400)
        got.bark.append(body)
        return {"code": 200, "message": "success"}

    @app.post("/hook")
    async def hook(request: Request) -> Any:
        got.webhook.append(await request.json())
        return {"ok": True}

    @app.post("/broken")
    async def broken() -> Any:
        return JSONResponse({"echo": "sk-should-never-show"}, 500)

    class Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self) -> Iterator[None]:
            yield

    server = Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.02)
    yield got
    server.should_exit = True
    await asyncio.wait_for(task, 10)


@pytest.fixture
def until() -> Callable[..., Any]:
    """``await until(lambda: ...)``: the condition's value once it is truthy."""

    async def wait(check: Callable[[], Any], timeout: float = 10.0) -> Any:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if found := check():
                return found
            await asyncio.sleep(0.05)
        raise AssertionError("timed out waiting")

    return wait
