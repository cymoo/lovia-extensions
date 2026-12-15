"""The Usage page in a real browser, light and dark, over a month of runs.
Skipped without Playwright and Chromium; ``USAGE_SHOTS=<dir>`` keeps a
screenshot of each state."""

from __future__ import annotations

import dataclasses
import json
import os
import random
import sqlite3
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from lovia import Usage
from lovia.testing import text

playwright = pytest.importorskip("playwright.async_api")
expect = playwright.expect

DAY = 86_400
MODELS = [
    {"id": "sonnet", "name": "Claude Sonnet", "model": "anthropic:claude-sonnet-4-5"},
    {"id": "mini", "name": "GPT-5 mini", "model": "openai:gpt-5-mini"},
    {"id": "deepseek", "name": "DeepSeek V3", "model": "openai:deepseek-chat"},
]
#: The name a run record gives each profile's model.
NAMES = {m["id"]: m["model"].split(":", 1)[1] for m in MODELS}
#: Seeded chats: title, model id (None: records from before lovia named the
#: model), runs, typical prompt size, tasks' runs.
SEEDED = [
    ("重构支付模块的错误处理", "sonnet", 26, 160_000, 9),
    ("周报：数据看板改版", "sonnet", 14, 90_000, 0),
    ("Migrate CI to GitHub Actions", "sonnet", 11, 120_000, 4),
    ("论文摘要翻译", "deepseek", 18, 30_000, 0),
    ("旅行计划：京都五日", "mini", 9, 12_000, 0),
    ("SQL 慢查询排查", "deepseek", 7, 45_000, 2),
    ("家里路由器设置", "mini", 5, 8_000, 0),
    ("读书笔记整理", "mini", 4, 15_000, 0),
    ("Release notes for v2.3", "sonnet", 3, 40_000, 0),
    ("写一封请假邮件", None, 2, 3_000, 0),
    ("给猫起名字", None, 1, 1_500, 0),
    ("Rust 生命周期问题", "sonnet", 3, 60_000, 0),
]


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
    if folder := os.environ.get("USAGE_SHOTS"):  # Playwright makes the folder
        await page.screenshot(path=os.path.join(folder, f"{name}.png"), full_page=True)


def _config(home: Path) -> None:
    """Settings → Models: the three, the chat on Sonnet. The test server
    answers each with the script."""
    path = home / "config.json"
    config = json.loads(path.read_text("utf-8"))
    config["models"] = [{**m, "api_key": "sk-test-0000000000"} for m in MODELS]
    config["roles"]["chat"] = "sonnet"
    path.write_text(json.dumps(config), "utf-8")


def _usage(rng: random.Random, prompt: int, model: str | None) -> dict[str, int]:
    turns = rng.randint(1, 9)
    inp = int(prompt * turns * rng.uniform(0.5, 1.4))
    share = {"deepseek": 0.55, "mini": 0.35}.get(model or "", 0.82)
    read = int(inp * share * rng.uniform(0.8, 1.0)) if turns > 1 else 0
    write = int(inp * 0.06) if model in (None, "sonnet") and turns > 1 else 0
    out = int(inp * rng.uniform(0.02, 0.06)) + 300
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_read_tokens": read,
        "cache_write_tokens": write,
        "total_tokens": inp + out,
    }


def _seed(db: Path, chats: dict[str, str], agent: str) -> None:
    """A month of runs straight into lovia's own run records: the seeded
    chats, the real ones (``chats``: title → id), and tasks under some."""
    rng = random.Random(7)
    now = time.time()
    conn = sqlite3.connect(db)
    with conn:
        for title, model, runs, prompt, tasks in SEEDED:
            sid = chats.get(title)
            if sid is None:
                sid = uuid.uuid4().hex
                born = now - rng.uniform(2, 29) * DAY
                conn.execute(
                    "INSERT INTO chat_sessions (id, title, agent, created_at, updated_at, model)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (sid, title, agent, born, born, model),
                )
            else:
                conn.execute("UPDATE chat_sessions SET model = ? WHERE id = ?", (model, sid))
            task = uuid.uuid4().hex
            if tasks:
                conn.execute(
                    "INSERT INTO chat_sessions (id, title, agent, created_at, updated_at,"
                    " parent_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (task, f"{title} · task", agent, now - 20 * DAY, now - 20 * DAY, sid),
                )
            for n in range(runs + tasks):
                at = now - rng.betavariate(1.2, 2.2) * 30 * DAY
                conn.execute(
                    "INSERT INTO chat_runs (id, session_id, agent, source, status,"
                    " started_at, finished_at, usage_json, model)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex,
                        task if n >= runs else sid,
                        agent,
                        f"subagent:{task}" if n >= runs else "user",
                        "completed",
                        at - rng.uniform(20, 600),
                        at,
                        json.dumps(_usage(rng, prompt, model)),
                        NAMES.get(model or ""),
                    ),
                )
    conn.close()


async def _real_chat(served: Any, script: list[Any], title: str, message: str) -> str:
    usage = Usage(input_tokens=48_000, output_tokens=2_100, cache_read_tokens=36_000)
    script.append(dataclasses.replace(text("好的，我们一步步来。"), usage=usage))
    res = await served.client.post("/api/chat", json={"message": message})
    assert res.status_code == 200, res.text
    sid = res.json()["session_id"]
    await served.client.patch(f"/api/sessions/{sid}", json={"title": title})
    return sid


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_the_page(
    lovia_web: Any,
    script: list[Any],
    browser: Any,
    tmp_path: Path,
    scheme: str,
) -> None:
    home = tmp_path / "home"
    await lovia_web()
    _config(home)
    served = await lovia_web()  # a restart: on those models
    context = await browser.new_context(
        color_scheme=scheme,
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        viewport={"width": 1100, "height": 900},
    )
    page = await context.new_page()
    await page.goto(f"{served.url}/?token={served.token}&view=usage", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')

    # 1. Nothing yet: what the page will show, and no period to pick.
    await expect(view.get_by_role("heading", name="用量会出现在这里")).to_be_visible()
    await expect(page.get_by_role("link", name="用量")).to_be_visible()
    assert await view.locator(".usage-periods").count() == 0
    await _shot(page, f"1-empty-{scheme}")

    # 2. A month of runs; two chats are real, so they open.
    script.model.model = NAMES["sonnet"]  # type: ignore[attr-defined]
    refactor = await _real_chat(served, script, SEEDED[0][0], "支付模块的错误处理太乱了")
    weekly = await _real_chat(served, script, SEEDED[1][0], "帮我把这周的看板改版写成周报")
    agent = (await served.client.get(f"/api/sessions/{refactor}")).json()["agent"]
    _seed(home / "lovia.db", {SEEDED[0][0]: refactor, SEEDED[1][0]: weekly}, agent)
    res = await served.client.put(
        "/ext/usage/prices",
        json={
            "currency": "$",
            "models": {
                "claude-sonnet-4-5": {
                    "input": 3,
                    "output": 15,
                    "cache_read": 0.3,
                    "cache_write": 3.75,
                },
                "gpt-5-mini": {"input": 0.25, "output": 2, "cache_read": 0.025},
            },
        },
    )
    assert res.status_code == 200, res.text
    await page.goto(f"{served.url}/?view=usage", wait_until="domcontentloaded")
    await view.get_by_role("radio", name="30 天").click()
    runs = sum(n + tasks for _, _, n, _, tasks in SEEDED) + 2
    await expect(view.locator(".usage-tile").first).to_contain_text(f"{runs} 次运行")
    month_ago = datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(days=29)
    first_day = f"{month_ago.month}月{month_ago.day}日"
    await expect(view.locator(".usage-chart svg text").filter(has_text=first_day)).to_have_count(1)
    rows = view.locator(".usage-table tbody tr")
    await expect(rows).to_have_count(4)
    await expect(rows.last).to_contain_text("未知模型")  # the runs that name no model
    await expect(view.locator("#usage-models .usage-hint")).to_contain_text("0.9.453")
    cost = view.locator(".usage-tile").nth(3)
    await expect(cost).to_contain_text("未定价")  # DeepSeek's and the unknown model's
    unpriced = await cost.inner_text()
    await expect(view.locator(".usage-chats li")).to_have_count(10)
    await expect(view.locator(".usage-more")).to_have_text("另有 2 个对话")
    first = view.locator(".usage-chat").first
    await expect(first).to_contain_text(SEEDED[0][0])
    await expect(first).to_contain_text("后台任务占")
    await page.mouse.move(700, 450)  # over the chart: its tooltip and toolbar
    await page.wait_for_timeout(300)
    await _shot(page, f"2-month-{scheme}")
    await view.locator(".usage-foot").scroll_into_view_if_needed()
    await page.mouse.move(700, 700)
    await _shot(page, f"3-chats-{scheme}")

    # 3. Prices: one more model priced; only the unknown model's are left out.
    await view.get_by_role("button", name="价格", exact=True).click()
    await expect(view.locator(".usage-prices tbody tr")).to_have_count(3)  # none to guess
    await view.get_by_label("DeepSeek V3 · 输入").fill("0.27")
    await view.get_by_label("DeepSeek V3 · 输出").fill("1.1")
    await view.get_by_label("DeepSeek V3 · 缓存读取").fill("0.07")
    await view.locator("#usage-models").scroll_into_view_if_needed()
    await _shot(page, f"4-prices-{scheme}")
    await view.get_by_role("button", name="保存").click()
    await expect(cost).not_to_have_text(unpriced)
    await expect(cost).to_contain_text("未定价")
    await expect(view.locator(".usage-table th")).to_contain_text(["费用"])

    # 4. Today, by the hour.
    await view.get_by_role("radio", name="今天").click()
    await expect(view.locator(".lv-figure-title")).to_have_text("按小时的 token")
    await view.locator("h1").scroll_into_view_if_needed()
    await _shot(page, f"5-today-{scheme}")

    # 5. A chat opens from its row; back on the page, the period is kept.
    await view.get_by_role("radio", name="7 天").click()
    await view.locator(".usage-chat").filter(has_text=SEEDED[1][0]).click()
    await expect(page.locator('[data-part="turn"][data-role="user"]')).to_contain_text("周报")
    assert await page.evaluate("window.lovia.state.sessionId") == weekly
    await page.goto(f"{served.url}/?view=usage", wait_until="domcontentloaded")
    await expect(view.get_by_role("radio", name="7 天")).to_have_attribute("aria-checked", "true")

    # 6. On a phone: two tiles a row, the table scrolls sideways.
    await page.set_viewport_size({"width": 390, "height": 844})
    await page.goto(f"{served.url}/?view=usage", wait_until="domcontentloaded")
    await expect(view.locator(".usage-chart svg").first).to_be_visible()
    await _shot(page, f"6-phone-{scheme}")
    await context.close()


async def test_english(lovia_web: Any, script: list[Any], browser: Any) -> None:
    served = await lovia_web()
    usage = Usage(input_tokens=12_000, output_tokens=800)
    script.append(dataclasses.replace(text("Sure."), usage=usage))
    await served.client.post("/api/chat", json={"message": "Hello"})
    context = await browser.new_context(locale="en-US", viewport={"width": 1000, "height": 800})
    page = await context.new_page()
    await page.goto(f"{served.url}/?token={served.token}&view=usage", wait_until="domcontentloaded")
    view = page.locator('[data-part="view"]')
    await expect(page.get_by_role("link", name="Usage")).to_be_visible()
    await expect(view.locator(".usage-tile").first).to_contain_text("12.8K")
    await expect(view.locator(".usage-tile").nth(1)).to_contain_text("No cache reported")
    await expect(view.get_by_role("button", name="Add prices")).to_be_visible()
    await context.close()
