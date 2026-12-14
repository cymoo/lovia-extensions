"""The Notifications page in a real browser, light and dark. Skipped without
Playwright and Chromium; ``NOTIFY_SHOTS=<dir>`` keeps a screenshot of each
state."""

from __future__ import annotations

import json
import os
import re
from collections.abc import AsyncIterator
from typing import Any

import pytest

playwright = pytest.importorskip("playwright.async_api")
expect = playwright.expect


@pytest.fixture
async def browser() -> AsyncIterator[Any]:
    async with playwright.async_playwright() as driver:
        try:
            chromium = await driver.chromium.launch()
        except playwright.Error as exc:
            pytest.skip(f"no Chromium for Playwright: {str(exc).splitlines()[0]}")
        yield chromium
        await chromium.close()


async def _shot(page: Any, name: str) -> None:
    if folder := os.environ.get("NOTIFY_SHOTS"):  # Playwright makes the folder
        await page.wait_for_timeout(300)  # switches done sliding
        await page.screenshot(path=os.path.join(folder, f"{name}.png"))


def _card(view: Any, channel: str) -> Any:
    return view.locator(f'[data-channel="{channel}"]')


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_the_page(lovia_web: Any, push: Any, browser: Any, scheme: str) -> None:
    served = await lovia_web("notify", "lovia_notify:extension")
    context = await browser.new_context(
        color_scheme=scheme, locale="zh-CN", viewport={"width": 1100, "height": 900}
    )
    page = await context.new_page()
    await page.goto(f"{served.url}/?view=notify", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')

    # 1. Fresh: every event on, no channel yet.
    await expect(view.get_by_role("heading", name="通知", exact=True)).to_be_visible()
    # A setup page: its link waits under the sidebar's More, not in a row of its own.
    await expect(page.get_by_role("link", name="通知")).to_be_hidden()
    await page.locator(".lv-nav-more").click()
    await expect(page.get_by_role("menuitem", name="通知", exact=True)).to_be_visible()
    await page.keyboard.press("Escape")
    switches = view.get_by_role("switch")
    assert [await s.get_attribute("aria-checked") for s in await switches.all()] == [
        "true",
        "true",
        "true",
        "false",
        "false",
        "false",
    ]
    save = view.get_by_role("button", name="保存")
    await expect(save).to_be_disabled()
    await _shot(page, f"1-fresh-{scheme}")

    # 2. ntfy: turned on, it gets a topic nobody guesses; a test reaches it.
    ntfy = _card(view, "ntfy")
    await ntfy.get_by_role("switch").click()
    topic = ntfy.get_by_label("主题")
    await expect(topic).to_have_value(re.compile(r"^lovia-[a-z0-9]{9}$"))
    await ntfy.get_by_label("服务器", exact=True).fill(push.url)
    await ntfy.get_by_role("button", name="发条测试").click()
    await expect(ntfy.get_by_role("status")).to_have_text("已发出，看看手机。")
    assert push.ntfy[0]["topic"] == await topic.input_value()
    assert push.ntfy[0]["message"] == "测试通知：这个渠道能收到。"

    # 3. Bark: a key it refuses says so, on the card.
    bark = _card(view, "bark")
    await bark.locator("label.notify-row").click()  # the whole row flips it
    await bark.get_by_label("设备 Key").fill("bad")
    await bark.get_by_label("服务器", exact=True).fill(push.url)
    await bark.get_by_role("button", name="发条测试").click()
    await expect(bark.get_by_role("status")).to_contain_text("没发出：")
    await expect(bark.get_by_role("status")).to_contain_text("answered 400")
    await bark.get_by_label("设备 Key").fill("barkkey_abcd")

    # 4. Webhook and the address; Save keeps it all, secrets only as hints.
    hook = _card(view, "webhook")
    await hook.get_by_role("switch").click()
    await hook.get_by_label("地址", exact=True).fill(f"{push.url}/hook")
    await view.get_by_label("lovia 地址").fill("http://192.168.1.5:5683")
    await view.get_by_role("spinbutton").fill("60")
    await expect(view.get_by_text("有改动未保存")).to_be_visible()
    await page.set_viewport_size({"width": 1100, "height": 1800})  # the whole form
    await _shot(page, f"2-editing-{scheme}")
    await page.set_viewport_size({"width": 1100, "height": 900})
    await save.click()
    await expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    await expect(save).to_be_disabled()
    stored = json.loads(
        (served.home / "extensions" / "notify" / "data" / "settings.json").read_text("utf-8")
    )
    assert stored["bark"]["key"] == "barkkey_abcd" and stored["min_seconds"] == 60
    assert stored["lang"] == "zh"

    await page.reload(wait_until="domcontentloaded")
    key = _card(view, "bark").get_by_label("设备 Key")
    await expect(key).to_have_value("")
    await expect(key).to_have_attribute("placeholder", "已保存 ••••abcd，输入新的可替换")
    await expect(_card(view, "webhook").get_by_label("地址", exact=True)).to_have_attribute(
        "placeholder", f"已保存 {push.url}/…，输入新的可替换"
    )
    await page.set_viewport_size({"width": 1100, "height": 1800})
    await _shot(page, f"3-saved-{scheme}")
    await page.set_viewport_size({"width": 1100, "height": 900})

    # 5. What cannot work is refused, in words, beside Save.
    await _card(view, "ntfy").get_by_label("主题").fill("has space")
    await save.click()
    await expect(view.get_by_role("alert")).to_have_text("ntfy 主题是 1–64 个字母、数字、- 或 _")
    await _shot(page, f"4-refused-{scheme}")
    await context.close()


async def test_english(lovia_web: Any, push: Any, browser: Any) -> None:
    served = await lovia_web("notify", "lovia_notify:extension")
    context = await browser.new_context(locale="en-US", viewport={"width": 1000, "height": 800})
    page = await context.new_page()
    await page.goto(f"{served.url}/?view=notify", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')
    await expect(view.get_by_text("The assistant waits for you")).to_be_visible()
    await expect(_card(view, "bark")).to_contain_text("iPhone: the Bark app")
    await context.close()
