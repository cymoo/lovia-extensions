"""The Todos page in a real browser, light and dark. Skipped without
Playwright and Chromium; ``TODOS_SHOTS=<dir>`` keeps a screenshot of each
state."""

from __future__ import annotations

import asyncio
import os
import re
import time
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import pytest
from lovia.testing import call, text

playwright = pytest.importorskip("playwright.async_api")
expect = playwright.expect

#: The class lovia web gives a message it opened a chat at, for a moment.
FLASH = re.compile(r"\blv-flash\b")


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
    if folder := os.environ.get("TODOS_SHOTS"):  # Playwright makes the folder
        await page.screenshot(path=os.path.join(folder, f"{name}.png"))


def _day(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


async def _said(served: Any, script: list[Any], title: str, message: str, **todo: Any) -> str:
    """A chat where the user says ``message`` and the assistant notes ``todo``."""
    script.extend([call("note_todo", todo), text("好的，记到待办了。")])
    res = await served.client.post("/api/chat", json={"message": message})
    assert res.status_code == 200, res.text
    session = res.json()["session_id"]
    await served.client.patch(f"/api/sessions/{session}", json={"title": title})
    return session


async def _titles_settled(served: Any, *titles: str) -> None:
    """Until the extension shows ``titles``, the ones the chats were renamed
    to: it hears of them through lovia's events."""
    for _ in range(200):
        items = (await served.client.get("/ext/todos/items")).json()["open"]
        if {t["chat"]["title"] for t in items if t["chat"]} == set(titles):
            return
        await asyncio.sleep(0.1)
    raise AssertionError("the chats' titles never reached the extension")


async def _add(served: Any, words: str, due: str | None = None, done: bool = False) -> None:
    res = await served.client.post("/ext/todos/items", json={"text": words, "due": due})
    assert res.status_code == 201, res.text
    if done:
        await served.client.patch(f"/ext/todos/items/{res.json()['id']}", json={"done": True})


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_the_page(lovia_web: Any, script: list[Any], browser: Any, scheme: str) -> None:
    served = await lovia_web()
    context = await browser.new_context(
        color_scheme=scheme, locale="zh-CN", viewport={"width": 1000, "height": 760}
    )
    page = await context.new_page()
    await page.goto(f"{served.url}/?token={served.token}&view=todos", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')
    rows = view.locator(".todos-row")

    # 1. Nothing yet: an invitation, and the add box ready to type in.
    await expect(view.get_by_role("heading", name="要做的事会出现在这里")).to_be_visible()
    await expect(page.get_by_role("link", name="待办")).to_be_visible()
    add = view.get_by_placeholder("加一件要做的事")
    await expect(add).to_be_focused()
    await _shot(page, f"1-empty-{scheme}")

    # 2. A run that notes one shows it at once: the page listens for run ends.
    budget = await _said(
        served,
        script,
        "Q4 预算复盘",
        "差旅那一栏按上季度的 80% 算。另外提醒我明天给王总回电话。",
        text="给王总回电话",
        due=_day(0),
    )
    await expect(rows.filter(has_text="给王总回电话")).to_be_visible()

    bills = await _said(
        served, script, "家里的事", "物业费这周三前得交", text="交物业费", due=_day(-2)
    )
    await _said(
        served,
        script,
        "季度报告提纲",
        "下周要交报告，帮我先列个提纲",
        text="交季度报告",
        due=_day(7),
    )
    await _said(
        served,
        script,
        "Travel plans",
        "I need to renew my passport before March",
        text="Renew my passport",
        due="2027-03-01",
    )
    await _said(
        served, script, "备份脚本", "回头我得把这个脚本改成定时跑", text="把备份脚本改成定时跑"
    )
    await _add(served, "预订年会场地", _day(3))
    await _add(served, "把发票发给财务", done=True)
    await _titles_settled(
        served, "Q4 预算复盘", "家里的事", "季度报告提纲", "Travel plans", "备份脚本"
    )
    await page.reload(wait_until="domcontentloaded")
    await expect(view.locator("section .todos-row")).to_have_count(6)  # and one done, folded

    # Grouped by day; Today's rows carry no date tag, an overdue one does.
    heads = await view.locator(".todos-group-head").all_inner_texts()
    assert [h.split()[0] for h in heads] == ["今天", "7", "以后", "未定日期", "已完成"]
    call_row = rows.filter(has_text="给王总回电话")
    assert await call_row.locator(".todos-due").count() == 0
    await expect(rows.filter(has_text="交物业费").locator(".todos-due")).to_have_text("逾期 2 天")
    await expect(call_row.locator(".todos-src-chat")).to_have_text("Q4 预算复盘")
    await expect(rows.filter(has_text="预订年会场地").locator(".todos-src")).to_contain_text(
        "自己加的"
    )
    await call_row.hover()
    await _shot(page, f"2-main-{scheme}")

    # 3. Keyboard: Enter adds; Space on a row ticks it.
    await add.fill("买一束花")
    await add.press("Enter")
    await expect(rows.filter(has_text="买一束花")).to_be_visible()
    await expect(add).to_have_value("")
    flowers = rows.filter(has_text="买一束花")
    await flowers.focus()
    await flowers.press(" ")
    await expect(view.locator("summary")).to_contain_text("已完成 2")

    # 4. Editing in place: Enter saves.
    await call_row.hover()
    await call_row.get_by_role("button", name="编辑").click()
    editor = view.locator(".todos-row.editing input[type=text]")
    await expect(editor).to_be_focused()
    await editor.fill("给王总回电话，问合同盖章的事")
    await _shot(page, f"3-editing-{scheme}")
    await editor.press("Enter")
    await expect(rows.filter(has_text="问合同盖章的事")).to_be_visible()

    # 5. Done, folded until opened.
    await view.locator("summary").click()
    await expect(rows.filter(has_text="把发票发给财务")).to_be_visible()
    await rows.filter(has_text="把发票发给财务").scroll_into_view_if_needed()
    await _shot(page, f"4-done-{scheme}")

    # 6. Delete asks nothing; the toast's Undo brings it back as it was.
    home = rows.filter(has_text="交物业费")
    await home.hover()
    await home.get_by_role("button", name="删除").click()
    await expect(home).to_have_count(0)
    await page.get_by_role("button", name="撤销").click()
    await expect(rows.filter(has_text="交物业费").locator(".todos-src-chat")).to_have_text(
        "家里的事"
    )
    await expect(page.get_by_role("button", name="撤销")).to_have_count(0)

    # 7. A row opens its chat at the message, which lovia flashes for a
    # moment; the assistant's call shows as a short card there.
    await rows.filter(has_text="问合同盖章的事").locator(".todos-text").click()
    bubble = page.locator('[data-part="turn"][data-role="user"]').filter(
        has_text="提醒我明天给王总回电话"
    )
    await expect(bubble).to_be_visible()
    assert await page.evaluate("window.lovia.state.view") is None
    assert await page.evaluate("window.lovia.state.sessionId") == budget
    await expect(bubble.locator(".lv-bubble")).to_have_class(FLASH)
    card = page.locator('[data-part="tool"][data-tool="note_todo"]')
    await expect(card).to_contain_text("记下待办：给王总回电话")
    await page.wait_for_timeout(400)  # the chat's fade-in done, the flash still on
    await _shot(page, f"5-chat-{scheme}")

    # A to-do kept before it knew its place still finds the message by its words.
    res = await served.client.post(
        "/ext/todos/items/restore",
        json={
            "id": "0ld0ne00",
            "text": "交物业费的收据存档",
            "by": "assistant",
            "created_at": time.time(),
            "session_id": bills,
            "run_id": "a-run-long-gone",
            "quote": "物业费这周三前得交",
        },
    )
    assert res.status_code == 201, res.text
    await page.goto(f"{served.url}/?view=todos", wait_until="domcontentloaded")
    await rows.filter(has_text="交物业费的收据存档").locator(".todos-text").click()
    said = page.locator('[data-part="turn"][data-role="user"]').filter(
        has_text="物业费这周三前得交"
    )
    await expect(said).to_be_visible()
    assert await page.evaluate("window.lovia.state.sessionId") == bills
    ringed = await said.evaluate(
        "el => [el, ...el.querySelectorAll('*')].some(n => n.getAnimations().length > 0)"
    )
    assert ringed

    # 8. A long list stays grouped and scrolls.
    for n in range(30):
        await _add(served, f"第 {n + 1} 件要做的事", _day(n % 40) if n % 3 else None)
    for n in range(60):
        await _add(served, f"做完的第 {n + 1} 件", done=True)
    await page.set_viewport_size({"width": 1000, "height": 1500})
    await page.goto(f"{served.url}/?view=todos", wait_until="domcontentloaded")
    await expect(view.locator("summary")).to_contain_text("已完成 62")
    await view.locator("summary").click()
    await expect(view.locator(".todos-more")).to_have_text("更早的 12 件没列出")
    await view.locator("summary").click()
    await view.locator("h1").scroll_into_view_if_needed()
    await _shot(page, f"6-long-{scheme}")
    await context.close()


async def test_english(lovia_web: Any, script: list[Any], browser: Any) -> None:
    served = await lovia_web()
    await _add(served, "Renew my passport", _day(1))
    context = await browser.new_context(locale="en-US", viewport={"width": 1000, "height": 700})
    page = await context.new_page()
    await page.goto(f"{served.url}/?token={served.token}&view=todos", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')
    await expect(page.get_by_role("link", name="Todos")).to_be_visible()
    await expect(view.locator(".todos-head p")).to_have_text("1 open · things you said you'd do")
    await expect(view.locator(".todos-due")).to_have_text("Tomorrow")
    await context.close()
