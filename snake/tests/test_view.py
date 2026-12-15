"""The snake view in a real browser. Skipped without Playwright and Chromium;
``SNAKE_SHOTS=<dir>`` keeps a screenshot of each state, light and dark."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    with playwright.sync_playwright() as driver:
        try:
            chromium = driver.chromium.launch()
        except playwright.Error as exc:
            pytest.skip(f"no Chromium for Playwright: {str(exc).splitlines()[0]}")
        yield chromium
        chromium.close()


def _open(browser: Any, served: Any, scheme: str = "light", **options: Any) -> Any:
    options.setdefault("viewport", {"width": 1100, "height": 760})
    options.setdefault("locale", "en-US")
    context = browser.new_context(color_scheme=scheme, **options)
    context.add_init_script("localStorage.setItem('lovia-snake:best', '120')")
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.errors = errors
    page.goto(f"{served.url}/?token={served.token}&view=snake", wait_until="domcontentloaded")
    page.locator(".snake canvas").wait_for()
    return page


def _shot(page: Any, name: str) -> None:
    if folder := os.environ.get("SNAKE_SHOTS"):
        page.screenshot(path=os.path.join(folder, f"snake-{name}.png"))


def _status(page: Any) -> str:
    return page.locator(".snake-status").inner_text()


def _until(page: Any, state: str, timeout: float = 5000) -> None:
    page.locator(f'.snake-status[data-state="{state}"]').wait_for(timeout=timeout)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_play_pause_and_the_assistant_finishing(browser: Any, served: Any, scheme: str) -> None:
    page = _open(browser, served, scheme)
    page.get_by_role("link", name="Snake").wait_for()
    _until(page, "ready")
    assert _status(page) == "Press an arrow key or Space to start"
    assert page.locator(".snake-bar").inner_text().split() == ["Score", "0", "Best", "120"]
    _shot(page, f"ready-{scheme}")

    # Space starts, and pauses.
    page.keyboard.press("Space")
    _until(page, "running")
    assert "Space to pause" in _status(page)
    page.wait_for_timeout(500)
    _shot(page, f"playing-{scheme}")
    page.keyboard.press("Space")
    _until(page, "paused")
    assert _status(page).split("\n") == ["Paused", "Press Space to go on"]

    # A run finishing pauses the game and says so; the button opens its chat.
    page.keyboard.press("ArrowDown")
    _until(page, "running")
    answer = httpx.post(
        f"{served.url}/api/chat",
        json={"message": "hi"},
        headers={"Authorization": f"Bearer {served.token}"},
        timeout=30,
        trust_env=False,
    )
    assert answer.status_code == 200, answer.text
    _until(page, "notice")
    assert "The assistant is done" in _status(page)
    _shot(page, f"notice-{scheme}")
    page.get_by_role("button", name="Open the chat").click()
    page.wait_for_url(f"**/?session={answer.json()['session_id']}")
    page.get_by_text("Done.").first.wait_for()

    # The game waits, paused, for the view to open again.
    page.get_by_role("link", name="Snake").click()
    _until(page, "paused")
    assert page.errors == []


def test_closing_the_view_or_hiding_the_tab_pauses(browser: Any, served: Any) -> None:
    page = _open(browser, served)
    page.keyboard.press("ArrowUp")
    _until(page, "running")
    page.evaluate("lovia.closeView()")
    page.get_by_role("link", name="Snake").click()
    _until(page, "paused")

    page.keyboard.press("Space")
    _until(page, "running")
    page.evaluate(
        """() => {
          Object.defineProperty(document, 'hidden', { value: true, configurable: true });
          document.dispatchEvent(new Event('visibilitychange'));
        }"""
    )
    _until(page, "paused")
    assert page.errors == []


def test_the_walls_end_it_and_enter_plays_again(browser: Any, served: Any) -> None:
    page = _open(browser, served)
    page.keyboard.press("Space")  # to the right: 20 steps to the wall
    _until(page, "over")
    assert _status(page).split("\n") == ["Game over", "Press Enter or R to play again"]
    _shot(page, "over-light")
    page.keyboard.press("Enter")
    _until(page, "running")
    assert page.locator(".snake-bar b").first.inner_text() == "0"
    assert page.errors == []


def test_a_drag_steers_and_a_click_starts(browser: Any, served: Any) -> None:
    # Heading up, the wall is 8 steps away; to the right, 20.
    page = _open(browser, served)
    box = page.locator(".snake canvas").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y - 60, steps=6)
    page.mouse.up()
    started = time.monotonic()
    _until(page, "over")
    assert time.monotonic() - started < 1.6

    page.mouse.click(x, y)  # a tap plays again, to the right
    _until(page, "running")
    page.wait_for_timeout(1300)
    assert page.locator('.snake-status[data-state="running"]').count() == 1


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_on_a_phone(browser: Any, served: Any, scheme: str) -> None:
    page = _open(
        browser,
        served,
        scheme,
        viewport={"width": 390, "height": 800},
        is_mobile=True,
        has_touch=True,
        locale="zh-CN",
    )
    _until(page, "ready")
    assert _status(page) == "轻点开始，滑动转向"
    box = page.locator(".snake canvas").bounding_box()
    assert box["width"] == pytest.approx(box["height"], abs=1)  # 20×20 on a narrow screen
    assert box["width"] <= 390
    _shot(page, f"phone-{scheme}")
    page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    _until(page, "running")
    assert _status(page) == "滑动转向 · 轻点暂停"
    assert page.errors == []
