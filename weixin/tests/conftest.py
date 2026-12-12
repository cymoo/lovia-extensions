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

from fake_ilink import FakeILink  # noqa: E402 - after the path line above

from lovia_weixin import bridge as bridge_module  # noqa: E402


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeILink:
    """WeChat's servers, faked; the bridge's waits cut to test size."""
    server = FakeILink()
    monkeypatch.setattr(
        bridge_module,
        "new_http_client",
        lambda: httpx.AsyncClient(transport=server.transport()),
    )
    for name, seconds in {
        "batch_window": 0.3,
        "qr_poll_gap": 0.01,
        "retry_delay": 0.01,
        "backoff_delay": 0.05,
        "pause_seconds": 0.4,
    }.items():
        monkeypatch.setattr(bridge_module.WeChat, name, seconds)
    for name, seconds in {"typing_interval": 0.05, "retry_delay": 0.01}.items():
        monkeypatch.setattr(core.Bridge, name, seconds)
    return server


@pytest.fixture
def wechats(monkeypatch: pytest.MonkeyPatch) -> list[bridge_module.WeChat]:
    """Each :class:`WeChat` an entry point builds, newest last."""
    from lovia_weixin import app as app_module

    made: list[bridge_module.WeChat] = []

    def record(*args: Any, **kwargs: Any) -> bridge_module.WeChat:
        made.append(bridge_module.WeChat(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(app_module, "WeChat", record)
    return made


@pytest.fixture
async def served(
    lovia_web: Callable[..., Any],
    fake: FakeILink,
    wechats: list[bridge_module.WeChat],
    tmp_path: Path,
) -> Any:
    """lovia web with the extension, already bound to the owner's WeChat."""
    from fake_ilink import OWNER, TOKEN

    from lovia_weixin.store import Account, Store

    data = tmp_path / "home" / "extensions" / "weixin" / "data"
    data.mkdir(parents=True)
    Store(data).save_account(
        Account(token=TOKEN, bot_id="bot-1", base_url="https://bot.example.test", owner=OWNER)
    )
    return await lovia_web("weixin", "lovia_weixin:extension")


Until = Callable[..., Awaitable[Any]]


@pytest.fixture
def until() -> Until:
    """``await until(lambda: ...)``: poll until it holds, and return it."""

    async def _until(check: Callable[[], Any], timeout: float = 10.0) -> Any:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            found = check()
            if asyncio.iscoroutine(found):
                found = await found
            if found:
                return found
            assert loop.time() < deadline, "timed out waiting"
            await asyncio.sleep(0.02)

    return _until
