"""The Telegram page in a real browser. Skipped without Playwright and
Chromium; ``TELEGRAM_SHOTS=<dir>`` keeps a screenshot of each state, light
and dark."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fake_bot import STRANGER, TOKEN, FakeBot
from lovia.testing import text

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


async def _open(browser: Any, served: Any, scheme: str, locale: str = "zh-CN") -> Any:
    context = await browser.new_context(
        color_scheme=scheme, locale=locale, viewport={"width": 1000, "height": 720}
    )
    await context.grant_permissions(["clipboard-read", "clipboard-write"], origin=served.url)
    page = await context.new_page()
    page.on("dialog", lambda dialog: dialog.accept())
    await page.goto(
        f"{served.url}/?token={served.token}&view=telegram", wait_until="domcontentloaded"
    )
    return page


def _shots() -> Path | None:
    folder = os.environ.get("TELEGRAM_SHOTS")
    if not folder:
        return None
    Path(folder).mkdir(parents=True, exist_ok=True)
    return Path(folder)


async def _shot(page: Any, name: str) -> None:
    if folder := _shots():
        await page.screenshot(path=str(folder / f"telegram-{name}.png"))


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_the_page_sets_up_pairs_and_disconnects(
    lovia_web: Any, fake: FakeBot, script: list[Any], until: Any, browser: Any, scheme: str
) -> None:
    served = await lovia_web()
    (served.workspace.parent / "notes").mkdir()
    await served.client.post(
        "/api/workspaces", json={"path": str(served.workspace.parent / "notes")}
    )
    page = await _open(browser, served, scheme)
    card = page.locator(".tg-card")

    # 1. Not set up.
    connect = card.get_by_role("button", name="连接")
    await connect.wait_for()
    assert await card.locator("h2").inner_text() == "Telegram"
    said = await card.inner_text()
    assert "在 Telegram 里和助手聊天。" in said
    assert "在 Telegram 里找 @BotFather，发 /newbot 创建机器人。" in said
    assert await card.locator(".tg-error").count() == 0
    token = card.get_by_placeholder("粘贴 BotFather 给的 token")
    await _shot(page, f"1-setup-{scheme}")

    # A wrong token says why above the button, and keeps what was typed.
    await token.fill("123456789:" + "z" * 35)
    await connect.click()
    error = card.locator(".tg-error")
    await error.wait_for()
    assert "不认" in await error.inner_text()
    assert await token.input_value() == "123456789:" + "z" * 35
    box_error, box_button = await error.bounding_box(), await connect.bounding_box()
    assert box_error["y"] < box_button["y"]
    await _shot(page, f"1-setup-error-{scheme}")

    # 2. Waiting for the pairing.
    await token.fill(TOKEN)
    await connect.click()
    code = card.locator(".tg-code code")
    await code.wait_for()
    pairing = await code.inner_text()
    assert pairing.startswith("/pair ") and len(pairing) == len("/pair 123456")
    assert f"把这条消息发给 @{fake.username}：" in await card.inner_text()
    link = card.get_by_role("link", name=f"t.me/{fake.username}")
    assert await link.get_attribute("href") == f"https://t.me/{fake.username}"
    await card.get_by_role("button", name="复制").click()
    assert await page.evaluate("navigator.clipboard.readText()") == pairing
    await _shot(page, f"2-pairing-{scheme}")

    # Cancel goes back to the start; connect again for a new code.
    await card.get_by_role("button", name="取消").click()
    await connect.wait_for()
    await token.fill(TOKEN)
    await connect.click()
    await code.wait_for()
    pairing = await code.inner_text()

    # 3. Connected, once the code comes from Telegram: the page sees it alone.
    fake.says(pairing, sender=STRANGER + 1)
    status = card.locator(".tg-status")
    await status.wait_for()
    assert await status.inner_text() == f"已连接 @{fake.username}"
    said = await card.inner_text()
    assert "上次消息 刚刚" in said
    assert "/new" in said and "开新对话" in said and "/stop" in said and "停止回答" in said
    assert "发图片、文件、语音，助手都收得到。" in said
    assert await card.get_by_text("在 lovia 里打开对话").count() == 0
    # Where new chats work: lovia's own folder, until another is picked.
    folder = card.locator(".tg-folder select")
    assert await folder.input_value() == ""
    options = await folder.locator("option").all_inner_texts()
    assert options == ["默认（workspace）", "对话", "notes"]  # 对话: as lovia's sidebar says
    await folder.select_option(label="notes")
    await page.get_by_text("已保存，下一个对话起生效").wait_for()
    got = (await served.client.get("/ext/telegram/folder")).json()
    assert got["folder"] == next(f["root"] for f in got["folders"] if f["name"] == "notes")

    script.append(text("pong"))
    fake.says("ping", sender=STRANGER + 1)
    await until(lambda: fake.texts(STRANGER + 1)[-1:] == ["pong"])
    # The run's end redraws the card: now it has a chat to open.
    open_chat = card.get_by_role("link", name="在 lovia 里打开对话")
    await open_chat.wait_for()
    await _shot(page, f"3-connected-{scheme}")

    await open_chat.click()
    await page.get_by_text("pong").first.wait_for()
    assert "view=" not in page.url

    await page.goto(f"{served.url}/?view=telegram", wait_until="domcontentloaded")
    await card.get_by_role("button", name="断开").click()  # the dialog is accepted
    await connect.wait_for()
    assert (await served.client.get("/ext/telegram/status")).json() == {"state": "setup"}


async def test_the_page_in_english(lovia_web: Any, fake: FakeBot, browser: Any) -> None:
    served = await lovia_web()
    page = await _open(browser, served, "light", locale="en-US")
    await page.locator(".tg-card").get_by_role("button", name="Connect").wait_for()
    await _shot(page, "1-setup-en")
