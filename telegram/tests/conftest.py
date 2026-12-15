"""A fake Telegram Bot API in front of the repository conftest's
``lovia web``.

Run from the repository root: ``pytest telegram``.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from lovia.web import bridge as core

sys.path.insert(0, str(Path(__file__).parent))

from fake_bot import OWNER, TOKEN, FakeBot  # noqa: E402 - after the path line above

from lovia_telegram import bridge as bridge_module  # noqa: E402
from lovia_telegram.botapi import BotAPI  # noqa: E402
from lovia_telegram.outbox import Outbox  # noqa: E402


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeBot:
    """Telegram's servers, faked; the bridge's waits cut to test size."""
    server = FakeBot()
    monkeypatch.setattr(
        bridge_module, "new_http_client", lambda: httpx.AsyncClient(transport=server.transport())
    )
    for name, seconds in {"album_window": 0.3, "retry_delay": 0.01, "backoff_delay": 0.05}.items():
        monkeypatch.setattr(bridge_module.Bridge, name, seconds)
    for name, seconds in {"typing_interval": 0.2, "retry_delay": 0.01}.items():
        monkeypatch.setattr(core.Bridge, name, seconds)
    monkeypatch.setattr(Outbox, "gap", 0.05)
    monkeypatch.setattr(BotAPI, "retry_unit", 0.05)
    return server


@pytest.fixture
def paired(fake: FakeBot) -> Callable[[Path], None]:
    """``prepare=paired``: the bot already paired with the owner."""
    from lovia_telegram.store import Account, Store

    def prepare(data: Path) -> None:
        Store(data).save_account(Account(TOKEN, fake.bot_id, fake.username, owner=OWNER))

    return prepare


@pytest.fixture
async def served(lovia_web: Callable[..., Any], paired: Callable[[Path], None]) -> Any:
    """lovia web with the extension, its bot already paired with the owner."""
    return await lovia_web(prepare=paired)


Until = Callable[..., Awaitable[Any]]


@pytest.fixture
def until() -> Until:
    """``await until(lambda: ...)``: poll until it holds, and return it.
    ``describe`` says what there was instead, when it never does."""

    async def _until(
        check: Callable[[], Any],
        timeout: float = 10.0,
        describe: Callable[[], Any] | None = None,
    ) -> Any:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            found = check()
            if asyncio.iscoroutine(found):
                found = await found
            if found:
                return found
            if loop.time() >= deadline:
                said = describe() if describe is not None else None
                if asyncio.iscoroutine(said):
                    said = await said
                raise AssertionError(f"timed out waiting; found {said!r}" if describe else
                                     "timed out waiting")  # fmt: skip
            await asyncio.sleep(0.02)

    return _until
