"""The WeChat page in a real browser. Skipped without Playwright and Chromium;
``WEIXIN_SHOTS=<dir>`` keeps a screenshot of each state, light and dark."""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fake_ilink import FakeILink
from lovia.testing import text

from lovia_weixin.bridge import WeChat

playwright = pytest.importorskip("playwright.async_api")


@pytest.fixture
async def browser() -> AsyncIterator[Any]:
    async with playwright.async_playwright() as driver:
        try:
            chromium = await driver.chromium.launch()
        except playwright.Error as exc:
            pytest.skip(f"no Chromium for Playwright: {str(exc).splitlines()[0]}")
        yield chromium
        await chromium.close()


async def _open(browser: Any, url: str, scheme: str, locale: str = "zh-CN") -> Any:
    context = await browser.new_context(
        color_scheme=scheme, locale=locale, viewport={"width": 1000, "height": 720}
    )
    page = await context.new_page()
    page.on("dialog", lambda dialog: dialog.accept())
    await page.goto(f"{url}/?view=weixin", wait_until="domcontentloaded")
    return page


async def _shot(page: Any, name: str) -> None:
    if folder := os.environ.get("WEIXIN_SHOTS"):  # Playwright makes the folder
        await page.screenshot(path=os.path.join(folder, f"{name}.png"))


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_the_page_connects_and_disconnects(
    lovia_web: Any,
    fake: FakeILink,
    wechats: list[WeChat],
    script: list[Any],
    until: Any,
    browser: Any,
    scheme: str,
) -> None:
    served = await lovia_web("weixin", "lovia_weixin:extension")
    (served.workspace.parent / "notes").mkdir()
    await served.client.post(
        "/api/workspaces", json={"path": str(served.workspace.parent / "notes")}
    )
    page = await _open(browser, served.url, scheme)
    card = page.locator(".wx-card")

    # 1. Not connected.
    connect = card.get_by_role("button", name="扫码连接")
    await connect.wait_for()
    assert await card.locator("h2").inner_text() == "微信"
    assert "只有扫码的那个微信能用" in await card.inner_text()
    assert "需先在微信 → 我 → 设置 → 插件 里开启 ClawBot。" in await card.inner_text()
    assert await card.locator(":scope > *").count() == 4  # nothing for the absent error
    await _shot(page, f"1-disconnected-{scheme}")

    # 2. Scanning: the code, and a number once the phone shows one.
    fake.pin = "1234"
    await connect.click()
    code = card.locator("img.wx-qr")
    await code.wait_for()
    assert (await code.get_attribute("src") or "").startswith("data:image/svg+xml")
    assert (await code.bounding_box())["width"] == 160
    assert "用微信扫一扫" in await card.inner_text()
    assert await card.get_by_placeholder("输入数字").count() == 0
    await _shot(page, f"2-scanning-{scheme}")

    fake.scan()
    number = card.get_by_placeholder("输入数字")
    await number.wait_for()
    assert "手机上显示了数字？" in await card.inner_text()
    await number.fill("0000")
    await card.get_by_role("button", name="确定").click()
    await card.get_by_text("数字不对，请再输一次。").wait_for()
    await _shot(page, f"2-need-pin-{scheme}")
    # The page asks again every second: what is being typed stays.
    await number.fill("12")
    await page.wait_for_timeout(1300)
    assert await number.input_value() == "12"
    await number.fill("1234")
    await card.get_by_role("button", name="确定").click()

    # 3. Connected.
    await card.get_by_text("已连接").wait_for()
    assert await card.get_by_text("在 lovia 里打开对话").count() == 0
    assert "在微信里发：" in await card.inner_text()
    assert "/new" in await card.inner_text() and "/stop" in await card.inner_text()
    assert "发图片、文件，助手都收得到。" in await card.inner_text()
    # Where new chats work: lovia's own folder, until another is picked.
    folder = card.locator(".wx-folder select")
    assert await folder.input_value() == ""
    options = await folder.locator("option").all_inner_texts()
    assert options == ["默认（workspace）", "对话", "notes"]  # 对话: as lovia's sidebar says
    await folder.select_option(label="notes")
    await page.get_by_text("已保存，下一个对话起生效").wait_for()
    got = (await served.client.get("/ext/weixin/folder")).json()
    assert got["folder"] == next(f["root"] for f in got["folders"] if f["name"] == "notes")

    script.append(text("pong"))
    fake.says_text("ping")
    await until(lambda: fake.texts() == ["pong"])
    # The run's end redraws the card: a message came, and it has a chat.
    link = card.get_by_role("link", name="在 lovia 里打开对话")
    await link.wait_for()
    assert "上次消息 刚刚" in await card.inner_text()
    await _shot(page, f"3-connected-{scheme}")

    wechats[-1].store.state.pause_until = time.time() + 1800
    await page.reload(wait_until="domcontentloaded")
    await card.get_by_text("微信要求暂停，").wait_for()
    assert await card.get_by_text("已连接").count() == 0
    await _shot(page, f"3-paused-{scheme}")
    wechats[-1].store.state.pause_until = None

    await page.reload(wait_until="domcontentloaded")
    await link.click()
    await page.get_by_text("pong").first.wait_for()
    assert "view=" not in page.url

    await page.goto(f"{served.url}/?view=weixin", wait_until="domcontentloaded")
    await card.get_by_role("button", name="断开").click()  # the dialog is accepted
    await connect.wait_for()
    assert (await served.client.get("/ext/weixin/status")).json() == {"state": "disconnected"}

    # An error shows its reason above the button.
    wechats[-1]._error = "拿不到二维码，请检查网络后重试。"
    await page.reload(wait_until="domcontentloaded")
    await card.get_by_text("拿不到二维码，请检查网络后重试。").wait_for()
    await _shot(page, f"1-error-{scheme}")

    # Cancel leaves the code.
    await connect.click()
    await code.wait_for()
    await card.get_by_role("button", name="取消").click()
    await connect.wait_for()


async def test_the_page_in_english(lovia_web: Any, fake: FakeILink, browser: Any) -> None:
    served = await lovia_web("weixin", "lovia_weixin:extension")
    page = await _open(browser, served.url, "light", locale="en-US")
    await page.locator(".wx-card").get_by_role("button", name="Scan to connect").wait_for()
    await _shot(page, "1-disconnected-en")
