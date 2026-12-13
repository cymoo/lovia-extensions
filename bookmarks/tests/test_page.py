"""Bookmarks in a real browser, light and dark. Skipped without Playwright and
Chromium; ``BOOKMARKS_SHOTS=<dir>`` keeps a screenshot of each state."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncIterator
from typing import Any

import pytest
from lovia.testing import text

playwright = pytest.importorskip("playwright.async_api")
expect = playwright.expect

ENTRY = "lovia_bookmarks:extension"
#: The class lovia web gives a message it opened a chat at, for a moment.
FLASH = re.compile(r"\blv-flash\b")

ANSWER = (
    "可以分三步走：\n\n1. 先把**现有数据**导出来，确认字段和行数。\n"
    "2. 在测试库里跑一遍迁移脚本，对比前后的校验和。\n"
    "3. 选一个低峰时段切换，保留旧库一周以便回滚。\n\n"
    "每一步做完都记一笔，出问题时能很快定位到哪一步。"
)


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
    if folder := os.environ.get("BOOKMARKS_SHOTS"):  # Playwright makes the folder
        await page.screenshot(path=os.path.join(folder, f"{name}.png"))


async def _chat(served: Any, script: list[Any], title: str, *turns: tuple[str, str]) -> str:
    session = None
    for question, answer in turns:
        script.append(text(answer))
        res = await served.client.post(
            "/api/chat", json={"message": question, "session_id": session}
        )
        assert res.status_code == 200, res.text
        session = res.json()["session_id"]
    await served.client.patch(f"/api/sessions/{session}", json={"title": title})
    return str(session)


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_bookmark_list_and_land(
    lovia_web: Any, script: list[Any], browser: Any, scheme: str, following: Any
) -> None:
    served = await lovia_web("bookmarks", ENTRY)
    migrate = await _chat(
        served,
        script,
        "数据库迁移计划",
        ("旧库迁到新集群，怎么做最稳妥？", ANSWER),
        *((f"第 {n} 个细节问题：这一步要注意什么？", ANSWER) for n in range(2, 7)),
    )
    gone = await _chat(served, script, "一次性的草稿", ("帮我写个开头", "好的，这是开头。"))

    context = await browser.new_context(
        color_scheme=scheme, locale="zh-CN", viewport={"width": 1100, "height": 760}
    )
    page = await context.new_page()
    await page.goto(f"{served.url}/?session={gone}", wait_until="domcontentloaded")
    users = page.locator('[data-part="turn"][data-role="user"]')
    replies = page.locator('[data-part="turn"][data-role="assistant"]')
    await replies.first.hover()
    await replies.first.locator('[data-action="bookmark"]').click()
    await expect(replies.first.locator('[data-action="bookmark"]')).to_have_attribute(
        "aria-pressed", "true"
    )

    # 1. The action on a question, then on a reply: pressed, filled.
    await page.goto(f"{served.url}/?session={migrate}", wait_until="domcontentloaded")
    first = users.filter(has_text="旧库迁到新集群")
    await first.hover()
    action = first.locator('[data-action="bookmark"]')
    await expect(action).to_have_attribute("aria-label", "收藏")
    await action.click()
    await expect(action).to_have_attribute("aria-pressed", "true")
    reply = replies.last
    await reply.hover()
    await reply.locator('[data-action="bookmark"]').click()
    await expect(reply.locator('[data-action="bookmark"]')).to_have_attribute(
        "aria-pressed", "true"
    )
    await page.wait_for_timeout(300)
    await _shot(page, f"1-action-{scheme}")

    # A reload still knows them; a second click takes one off.
    await page.reload(wait_until="domcontentloaded")
    await expect(first.locator('[data-action="bookmark"]')).to_have_attribute(
        "aria-pressed", "true"
    )
    second = users.filter(has_text="第 2 个细节问题")
    await second.hover()
    await second.locator('[data-action="bookmark"]').click()
    await expect(second.locator('[data-action="bookmark"]')).to_have_attribute(
        "aria-pressed", "true"
    )
    await second.locator('[data-action="bookmark"]').click()
    await expect(second.locator('[data-action="bookmark"]')).to_have_attribute(
        "aria-pressed", "false"
    )

    # Rewinding the last turn takes the reply's bookmark out of the chat.
    entries = (await served.client.get(f"/api/sessions/{migrate}")).json()["entries"]
    last = [m["ref"] for m in entries if m["role"] == "user"][-1]
    await following(served, gone)
    res = await served.client.post(f"/api/sessions/{migrate}/rewind", json={"ref": last})
    assert res.status_code == 200, res.text
    for _ in range(200):  # the extension hears of it through lovia's events
        listed = (await served.client.get("/ext/bookmarks/listing")).json()
        if any(b["gone"] == "message" for b in listed):
            break
        await asyncio.sleep(0.05)

    # 2. The page: newest first; a deleted chat shows as gone; a note.
    assert (await served.client.delete(f"/api/sessions/{gone}")).status_code == 200
    await page.goto(f"{served.url}/?view=bookmarks", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')
    rows = view.locator(".bookmarks-row")
    await expect(page.get_by_role("link", name="收藏")).to_be_visible()
    await expect(rows).to_have_count(3)
    await expect(view.locator(".bookmarks-head p")).to_have_text("3 条")
    await expect(rows.nth(0).locator(".bookmarks-src")).to_contain_text("助手")
    await expect(rows.nth(0).locator(".bookmarks-gone")).to_have_text("消息已不在对话里")
    await expect(rows.nth(1).locator(".bookmarks-text")).to_have_text(
        "旧库迁到新集群，怎么做最稳妥？"
    )
    await expect(rows.nth(1).locator(".bookmarks-chat")).to_have_text("数据库迁移计划")
    await expect(rows.nth(2).locator(".bookmarks-gone")).to_have_text("对话已删除")
    await rows.nth(1).hover()
    await rows.nth(1).get_by_role("button", name="备注").click()
    note = rows.nth(1).locator(".bookmarks-note-input")
    await note.fill("切换前再和运维确认一次")
    await note.press("Enter")
    await expect(rows.nth(1).locator(".bookmarks-note")).to_have_text("切换前再和运维确认一次")
    await rows.nth(0).hover()
    await page.wait_for_timeout(300)  # the hover's fade done
    await _shot(page, f"2-list-{scheme}")

    # 3. A row opens its chat at that message, scrolled up to it and flashed.
    await rows.nth(1).locator(".bookmarks-text").click()
    bubble = first.locator(".lv-bubble")
    await expect(bubble).to_be_in_viewport()
    assert await page.evaluate("window.lovia.state.view") is None
    assert await page.evaluate("window.lovia.state.sessionId") == migrate
    await expect(bubble).to_have_class(FLASH)
    await page.wait_for_timeout(400)
    await _shot(page, f"3-landed-{scheme}")

    # Removing on the page shows at once in the chat's action; Undo restores.
    await page.goto(f"{served.url}/?view=bookmarks", wait_until="domcontentloaded")
    await rows.nth(2).hover()
    await rows.nth(2).get_by_role("button", name="移除").click()
    await expect(rows).to_have_count(2)
    await page.get_by_role("button", name="撤销").click()
    await expect(rows).to_have_count(3)
    await context.close()


async def test_empty_in_english(lovia_web: Any, script: list[Any], browser: Any) -> None:
    served = await lovia_web("bookmarks", ENTRY)
    context = await browser.new_context(locale="en-US", viewport={"width": 1000, "height": 600})
    page = await context.new_page()
    await page.goto(f"{served.url}/?view=bookmarks", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')
    await expect(view.get_by_role("heading", name="Saved messages show up here")).to_be_visible()
    await expect(page.get_by_role("link", name="Bookmarks")).to_be_visible()
    await _shot(page, "0-empty-light")
    await context.close()
