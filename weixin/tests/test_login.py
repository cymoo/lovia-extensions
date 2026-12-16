"""Login and polling: the extension alone against the fake backend."""

from __future__ import annotations

import json
import logging
import stat
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fake_ilink import OWNER, TOKEN, FakeILink

from lovia_weixin.bridge import WeChat


def no_lovia() -> httpx.AsyncClient:
    """Nothing here reaches a chat: a lovia that answers 404 to everything."""
    return httpx.AsyncClient(
        base_url="http://lovia.test", transport=httpx.MockTransport(lambda _: httpx.Response(404))
    )


@pytest.fixture
async def wechat(fake: FakeILink, tmp_path: Path) -> AsyncIterator[WeChat]:
    made = WeChat(tmp_path / "data", no_lovia())
    async with made.lifespan(None):
        yield made


def state(wechat: WeChat) -> str:
    return str(wechat.status()["state"])


async def test_scan_confirm_connects_and_polls(
    fake: FakeILink, wechat: WeChat, until: Any, tmp_path: Path
) -> None:
    assert wechat.status() == {"state": "disconnected"}
    await wechat.start_login()
    status = wechat.status()
    assert status["state"] == "scanning"
    # The QR's text is drawn here: the page shows it as it is.
    assert status["qr"].startswith("data:image/svg+xml")

    fake.scan()
    await until(lambda: state(wechat) == "connected")
    assert "qr" not in wechat.status()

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


async def test_an_expired_qr_is_replaced(fake: FakeILink, wechat: WeChat, until: Any) -> None:
    fake.expire = 2
    await wechat.start_login()
    first = wechat.status()["qr"]
    await until(lambda: fake.qrcodes == 3)
    await until(lambda: wechat.status().get("qr") not in (None, first))
    fake.scan()
    await until(lambda: state(wechat) == "connected")


async def test_a_qr_is_refreshed_three_times_at_most(
    fake: FakeILink, wechat: WeChat, until: Any
) -> None:
    fake.expire = 99
    await wechat.start_login()
    await until(lambda: state(wechat) == "error")
    # The reference client counts the first code: two refreshes follow it.
    assert fake.qrcodes == 3
    assert "二维码" in wechat.status()["error"]


async def test_the_pin_goes_with_the_next_poll(fake: FakeILink, wechat: WeChat, until: Any) -> None:
    fake.pin = "246810"
    await wechat.start_login()
    assert not wechat.submit_pin("1")  # nothing asked for one yet
    fake.scan()
    await until(lambda: state(wechat) == "need_pin")
    assert wechat.status()["qr"]

    assert wechat.submit_pin("111111")
    await until(lambda: wechat.status().get("error"))  # wrong: asked again
    assert state(wechat) == "need_pin"
    assert wechat.submit_pin(" 246810 ")
    await until(lambda: state(wechat) == "connected")

    assert fake.pin_tries == ["111111", "246810"]
    polls = [r["query"] for r in fake.calls("/get_qrcode_status")]
    # The poll that asks carries no code; once accepted, none is sent again.
    assert "verify_code" not in polls[0]
    assert "verify_code" not in polls[-1]
    assert "error" not in wechat.status()


async def test_a_redirect_moves_the_polling(fake: FakeILink, wechat: WeChat, until: Any) -> None:
    fake.redirect_to = "idc2.example.test"
    await wechat.start_login()
    fake.scan()
    await until(lambda: state(wechat) == "connected")
    hosts = [r["host"] for r in fake.calls("/get_qrcode_status")]
    assert hosts[0] == "ilinkai.weixin.qq.com"
    assert hosts[-1] == "idc2.example.test"


async def test_cancel_and_logout(
    fake: FakeILink, wechat: WeChat, until: Any, tmp_path: Path
) -> None:
    await wechat.start_login()
    await wechat.cancel_login()
    assert wechat.status() == {"state": "disconnected"}

    await wechat.start_login()
    fake.scan()
    await until(lambda: state(wechat) == "connected")
    await until(lambda: fake.calls("/getupdates"))

    await wechat.logout()
    assert wechat.status() == {"state": "disconnected"}
    assert fake.notified == ["start", "stop"]
    assert not (tmp_path / "data" / "account.json").exists()
    polled = len(fake.calls("/getupdates"))
    await until(lambda: True)
    assert len(fake.calls("/getupdates")) == polled  # polling stopped


async def test_a_failed_qr_request_is_an_error_state(fake: FakeILink, wechat: WeChat) -> None:
    fake.app.router.routes.clear()  # every request is now a 404
    await wechat.start_login()
    assert wechat.status()["state"] == "error"
    assert wechat.status()["error"]


async def test_minus_14_pauses_then_resumes(fake: FakeILink, wechat: WeChat, until: Any) -> None:
    await wechat.start_login()
    fake.scan()
    await until(lambda: state(wechat) == "connected")
    fake.update_errors.append({"ret": 0, "errcode": -14, "errmsg": "session timeout"})
    await until(lambda: state(wechat) == "paused")
    assert wechat.status()["pause_until"] > 0
    polled = len(fake.calls("/getupdates"))
    await until(lambda: state(wechat) == "connected")  # the pause is 0.4 s here
    await until(lambda: len(fake.calls("/getupdates")) > polled)


async def test_errors_back_off_and_the_loop_goes_on(
    fake: FakeILink, wechat: WeChat, until: Any, caplog: pytest.LogCaptureFixture
) -> None:
    await wechat.start_login()
    fake.scan()
    await until(lambda: state(wechat) == "connected")
    caplog.set_level(logging.DEBUG, logger="lovia_weixin")
    fake.update_errors += [{"ret": -1}, {"ret": 5}, {"errcode": 7}, {"ret": -1}]
    await until(lambda: not fake.update_errors)
    polled = len(fake.calls("/getupdates"))
    await until(lambda: len(fake.calls("/getupdates")) > polled)
    assert state(wechat) == "connected"
    # One line when the outage starts, one when it ends; the rest is debug.
    await until(lambda: "getupdates works again" in caplog.messages)
    polls = [r for r in caplog.records if r.getMessage().startswith("getupdates")]
    loud = [r.getMessage() for r in polls if r.levelno >= logging.WARNING]
    assert loud == [
        "getupdates failed, retrying until it works: ret=-1 errcode=0",
        "getupdates works again",
    ]
    assert len(polls) == 5


async def test_a_restart_resumes_from_the_saved_cursor(
    fake: FakeILink, tmp_path: Path, until: Any
) -> None:
    first = WeChat(tmp_path / "data", no_lovia())
    async with first.lifespan(None):
        await first.start_login()
        fake.scan()
        await until(lambda: first.status()["state"] == "connected")
        fake.says_text("hello", sender="stranger@im.wechat")
        fake.says_text("again", sender="stranger@im.wechat")
        await until(lambda: first.store.state.cursor == "2")
    assert fake.notified == ["start", "stop"]

    fake.cursors.clear()
    second = WeChat(tmp_path / "data", no_lovia())
    assert second.status()["state"] == "connected"
    async with second.lifespan(None):
        await until(lambda: fake.cursors)
    # Not "": the two old messages are not asked for again.
    assert fake.cursors[0] == "2"
