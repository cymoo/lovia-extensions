"""The pet on lovia web's page, in a real browser. Skipped without Playwright
and Chromium; ``PET_SHOTS=<dir>`` keeps a screenshot of each state."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from lovia.testing import call, text

playwright = pytest.importorskip("playwright.async_api")
expect = playwright.expect

REMOVE = call("shell", {"command": "rm -rf build"})
CORNER = {"x": 40, "y": 300, "right": False, "bottom": True}


@pytest.fixture
async def browser() -> AsyncIterator[Any]:
    async with playwright.async_playwright() as driver:
        try:
            chromium = await driver.chromium.launch()
        except playwright.Error as exc:
            pytest.skip(f"no Chromium for Playwright: {str(exc).splitlines()[0]}")
        yield chromium
        await chromium.close()


@pytest.fixture
async def served(lovia_web: Any) -> Any:
    web = await lovia_web()
    (web.workspace / "build").mkdir()
    return web


@pytest.fixture
async def begin(served: Any, script: list[Any]) -> AsyncIterator[Callable[..., Awaitable[str]]]:
    """``await begin("Title", *turns)``: a run in a new chat of that title,
    left going; the chat's id."""
    going: list[asyncio.Task[Any]] = []

    async def start(title: str, *turns: Any, session: str | None = None) -> str:
        script.extend(turns)
        begun: asyncio.Future[str] = asyncio.get_running_loop().create_future()

        async def follow() -> None:
            body = {"message": title} | ({"session_id": session} if session else {})
            async with served.client.stream("POST", "/api/chat/stream", json=body) as run:
                async for line in run.aiter_lines():
                    if line.startswith("data:") and not begun.done():
                        begun.set_result(json.loads(line[5:])["session_id"])

        going.append(asyncio.create_task(follow()))
        return await asyncio.wait_for(begun, 10)

    yield start
    for task in going:
        task.cancel()
    await asyncio.gather(*going, return_exceptions=True)


@pytest.fixture
def until() -> Callable[..., Awaitable[None]]:
    async def wait(done: Callable[[], bool]) -> None:
        for _ in range(500):
            if done():
                return
            await asyncio.sleep(0.02)
        raise AssertionError("it never came")

    return wait


async def _open(browser: Any, served: Any, path: str = "", **options: Any) -> Any:
    stored = options.pop("stored", {})
    clock = options.pop("clock", False)
    events = options.pop("events", True)
    options.setdefault("viewport", {"width": 1440, "height": 860})
    options.setdefault("locale", "en-US")
    context = await browser.new_context(**options)
    page = await context.new_page()
    page.errors = []
    page.on("pageerror", lambda exc: page.errors.append(str(exc)))
    if clock:
        await page.clock.install()
    if not events:  # the browser gives up on the stream, and the page polls
        await page.route("**/api/events", lambda route: route.fulfill(status=204))
    if stored:
        # Once: a reload must find what the pet itself kept.
        await context.add_init_script(
            f"if (!sessionStorage.seeded) {{ sessionStorage.seeded = 1;"
            f" Object.assign(localStorage, {json.dumps(stored)}); }}"
        )
    await page.goto(f"{served.url}/?token={served.token}{path}", wait_until="domcontentloaded")
    await page.evaluate("lovia.ready")
    return page


async def _shot(page: Any, name: str) -> None:
    if folder := os.environ.get("PET_SHOTS"):
        await page.wait_for_timeout(250)  # the page's own fades
        await page.screenshot(path=os.path.join(folder, f"{name}.png"))


def _pet(page: Any, pose: str) -> Any:
    return page.locator(f'.pet[data-pose="{pose}"]')


async def _drag(page: Any, dx: float, dy: float) -> None:
    box = await page.locator(".pet-cat").bounding_box()
    x, y = box["x"] + 34, box["y"] + 34
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + dx, y + dy, steps=4)
    await page.mouse.up()


async def _inside(page: Any) -> dict[str, float]:
    box = await page.locator(".pet").bounding_box()
    size = page.viewport_size
    assert box["x"] >= 8 and box["y"] >= 8, box
    assert box["x"] + box["width"] <= size["width"] - 8, box
    assert box["y"] + box["height"] <= size["height"] - 8, box
    return dict(box)


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_another_chat_waits_and_a_click_goes_to_its_card(
    browser: Any, served: Any, script: list[Any], begin: Any, scheme: str
) -> None:
    script.append(text("\n\n".join(f"Line {n} of the report." for n in range(80))))
    here = (await served.client.post("/api/chat", json={"message": "Weekly report"})).json()
    page = await _open(browser, served, f"&session={here['session_id']}", color_scheme=scheme)
    await expect(_pet(page, "idle")).to_be_visible()
    await expect(page.locator(".pet-say")).to_be_hidden()
    await _shot(page, f"{scheme}-1-idle")

    other = await begin("Tidy up", REMOVE, text("Removed."))
    await expect(_pet(page, "wait")).to_be_visible()
    await expect(page.locator(".pet-say")).to_have_text("“Tidy up” needs your approval")
    await expect(page.get_by_role("button", name="Pet: “Tidy up” needs")).to_be_visible()
    await _shot(page, f"{scheme}-2-waits")

    await page.locator(".pet-cat").click()
    await page.wait_for_url(f"**session={other}")
    allow = page.get_by_role("button", name="Approve", exact=True)
    await expect(allow).to_be_in_viewport()
    # On screen now: the card says it, the cat only keeps its paw up.
    await expect(page.locator(".pet-say")).to_be_hidden()
    await expect(_pet(page, "wait")).to_be_visible()
    await _shot(page, f"{scheme}-3-at-the-card")

    await allow.click()
    await expect(_pet(page, "done")).to_be_visible()
    await _shot(page, f"{scheme}-4-done")
    await expect(_pet(page, "idle")).to_be_visible(timeout=8000)
    assert page.errors == []


async def test_a_click_returns_to_the_card_of_the_chat_on_screen(
    browser: Any, served: Any, script: list[Any], begin: Any
) -> None:
    script.append(text("\n\n".join(f"Line {n} of the report." for n in range(80))))
    chat = (await served.client.post("/api/chat", json={"message": "Report"})).json()["session_id"]
    page = await _open(browser, served, f"&session={chat}")
    await begin("Now tidy up", REMOVE, text("Removed."), session=chat)
    allow = page.get_by_role("button", name="Approve", exact=True)
    await expect(allow).to_be_in_viewport()
    await page.mouse.move(700, 300)
    await page.mouse.wheel(0, -4000)
    await expect(allow).not_to_be_in_viewport()
    await page.locator(".pet-cat").click()
    await expect(allow).to_be_in_viewport()

    # Behind a view the card is out of sight: the bubble says so.
    await page.evaluate(
        "lovia.registerView('blank', { title: 'Blank', render() {} }); lovia.openView('blank')"
    )
    await expect(page.locator(".pet-say")).to_have_text("“Report” needs your approval")
    await page.locator(".pet-say").click()
    await expect(allow).to_be_in_viewport()
    assert page.errors == []


async def test_working_then_a_failure_that_stays_until_seen(
    browser: Any, served: Any, begin: Any, gated: Any
) -> None:
    page = await _open(browser, served)
    gate = gated(ValueError("the model broke"))
    failed = await begin("Sort the invoices", gate)
    await expect(_pet(page, "run")).to_be_visible()
    await _shot(page, "light-run")
    gate.open()
    await expect(_pet(page, "fail")).to_be_visible()
    await expect(page.locator(".pet-say")).to_have_text("“Sort the invoices” failed")
    await _shot(page, "light-fail")
    await page.locator(".pet-say").click()
    await page.wait_for_url(f"**session={failed}")
    await expect(_pet(page, "idle")).to_be_visible()
    assert page.errors == []


async def test_several_chats_wait_and_a_tasks_card_is_in_its_main_chat(
    browser: Any, served: Any, script: list[Any], begin: Any
) -> None:
    page = await _open(browser, served)
    # The chat's next turn and the task's race for the two calls: both wait.
    main = await begin(
        "Clean the house", call("spawn_subagent", {"prompt": "clean"}), REMOVE, REMOVE
    )
    say = page.locator(".pet-say")
    for _ in range(200):
        runs = (await served.client.get("/api/runs")).json()
        if sum(bool(run["waits_on"]) for run in runs) == 2:
            break
        await asyncio.sleep(0.05)
    # Two runs, one chat.
    await expect(say).to_have_text("“Clean the house” needs your approval")
    await begin("Pick a city", call("ask_human", {"question": "Which?"}), text("ok"))
    await expect(say).to_have_text("2 chats wait for you")
    await say.click()
    await page.wait_for_url(f"**session={main}")
    await expect(say).to_have_text("“Pick a city” asks you something")
    assert page.errors == []


async def test_an_answer_that_comes_late_is_dropped(
    browser: Any, served: Any, begin: Any, gated: Any, until: Any
) -> None:
    page = await _open(browser, served)
    await expect(_pet(page, "idle")).to_be_visible()
    held: list[tuple[Any, Any]] = []
    holding = True

    async def runs(route: Any) -> None:
        answer = await route.fetch()
        if holding and await answer.json():  # it says a run goes on
            held.append((route, answer))
        else:
            await route.fulfill(response=answer)

    await page.route("**/api/runs", runs)
    gate = gated(text("Done."))
    await begin("Sort the invoices", gate)
    await until(lambda: len(held) >= 2)  # the page's own, and the pet's
    holding = False
    gate.open()
    await expect(_pet(page, "done")).to_be_visible()
    for route, answer in held:
        await route.fulfill(response=answer)
    await expect(_pet(page, "idle")).to_be_visible(timeout=8000)
    assert page.errors == []


async def test_it_stays_where_it_was_put_and_in_the_window(browser: Any, served: Any) -> None:
    page = await _open(browser, served)
    pet = page.locator(".pet")
    start = await _inside(page)
    await _drag(page, -700, -400)
    put = await _inside(page)
    assert put["x"] == pytest.approx(start["x"] - 700, abs=1)
    assert put["y"] == pytest.approx(start["y"] - 400, abs=1)
    assert await page.evaluate("JSON.parse(localStorage['pet:corner']).right") is False

    await page.reload(wait_until="domcontentloaded")
    await expect(pet).to_be_visible()
    assert await _inside(page) == pytest.approx(put, abs=1)

    # Past the edge it stops at the edge, and a smaller window keeps it in.
    await _drag(page, 3000, 3000)
    await _inside(page)
    await _drag(page, -3000, -200)
    await _inside(page)
    await page.set_viewport_size({"width": 800, "height": 420})
    await _inside(page)
    await page.set_viewport_size({"width": 1440, "height": 860})

    await page.locator(".pet-cat").click(button="right")
    await _shot(page, "light-menu")
    await page.get_by_role("button", name="Back to the corner").click()
    assert await _inside(page) == pytest.approx(start, abs=1)
    assert await page.evaluate("localStorage.getItem('pet:corner')") is None
    assert page.errors == []


async def test_a_drag_is_no_click(browser: Any, served: Any, begin: Any) -> None:
    page = await _open(browser, served)
    await begin("Tidy up", REMOVE, text("Removed."))
    await expect(_pet(page, "wait")).to_be_visible()
    url = page.url
    await _drag(page, -300, -200)
    await expect(page.locator(".pet-say")).to_be_visible()
    assert page.url == url


async def test_hidden_until_the_command_brings_it_back(browser: Any, served: Any) -> None:
    page = await _open(browser, served)
    pet = page.locator(".pet")
    await page.locator(".pet-cat").click(button="right")
    await page.get_by_role("button", name="Hide").click()
    await expect(pet).to_have_count(0)
    await page.get_by_role("button", name="Undo").click()
    await expect(pet).to_be_visible()

    await page.locator(".pet-cat").click(button="right")
    await page.keyboard.press("Escape")
    await expect(page.locator(".pet-menu")).to_be_hidden()
    await page.locator(".pet-cat").click(button="right")
    await page.get_by_role("button", name="Hide").click()
    await page.reload(wait_until="domcontentloaded")
    await page.evaluate("lovia.ready")
    await expect(pet).to_have_count(0)
    prompt = page.locator("#prompt")
    await prompt.fill("/pet")
    await prompt.press("Enter")
    await expect(pet).to_be_visible()
    assert await page.evaluate("localStorage.getItem('pet:hidden')") is None
    assert page.errors == []


async def test_stroked_then_too_much_and_woken(browser: Any, served: Any) -> None:
    page = await _open(browser, served, clock=True)
    cat = page.locator(".pet-cat")
    await cat.click()
    await expect(_pet(page, "pet")).to_be_visible()
    await expect(page.get_by_role("button", name="Pet: Nothing to do")).to_be_visible()
    await _shot(page, "light-pet")
    await page.clock.run_for(2000)
    await expect(_pet(page, "idle")).to_be_visible()

    await page.clock.run_for(3000)
    for _ in range(5):
        await cat.click()
    await expect(_pet(page, "back")).to_be_visible()
    await _shot(page, "light-back")
    await page.clock.run_for(3500)
    await expect(_pet(page, "idle")).to_be_visible()

    await page.clock.run_for(11 * 60_000)
    await expect(_pet(page, "sleep")).to_be_visible()
    await cat.click()
    await expect(_pet(page, "yawn")).to_be_visible()
    await _shot(page, "light-yawn")
    await page.clock.run_for(1500)
    await expect(_pet(page, "idle")).to_be_visible()
    assert page.errors == []


async def test_it_dangles_while_it_is_dragged(browser: Any, served: Any) -> None:
    page = await _open(browser, served)
    box = await page.locator(".pet-cat").bounding_box()
    await page.mouse.move(box["x"] + 34, box["y"] + 34)
    await page.mouse.down()
    await expect(_pet(page, "idle")).to_be_visible()
    await page.mouse.move(box["x"] - 200, box["y"] - 200, steps=6)
    await expect(_pet(page, "held")).to_be_visible()
    await _shot(page, "light-held")
    await page.mouse.up()
    await expect(page.locator('.pet-landed[data-pose="idle"]')).to_be_visible()
    await expect(page.locator(".pet-landed")).to_have_count(0)
    assert page.errors == []


@pytest.mark.parametrize("side", ["right", "left"])
async def test_a_ball_from_the_menu_is_caught(browser: Any, served: Any, side: str) -> None:
    stored = {"pet:corner": json.dumps(CORNER)} if side == "left" else {}
    page = await _open(browser, served, stored=stored)
    await page.locator(".pet-cat").click(button="right")
    await page.get_by_role("button", name="Throw a ball of yarn").click()
    await expect(page.locator(".pet-menu")).to_be_hidden()
    await expect(_pet(page, "ball")).to_be_visible()
    # It comes from the page's middle, whichever side the cat is on.
    cat = await page.locator(".pet-cat").bounding_box()
    ball = await page.locator(".pet-ball circle").bounding_box()
    assert (ball["x"] < cat["x"]) == (side == "right")
    await page.wait_for_timeout(1250)
    await _shot(page, f"light-ball-{side}")
    await expect(_pet(page, "hug")).to_be_visible()
    await _shot(page, f"light-hug-{side}")
    await expect(_pet(page, "idle")).to_be_visible()
    assert page.errors == []


async def test_no_play_while_a_chat_waits(browser: Any, served: Any, begin: Any) -> None:
    page = await _open(browser, served, clock=True)
    cat = page.locator(".pet-cat")
    ball = page.get_by_role("button", name="Throw a ball of yarn")
    await cat.click(button="right")
    await ball.click()
    await expect(_pet(page, "ball")).to_be_visible()
    other = await begin("Tidy up", REMOVE, text("Removed."))
    await expect(_pet(page, "wait")).to_be_visible()

    await cat.click(button="right")
    await expect(page.get_by_role("button", name="Another cat")).to_be_focused()
    await expect(ball).to_be_hidden()
    await page.keyboard.press("Escape")
    box = await cat.bounding_box()
    await page.mouse.move(box["x"] + 34, box["y"] + 34)
    await page.mouse.down()
    await page.mouse.move(box["x"] - 200, box["y"] - 200, steps=4)
    await expect(page.locator('.pet-dragging[data-pose="wait"]')).to_be_visible()
    await page.mouse.up()
    await expect(page.locator(".pet-landed")).to_have_count(0)
    await cat.click()
    await page.wait_for_url(f"**session={other}")
    assert page.errors == []


async def test_a_run_that_finishes_ends_its_play(
    browser: Any, served: Any, begin: Any, gated: Any
) -> None:
    page = await _open(browser, served)
    gate = gated(text("Done."))
    await begin("Sort the invoices", gate)
    await expect(_pet(page, "run")).to_be_visible()
    await page.locator(".pet-cat").click(button="right")
    await page.get_by_role("button", name="Throw a ball of yarn").click()
    await expect(_pet(page, "ball")).to_be_visible()
    gate.open()
    await expect(_pet(page, "done")).to_be_visible(timeout=2500)
    assert page.errors == []


async def test_another_cat_is_kept(browser: Any, served: Any) -> None:
    page = await _open(browser, served, stored={"pet:look": '"a dog"'})
    cat = page.locator(".pet-cat")
    drawing = page.locator(".pet-body > svg").nth(1)  # its body and head
    first = await drawing.inner_html()
    await cat.click(button="right")
    other = page.get_by_role("button", name="Another cat")
    seen = {first}
    for n in range(1, 6):
        await other.click()
        seen.add(await drawing.inner_html())
        await _shot(page, f"look-{n}")
    assert len(seen) == 6
    last = await drawing.inner_html()
    await page.reload(wait_until="domcontentloaded")
    await expect(_pet(page, "idle")).to_be_visible()
    assert await drawing.inner_html() == last
    await cat.click(button="right")
    await other.click()  # after the last, the first
    assert await drawing.inner_html() == first
    assert page.errors == []


async def test_its_eyes_follow_the_pointer_when_it_is_near(browser: Any, served: Any) -> None:
    page = await _open(browser, served)
    await expect(_pet(page, "idle")).to_be_visible()
    box = await page.locator(".pet-cat").bounding_box()
    eyes = page.locator(".pet-eyes")
    await page.mouse.move(box["x"] - 150, box["y"] + 34)
    await expect(eyes).to_have_attribute("style", "--look-x: -1.00; --look-y: 0.00;")
    await page.mouse.move(box["x"] + 34, box["y"] - 200)
    await expect(eyes).to_have_attribute("style", "--look-x: 0.00; --look-y: -1.00;")
    await page.mouse.move(300, 100)
    await expect(eyes).to_have_attribute("style", "--look-x: 0.00; --look-y: 0.00;")
    assert page.errors == []


async def test_still_with_reduced_motion(browser: Any, served: Any, begin: Any) -> None:
    moving = "document.querySelector('.pet').getAnimations({ subtree: true }).length"
    page = await _open(browser, served, reduced_motion="reduce")
    await expect(_pet(page, "idle")).to_be_visible()
    assert await page.evaluate(moving) == 0
    await page.locator(".pet-cat").click()
    await expect(_pet(page, "pet")).to_be_visible()
    assert await page.evaluate(moving) == 0
    await expect(_pet(page, "idle")).to_be_visible()
    await begin("Tidy up", REMOVE, text("Removed."))
    await expect(_pet(page, "wait")).to_be_visible()
    assert await page.evaluate(moving) == 0
    await _shot(page, "light-reduced")

    page = await _open(browser, served)
    await expect(_pet(page, "wait")).to_be_visible()
    assert await page.evaluate(moving) > 0


async def test_at_rest_it_asks_nothing_then_sleeps(browser: Any, served: Any) -> None:
    page = await _open(browser, served, clock=True)
    await expect(_pet(page, "idle")).to_be_visible()
    moved = await page.evaluate(
        """() => document.querySelector('.pet').getAnimations({ subtree: true }).flatMap(
          (a) => a.effect.getKeyframes().flatMap((k) => Object.keys(k)))"""
    )
    assert set(moved) - {"offset", "easing", "composite", "computedOffset"} == {"transform"}
    asked: list[str] = []
    page.on("request", lambda req: asked.append(req.url))
    await page.clock.run_for(9 * 60_000)
    await expect(_pet(page, "idle")).to_be_visible()
    await page.clock.run_for(2 * 60_000)
    await expect(_pet(page, "sleep")).to_be_visible()
    await _shot(page, "light-sleep")
    assert [url for url in asked if "/api/runs" in url or "/api/sessions" in url] == []
    stored = await page.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('pet'))")
    assert stored == []  # nothing until it is moved or hidden


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_on_a_phone(browser: Any, served: Any, begin: Any, scheme: str) -> None:
    page = await _open(
        browser,
        served,
        viewport={"width": 390, "height": 800},
        is_mobile=True,
        has_touch=True,
        color_scheme=scheme,
        locale="zh-CN",
    )
    docked = page.locator('[data-part="topbar-actions"] > .pet-docked')
    await expect(docked).to_be_visible()
    box = await docked.bounding_box()
    assert (box["width"], box["height"]) == (30, 30)
    await _shot(page, f"{scheme}-phone-idle")
    await page.locator(".pet-cat").tap()
    await expect(_pet(page, "pet")).to_be_visible()
    other = await begin("整理文件", REMOVE, text("好了"))
    await expect(_pet(page, "wait")).to_be_visible()
    await expect(page.locator(".pet-say")).to_be_hidden()
    await expect(page.get_by_role("button", name="宠物: 「整理文件」等你批准")).to_be_visible()
    await _shot(page, f"{scheme}-phone")
    await page.locator(".pet-cat").tap()
    await page.wait_for_url(f"**session={other}")
    await _shot(page, f"{scheme}-phone-card")

    # Pressed and held, it opens its menu, and letting go doesn't close it.
    touch = await page.context.new_cdp_session(page)
    box = await docked.bounding_box()
    at = {"x": box["x"] + 15, "y": box["y"] + 15}
    await touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [at]})
    await expect(page.get_by_role("button", name="隐藏", exact=True)).to_be_visible()
    await touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    await expect(page.get_by_role("button", name="回到角落")).to_be_hidden()
    await expect(page.get_by_role("button", name="扔毛线球")).to_be_hidden()
    await expect(page.get_by_role("button", name="换一只")).to_be_visible()
    await _shot(page, f"{scheme}-phone-menu")
    await page.get_by_role("button", name="隐藏", exact=True).tap()
    await expect(page.locator(".pet")).to_have_count(0)
    assert await page.evaluate("document.documentElement.scrollWidth") <= 390
    assert page.errors == []


async def test_where_the_page_polls_it_follows_the_chat_on_screen(
    browser: Any, served: Any, script: list[Any], gated: Any
) -> None:
    page = await _open(browser, served, events=False)
    gate = gated(text("Done."))
    script.append(gate)
    await page.evaluate("lovia.send('Sort the invoices')")
    await expect(_pet(page, "run")).to_be_visible()
    gate.open()
    await expect(_pet(page, "done")).to_be_visible()
    await expect(_pet(page, "idle")).to_be_visible(timeout=8000)
    assert page.errors == []


async def test_a_long_title_is_cut_short(browser: Any, served: Any, begin: Any) -> None:
    page = await _open(browser, served)
    await begin("Go through every folder in the house and tidy it", REMOVE, text("ok"))
    await expect(page.locator(".pet-say")).to_have_text(
        "“Go through every folder…” needs your approval"
    )
    box = await page.locator(".pet-say").bounding_box()
    assert box["height"] < 90
    # The bubble keeps off the composer.
    composer = await page.locator("#composer .lv-composer-inner").bounding_box()
    assert box["x"] >= composer["x"] + composer["width"]


async def test_no_room_beside_the_composer_puts_it_in_the_top_bar(
    browser: Any, served: Any
) -> None:
    page = await _open(browser, served, viewport={"width": 1100, "height": 760})
    await expect(page.locator('[data-part="topbar-actions"] > .pet-docked')).to_be_visible()
    await page.set_viewport_size({"width": 1500, "height": 760})
    await expect(page.locator("body > .pet:not(.pet-docked)")).to_be_visible()
    await page.set_viewport_size({"width": 1100, "height": 760})
    await expect(page.locator(".pet-docked")).to_be_visible()
    # Put somewhere, it stays there.
    page = await _open(
        browser,
        served,
        viewport={"width": 1100, "height": 760},
        stored={"pet:corner": json.dumps(CORNER)},
    )
    await expect(page.locator("body > .pet:not(.pet-docked)")).to_be_visible()
    assert page.errors == []
