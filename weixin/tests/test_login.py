"""Login and polling: the bridge alone against the fake backend."""

from __future__ import annotations

import json
import stat
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fake_ilink import OWNER, TOKEN, FakeILink

from lovia_weixin.bridge import Bridge


@pytest.fixture
async def bridge(fake: FakeILink, tmp_path: Path) -> AsyncIterator[Bridge]:
    # Nothing here reaches a chat, so no lovia API is needed.
    made = Bridge(tmp_path / "data", api=None)  # type: ignore[arg-type]
    async with made.lifespan(None):
        yield made


def state(bridge: Bridge) -> str:
    return str(bridge.status()["state"])


async def test_scan_confirm_connects_and_polls(
    fake: FakeILink, bridge: Bridge, until: Any, tmp_path: Path
) -> None:
    assert bridge.status() == {"state": "disconnected"}
    await bridge.start_login()
    status = bridge.status()
    assert status["state"] == "scanning"
    # The QR's text is drawn here: the page shows it as it is.
    assert status["qr"].startswith("data:image/svg+xml")

    fake.scan()
    await until(lambda: state(bridge) == "connected")
    assert "qr" not in bridge.status()

    account = tmp_path / "data" / "account.json"
    assert json.loads(account.read_text()) == {
        "token": TOKEN,
        "bot_id": "bot-1",
        "base_url": "https://bot.example.test",
        "owner": OWNER,
    }
    assert stat.S_IMODE(account.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "data" / "state.json").stat().st_mode) == 0o600

    # It polls the account's own host, having said it started.
    await until(lambda: fake.calls("/getupdates"))
    assert fake.calls("/getupdates")[0]["host"] == "bot.example.test"
    assert fake.notified == ["start"]


async def test_an_expired_qr_is_replaced(fake: FakeILink, bridge: Bridge, until: Any) -> None:
    fake.expire = 2
    await bridge.start_login()
    first = bridge.status()["qr"]
    await until(lambda: fake.qrcodes == 3)
    await until(lambda: bridge.status().get("qr") not in (None, first))
    fake.scan()
    await until(lambda: state(bridge) == "connected")


async def test_a_qr_is_refreshed_three_times_at_most(
    fake: FakeILink, bridge: Bridge, until: Any
) -> None:
    fake.expire = 99
    await bridge.start_login()
    await until(lambda: state(bridge) == "error")
    # The reference client counts the first code: two refreshes follow it.
    assert fake.qrcodes == 3
    assert "二维码" in bridge.status()["error"]


async def test_the_pin_goes_with_the_next_poll(fake: FakeILink, bridge: Bridge, until: Any) -> None:
    fake.pin = "246810"
    await bridge.start_login()
    assert not bridge.submit_pin("1")  # nothing asked for one yet
    fake.scan()
    await until(lambda: state(bridge) == "need_pin")
    assert bridge.status()["qr"]

    assert bridge.submit_pin("111111")
    await until(lambda: bridge.status().get("error"))  # wrong: asked again
    assert state(bridge) == "need_pin"
    assert bridge.submit_pin(" 246810 ")
    await until(lambda: state(bridge) == "connected")

    assert fake.pin_tries == ["111111", "246810"]
    polls = [r["query"] for r in fake.calls("/get_qrcode_status")]
    # The poll that asks carries no code; once accepted, none is sent again.
    assert "verify_code" not in polls[0]
    assert "verify_code" not in polls[-1]
    assert "error" not in bridge.status()


async def test_a_redirect_moves_the_polling(fake: FakeILink, bridge: Bridge, until: Any) -> None:
    fake.redirect_to = "idc2.example.test"
    await bridge.start_login()
    fake.scan()
    await until(lambda: state(bridge) == "connected")
    hosts = [r["host"] for r in fake.calls("/get_qrcode_status")]
    assert hosts[0] == "ilinkai.weixin.qq.com"
    assert hosts[-1] == "idc2.example.test"


async def test_cancel_and_logout(
    fake: FakeILink, bridge: Bridge, until: Any, tmp_path: Path
) -> None:
    await bridge.start_login()
    await bridge.cancel_login()
    assert bridge.status() == {"state": "disconnected"}

    await bridge.start_login()
    fake.scan()
    await until(lambda: state(bridge) == "connected")
    await until(lambda: fake.calls("/getupdates"))

    await bridge.logout()
    assert bridge.status() == {"state": "disconnected"}
    assert fake.notified == ["start", "stop"]
    assert not (tmp_path / "data" / "account.json").exists()
    polled = len(fake.calls("/getupdates"))
    await until(lambda: True)
    assert len(fake.calls("/getupdates")) == polled  # polling stopped


async def test_a_failed_qr_request_is_an_error_state(fake: FakeILink, bridge: Bridge) -> None:
    fake.app.router.routes.clear()  # every request is now a 404
    await bridge.start_login()
    assert bridge.status()["state"] == "error"
    assert bridge.status()["error"]


async def test_minus_14_pauses_then_resumes(fake: FakeILink, bridge: Bridge, until: Any) -> None:
    await bridge.start_login()
    fake.scan()
    await until(lambda: state(bridge) == "connected")
    fake.update_errors.append({"ret": 0, "errcode": -14, "errmsg": "session timeout"})
    await until(lambda: state(bridge) == "paused")
    assert bridge.status()["pause_until"] > 0
    polled = len(fake.calls("/getupdates"))
    await until(lambda: state(bridge) == "connected")  # the pause is 0.4 s here
    await until(lambda: len(fake.calls("/getupdates")) > polled)


async def test_errors_back_off_and_the_loop_goes_on(
    fake: FakeILink, bridge: Bridge, until: Any
) -> None:
    await bridge.start_login()
    fake.scan()
    await until(lambda: state(bridge) == "connected")
    fake.update_errors += [{"ret": -1}, {"ret": 5}, {"errcode": 7}, {"ret": -1}]
    await until(lambda: not fake.update_errors)
    polled = len(fake.calls("/getupdates"))
    await until(lambda: len(fake.calls("/getupdates")) > polled)
    assert state(bridge) == "connected"


async def test_a_restart_resumes_from_the_saved_cursor(
    fake: FakeILink, tmp_path: Path, until: Any
) -> None:
    first = Bridge(tmp_path / "data", api=None)  # type: ignore[arg-type]
    async with first.lifespan(None):
        await first.start_login()
        fake.scan()
        await until(lambda: first.status()["state"] == "connected")
        fake.says_text("hello", sender="stranger@im.wechat")
        fake.says_text("again", sender="stranger@im.wechat")
        await until(lambda: first.store.state.cursor == "2")
    assert fake.notified == ["start", "stop"]

    fake.cursors.clear()
    second = Bridge(tmp_path / "data", api=None)  # type: ignore[arg-type]
    assert second.status()["state"] == "connected"
    async with second.lifespan(None):
        await until(lambda: fake.cursors)
    # Not "": the two old messages are not asked for again.
    assert fake.cursors[0] == "2"
