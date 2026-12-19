"""The Run inspector in a real browser, light and dark, over a chat that went
through every state it shows. Skipped without Playwright and Chromium;
``INSPECTOR_SHOTS=<dir>`` keeps a screenshot of each state."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

playwright = pytest.importorskip("playwright.async_api")
expect = playwright.expect

MODEL = "claude-sonnet-4-5"
TEST_FILE = "\n".join(
    f"def test_upload_{n}(client, tmp_path):\n    assert client.put(f'/files/{n}').ok\n"
    for n in range(40)
)
SOURCE = "\n".join(
    f"def step_{n}(chunk):\n    return send(chunk, retries={n})\n" for n in range(30)
)
FOUND = (
    "原因找到了：`test_upload_17` 用的临时目录和 `test_upload_3` 是同一个，两个测试并行时"
    "会互相删掉对方的分片。把 `tmp_path` 换成每个测试自己的目录就不会再偶发失败。"
)
LONG = "先说改动的第一处：`step_3` 里的重试次数原来写死成 3。" + "接着看下一处改动。" * 300
SUMMARY = (
    "## Session intent\n排查并修复上传测试的偶发失败。\n"
    "## Current state\n已定位到共用临时目录，改动讲到一半。\n"
    "## Key facts & decisions\n- test_upload_17 与 test_upload_3 共用 tmp_path\n"
    "## Artifacts\n- tests/test_upload.py\n- upload.py\n"
    "## Constraints & preferences\n- 先讲清楚改动再跑测试\n"
    "## Next steps\n- 把剩下的改动讲完"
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
    if folder := os.environ.get("INSPECTOR_SHOTS"):  # Playwright makes the folder
        await page.wait_for_timeout(150)  # hover and focus transitions
        await page.screenshot(path=os.path.join(folder, f"{name}.png"), full_page=True)


def _config(home: Path) -> None:
    """Settings → Models: one model, with the window its bars are drawn
    against. The test server answers it with the script."""
    path = home / "config.json"
    config = json.loads(path.read_text("utf-8"))
    config["models"] = [
        {
            "id": "sonnet",
            "name": "Claude Sonnet",
            "model": f"anthropic:{MODEL}",
            "api_key": "sk-test-0000000000",
            "context_window": 200_000,
        }
    ]
    config["roles"]["chat"] = "sonnet"
    path.write_text(json.dumps(config), "utf-8")


async def _story(web: Any, script: list[Any], turn: Any) -> str:
    """A chat whose runs took a tool approval, an answer cut at max_tokens, a
    retry, and a request over the window that a compaction made fit."""
    workspace = web.served.workspace
    (workspace / "tests").mkdir()
    (workspace / "tests" / "test_upload.py").write_text(TEST_FILE, "utf-8")
    (workspace / "upload.py").write_text(SOURCE, "utf-8")
    (workspace / ".pytest_cache").mkdir()
    script += [
        turn.called("read_file", {"path": "tests/test_upload.py"}, 12_410, 96, 0, 12_410),
        turn.called("read_file", {"path": "upload.py"}, 14_950, 88, 12_410),
        turn.called("shell", {"command": "rm -rf .pytest_cache"}, 17_300, 64, 14_950),
        turn.said(FOUND, 17_820, 512, 17_300),
    ]
    chat = await web.approving("上传测试偶尔会失败，帮我看看是哪里的问题")
    await web.client.patch(f"/api/sessions/{chat}", json={"title": "修复上传测试的偶发失败"})
    script += [
        turn.called("read_file", {"path": "upload.py"}, 18_900, 72, 17_820),
        turn.busy(),
        turn.said(LONG, 21_400, 8_192, 18_900, finish="length"),
    ]
    await web.chat("好，按你说的改，改完把每一处改动讲一遍", chat)
    script += [
        turn.overflow(),
        turn.said(SUMMARY, 9_000, 300),
        turn.called("read_file", {"path": "upload.py"}, 8_640, 80, 4_100),
        turn.said("剩下的改动都在 `step_9` 之后，只是把重试次数改成了参数。", 10_300, 240, 8_640),
    ]
    await web.chat("继续讲完", chat)
    return chat


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_the_page(
    lovia_web: Any,
    inspected: Any,
    script: list[Any],
    turn: Any,
    gated: Any,
    until: Any,
    browser: Any,
    tmp_path: Path,
    scheme: str,
) -> None:
    _config(tmp_path / "home")
    web = type(inspected)(await lovia_web())  # a restart: on that model
    script.model.model = MODEL  # type: ignore[attr-defined]
    context = await browser.new_context(
        color_scheme=scheme, locale="zh-CN", viewport={"width": 1100, "height": 820}
    )
    page = await context.new_page()
    home = f"{web.served.url}/?token={web.served.token}"
    view = page.locator('[data-part="view"]')

    # 1. No chat on screen: where to start.
    await page.goto(f"{home}&view=inspector", wait_until="domcontentloaded")
    await expect(view.locator(".inspector-line")).to_have_text(
        "先打开一个对话，再点某条消息下的「检查」。"
    )
    await expect(view.locator(".inspector-foot")).to_contain_text("保留 7 天")
    await _shot(page, f"1-no-chat-{scheme}")

    # 2. Paused: a chat's run leaves nothing; the page says why, and resumes.
    await view.get_by_role("button", name="更多").click()
    await view.get_by_role("menuitem", name="暂停记录").click()
    await expect(view.locator(".inspector-line.paused")).to_contain_text("记录已暂停")
    script.append(turn.said("好的。", 900, 12))
    quiet = await web.chat("先不用记这一条")
    await page.goto(f"{home}&session={quiet}&view=inspector", wait_until="domcontentloaded")
    await expect(view.get_by_role("heading", name="这个对话还没有记录")).to_be_visible()
    await view.get_by_role("button", name="更多").click()
    await expect(view.locator(".inspector-menu-foot")).to_contain_text("/ 200 MB · 保留 7 天")
    await expect(view.get_by_role("menuitem", name="清除这个对话的记录")).to_be_disabled()
    await _shot(page, f"2-paused-empty-{scheme}")
    await view.get_by_role("menuitem", name="继续记录").click()
    await expect(view.locator(".inspector-line.paused")).to_have_count(0)

    # 3. From a message in the chat: the action opens its first call.
    chat = await _story(web, script, turn)
    await page.goto(f"{home}&session={chat}", wait_until="domcontentloaded")
    asked = page.locator('[data-part="turn"][data-role="user"]').first
    await asked.hover()
    action = asked.locator('[data-action="inspector"]')
    await expect(action).to_have_attribute("aria-label", "检查")
    await _shot(page, f"3-action-{scheme}")
    await action.click()
    groups = view.locator(".inspector-group")
    await expect(groups).to_have_count(3)
    await expect(groups.first).to_have_class("inspector-group on")
    await expect(groups.first.locator("h2")).to_have_text(
        "你：上传测试偶尔会失败，帮我看看是哪里的问题"
    )
    rows = view.locator(".inspector-call")
    await expect(rows).to_have_count(9)
    await expect(rows.first).to_have_attribute("aria-current", "true")
    await expect(view.locator(".inspector-chat")).to_have_text("修复上传测试的偶发失败")
    await expect(view.locator(".inspector-call-detail h2")).to_contain_text("第 1 次调用")
    await expect(groups.first.locator(".inspector-decision")).to_have_text("shell 已允许")

    # The arrow keys move the pick and the focus together; the call left
    # behind, still under the pointer, does not look picked.
    await rows.first.press("ArrowDown")
    await expect(rows.nth(1)).to_have_attribute("aria-current", "true")
    await rows.nth(1).click()
    await rows.nth(1).press("ArrowDown")
    await expect(rows.nth(2)).to_have_attribute("aria-current", "true")
    await expect(rows.nth(2)).to_be_focused()
    await expect(rows.nth(1)).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    assert [await rows.nth(n).get_attribute("tabindex") for n in range(3)] == ["-1", "-1", "0"]

    # From a reply that took several calls: the one that wrote its end.
    await page.goto(f"{home}&session={chat}", wait_until="domcontentloaded")
    reply = page.locator('[data-part="turn"][data-role="assistant"]').first
    await reply.hover()
    await reply.locator('[data-action="inspector"]').click()
    await expect(rows.nth(3)).to_have_attribute("aria-current", "true")
    await expect(groups.first).to_have_class("inspector-group on")

    # 4. A normal call: what it added to the one before, one entry opened.
    sent = view.locator(".inspector-sent")
    metrics = view.locator(".inspector-metrics > div > span")
    await expect(metrics).to_contain_text(
        ["输入 17,820", "缓存 97%", "输出 512", "上下文 9%", "秒"]
    )
    await expect(view.locator(".inspector-metrics .warn")).to_have_count(0)
    await expect(view.locator(".inspector-banner")).to_have_count(0)
    await expect(sent.locator(".inspector-fold")).to_contain_text("5 条与上一次相同")
    await expect(sent.locator('[data-state="new"] .inspector-row-label')).to_have_text(
        ["调用 shell", "shell 的结果"]
    )
    await expect(sent.locator('[data-state="system"] .inspector-tag')).to_have_text("未变")
    await sent.locator('[data-state="new"]').first.locator("button").click()
    await expect(sent.locator(".inspector-body pre")).to_contain_text("rm -rf .pytest_cache")
    await expect(view.locator(".inspector-returned")).to_have_text(
        f"模型返回 {len(FOUND)} 字文本 · 结束：正常"
    )
    await _shot(page, f"4-normal-{scheme}")

    # The tools open to their names; the schemas are one more click.
    tools = sent.locator('[data-state="tools"]')
    await tools.locator(".inspector-row-head").click()
    await expect(tools.locator(".inspector-names")).to_contain_text("read_file, ")
    await expect(tools.locator("pre")).to_have_count(0)
    await _shot(page, f"14-tools-{scheme}")
    await tools.get_by_role("button", name="显示全部").click()
    await expect(tools.locator("pre")).to_contain_text("read_file")
    await tools.locator(".inspector-row-head").click()
    # Its tag stands under the system prompt's, with no size beside it.
    edges = [
        (await sent.locator(f'[data-state="{row}"] .inspector-tag').bounding_box())["x"]
        + (await sent.locator(f'[data-state="{row}"] .inspector-tag').bounding_box())["width"]
        for row in ("system", "tools")
    ]
    assert abs(edges[0] - edges[1]) < 0.5

    # Unchanged entries open in place, and each to its text.
    await sent.locator(".inspector-fold").click()
    await expect(sent.locator('[data-state="same"]')).to_have_count(5)
    await sent.locator('[data-state="same"]').nth(2).locator("button").click()
    await expect(sent.locator('[data-state="same"] .inspector-body pre')).to_contain_text(
        "def test_upload_0"
    )
    await sent.locator('[data-state="same"]').nth(2).get_by_role("button", name="显示全部").click()
    await _shot(page, f"5-expanded-{scheme}")

    # 5. Retried, then cut at max_tokens.
    await rows.nth(5).click()
    await expect(view.locator(".inspector-banner")).to_have_text("回答在 max_tokens 处被截断。")
    await expect(view.locator(".inspector-metrics .warn")).to_contain_text(
        ["输出 8,192", "重试 1 次（529 Overloaded）"]
    )
    await expect(rows.nth(5).locator(".inspector-dot.on")).to_have_attribute(
        "title", "回答被截断 · 重试过"
    )
    # A bar is drawn against the chat's largest request: this one.
    await expect(rows.nth(5).locator(".inspector-bar-fill")).to_have_attribute(
        "style", re.compile(r"width: ?100%")
    )
    await expect(rows.nth(0).locator(".inspector-bar-fill")).to_have_attribute(
        "style", re.compile(r"width: ?[3-9]\d\.")
    )
    await _shot(page, f"6-truncated-{scheme}")

    # 6. Over the window, then the compacted request that missed the cache.
    await rows.nth(6).click()
    await expect(rows.nth(6)).to_contain_text("超出窗口")
    await expect(view.locator(".inspector-banner")).to_have_text(
        "这次请求超出了模型窗口，随后压缩重发。"
    )
    await expect(view.locator(".inspector-returned")).to_have_text("没有返回：请求超出了模型窗口。")
    await expect(metrics.first).to_have_text("超出窗口")
    await _shot(page, f"7-overflow-{scheme}")
    await expect(groups.nth(2).locator(".inspector-decision")).to_contain_text("压缩 ")
    await rows.nth(6).press("ArrowDown")
    await expect(view.locator(".inspector-banner")).to_contain_text(
        "从第 1 条起与上一次不同，缓存只命中了 47%：压缩替换了"
    )
    summary = sent.locator('[data-state="replaced"]')
    await expect(summary.locator(".inspector-row-label")).to_contain_text("摘要，替换第 1–")
    await expect(summary.locator(".inspector-row-label")).to_contain_text("花了 9,300 token")
    await summary.locator("button").click()
    await expect(summary.locator(".inspector-body pre")).to_contain_text("已定位到共用临时目录")
    await _shot(page, f"8-cache-miss-{scheme}")

    # "Show in chat" lands on what the call produced.
    await view.get_by_role("button", name="在对话中查看").click()
    await expect(page.locator('[data-part="turn"][data-role="user"]').last).to_be_visible()
    assert await page.evaluate("window.lovia.state.view") is None

    # 7. A run still going: its open call, then each thing it does, without a
    # reload.
    gate = gated(turn.called("read_file", {"path": "upload.py"}, 11_200, 60, read=10_300))
    last = gated(turn.said("跑完了，40 个测试都通过。", 11_900, 60, read=11_200))
    script += [gate, last]
    running = asyncio.create_task(web.chat("再跑一遍测试确认", chat))
    await until(lambda: gate.reached)
    await page.goto(f"{home}&session={chat}&view=inspector", wait_until="domcontentloaded")
    await expect(rows).to_have_count(10)
    await expect(rows.last).to_contain_text("进行中")
    await expect(rows.last).to_have_attribute("aria-current", "true")
    await expect(groups.last.locator("h2")).to_have_text("你：再跑一遍测试确认")
    await expect(view.locator(".inspector-metrics")).to_have_text("进行中")
    await expect(view.locator(".inspector-returned")).to_have_text("在等模型返回…")
    await _shot(page, f"9-running-{scheme}")
    # The run goes on to its next call: it is listed, in view at the end of
    # the column, and the call being read stays.
    column = view.locator(".inspector-left")
    await column.evaluate("el => { el.style.maxHeight = '160px'; el.scrollTop = 1e6; }")
    gate.open()
    await expect(rows).to_have_count(11)
    assert not running.done()
    await expect(rows.last).to_contain_text("进行中")
    await expect(rows.last).to_be_in_viewport()
    await expect(rows.nth(9)).to_have_attribute("aria-current", "true")
    await expect(metrics.first).to_have_text("输入 11,200")
    await _shot(page, f"16-followed-{scheme}")
    # Scrolled up, the column stays where it is.
    await column.evaluate("el => { el.scrollTop = 0; }")
    last.open()
    await running
    await expect(rows.last.locator(".inspector-bar")).to_be_visible()
    assert await column.evaluate("el => el.scrollTop") == 0

    # Once the run has ended, the page asks no more.
    polls: list[str] = []
    page.on("request", lambda r: polls.append(r.url) if r.url.endswith("/mark") else None)
    await page.wait_for_timeout(2_500)
    assert polls == []

    # 8. An entry whose text is no longer kept says so.
    db = sqlite3.connect(web.served.data / "inspector.db")
    with db:
        db.execute("DELETE FROM blobs WHERE kind = 'tool_result'")
    db.close()
    await page.reload(wait_until="domcontentloaded")
    await expect(view.locator('.inspector-row[data-state="new"]').last).to_contain_text(
        "已过保留期"
    )
    await _shot(page, f"10-gone-{scheme}")

    # Asked for a message whose calls are not in the record: no other call
    # stands in for them, and the list still picks one.
    here = f"{home}&session={chat}&view=inspector/{chat}"
    await page.goto(f"{here}/run-before-the-record/0", wait_until="domcontentloaded")
    await expect(view.locator(".inspector-right .inspector-line")).to_contain_text(
        "这条消息的调用没有记录"
    )
    await expect(rows).to_have_count(11)
    await expect(view.locator('.inspector-call[aria-current="true"]')).to_have_count(0)
    await _shot(page, f"13-unrecorded-{scheme}")
    await rows.nth(1).click()
    await expect(view.locator(".inspector-call-detail h2")).to_contain_text("第 2 次调用")
    await expect(view.locator(".inspector-right .inspector-line")).to_have_count(0)

    # 9. On a phone: the calls above the one picked.
    await page.set_viewport_size({"width": 390, "height": 844})
    await page.goto(here, wait_until="domcontentloaded")
    await expect(view.locator(".inspector-call-detail")).to_be_visible()
    await _shot(page, f"11-phone-{scheme}")

    # 10. Clearing the chat's record empties the page.
    await view.get_by_role("button", name="更多").click()
    await view.get_by_role("menuitem", name="清除这个对话的记录").click()
    await expect(view.get_by_role("heading", name="这个对话还没有记录")).to_be_visible()

    # 11. The chat is deleted while its page is open, and for a link to it later.
    await page.set_viewport_size({"width": 1100, "height": 820})
    assert (await web.client.delete(f"/api/sessions/{chat}")).status_code == 200
    await expect(view.locator(".inspector-line")).to_have_text("这个对话已删除。")
    await expect(view.get_by_role("heading", name="这个对话还没有记录")).to_have_count(0)
    await page.goto(f"{home}&view=inspector/{chat}", wait_until="domcontentloaded")
    await expect(view.locator(".inspector-line")).to_have_text("这个对话已删除。")
    await expect(view.locator(".inspector-chat")).to_have_count(0)
    await _shot(page, f"15-deleted-{scheme}")
    await context.close()


async def test_a_task_chat_in_english(
    inspected: Any, script: list[Any], turn: Any, until: Any, browser: Any
) -> None:
    """A background task is a chat of its own, inspected from its own
    messages."""
    done = turn.said("9", 5_000, 20)
    script += [turn.called("spawn_subagent", {"prompt": "Count the files here"}, 6_000, 40)]
    script += [done, done]  # the chat's next turn and the task's, whichever asks first
    parent = await inspected.chat("Have a task count the files")

    def chats() -> list[str]:
        db = sqlite3.connect(inspected.served.data / "inspector.db")
        try:
            return [row[0] for row in db.execute("SELECT DISTINCT session_id FROM calls")]
        finally:
            db.close()

    await until(lambda: len(chats()) == 2 and not script)
    (task,) = [session_id for session_id in chats() if session_id != parent]
    await until(lambda: _settled(inspected, task))

    context = await browser.new_context(locale="en-US", viewport={"width": 1000, "height": 700})
    page = await context.new_page()
    served = inspected.served
    await page.goto(
        f"{served.url}/?token={served.token}&view=inspector/{task}", wait_until="domcontentloaded"
    )
    view = page.locator('[data-part="view"]')
    await expect(view.locator(".inspector-group h2")).to_have_text("Count the files here")
    await expect(view.locator(".inspector-call-detail h2")).to_have_text(
        "“Count the files here” · call 1"
    )
    await expect(view.locator(".inspector-metrics > div > span")).to_contain_text(
        ["Input 5,000", "Cached 0%", "Output 20"]
    )
    await expect(view.locator(".inspector-returned")).to_have_text(
        "The model returned 1 char of text · ended: normally"
    )
    await expect(view.locator(".inspector-foot")).to_contain_text("on this machine only")
    await _shot(page, "12-task-en")
    await context.close()


async def _settled(inspected: Any, session_id: str) -> bool:
    return all(c["status"] == "ok" for c in await inspected.calls(session_id))
