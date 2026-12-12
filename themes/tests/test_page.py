"""The themes in a real browser. The page tests are skipped without
Playwright and Chromium; ``THEMES_SHOTS=<dir>`` keeps a screenshot of a chat
in every theme, light and dark, and of the picker."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import pytest
from lovia.testing import call, text

playwright = pytest.importorskip("playwright.async_api")

ENTRY = "lovia_themes:extension"
THEMES = ["folio", "tide", "contrast"]
#: Tokens a theme sets; "lovia" must give every one of them back as it was.
TOKENS = ["--lv-bg", "--lv-surface-2", "--lv-ink", "--lv-muted", "--lv-accent", "--lv-border"]

ANSWER = """Found it: the tax was added per item, then rounded each time.

```python
def total(items: list[float], tax: float = 0.2) -> float:
    # Sum first, then add the tax once.
    return round(sum(items) * (1 + tax), 2)
```

| File | Change | Lines |
| --- | --- | --- |
| `cart.py` | one rounding, at the end | +3 −5 |
| `tests/test_cart.py` | a case with 3 items | +12 |

Run `pytest -q` to check it, or see the [rounding notes](https://example.com).
"""

# The contrast of an element's text on what it is drawn over, read off the page.
CONTRAST = """(sel) => {
  const parse = (c) => {
    const m = c.match(/[\\d.]+/g).map(Number);
    return c.startsWith('color(') ? [m[0] * 255, m[1] * 255, m[2] * 255, m[3] ?? 1]
      : [m[0], m[1], m[2], m[3] ?? 1];
  };
  const lum = ([r, g, b]) => {
    const f = (v) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const ground = (el) => {
    for (; el; el = el.parentElement) {
      const c = parse(getComputedStyle(el).backgroundColor);
      if (c[3] > 0.9) return c;
    }
    return parse(getComputedStyle(document.body).backgroundColor);
  };
  return [...document.querySelectorAll(sel)].map((el) => {
    const [a, b] = [lum(parse(getComputedStyle(el).color)), lum(ground(el))];
    return Math.round(((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)) * 100) / 100;
  });
}"""

# The tool steps opened, a file's content showing, the chat from its top.
OPEN_UP = """() => {
  const steps = document.querySelectorAll('[data-part=activity], [data-tool=read_file]');
  for (const d of steps) d.open = true;
  document.querySelector('[data-part=turn]').scrollIntoView();
}"""

#: What must read, and how well: WCAG AA for text (AAA in Contrast).
READS = {
    "answer": ".lv-turn .lv-body p",
    "table": ".lv-turn .lv-body td",
    "code": ".lv-turn .lv-body pre code span",
    "inline code": ".lv-turn .lv-body :not(pre) > code",
    "link": ".lv-turn .lv-body a",
    "bubble": ".lv-bubble",
    "chat in the sidebar": ".lv-session-item .lv-session-title",
    "approval": ".lv-approval-head",
    "tool steps": "[data-part=activity] > summary span",
    "tool card": "[data-part=tool] > summary span",
}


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
    if folder := os.environ.get("THEMES_SHOTS"):  # Playwright makes the folder
        await page.screenshot(path=os.path.join(folder, f"{name}.png"))


async def _tokens(page: Any) -> dict[str, str]:
    return await page.evaluate(
        "(names) => Object.fromEntries(names.map((n) => "
        "[n, getComputedStyle(document.documentElement).getPropertyValue(n).trim()]))",
        TOKENS,
    )


async def _pack(page: Any) -> str | None:
    return await page.evaluate("document.documentElement.getAttribute('data-lv-pack')")


async def _pick(page: Any, theme: str) -> None:
    """Click a theme's card and wait out the cross-fade it starts."""
    await page.locator(f'.themes-card[data-theme-id="{theme}"]').click()
    want = "null" if theme == "lovia" else f"'{theme}'"
    await page.wait_for_function(
        f"document.documentElement.getAttribute('data-lv-pack') === {want}"
    )


async def test_a_pick_holds_across_a_reload_and_lovia_gives_its_own_back(
    lovia_web: Any, browser: Any
) -> None:
    served = await lovia_web("themes", ENTRY)
    page = await browser.new_page(viewport={"width": 1100, "height": 760})
    await page.goto(served.url, wait_until="domcontentloaded")
    await page.evaluate("window.lovia.ready")
    own = await _tokens(page)

    await page.fill("#prompt", "/theme")
    await page.keyboard.press("Enter")
    await _pick(page, "folio")
    assert (await _tokens(page))["--lv-bg"] == "#f7f2e7"

    await page.reload(wait_until="domcontentloaded")
    await page.evaluate("window.lovia.ready")
    assert await _pack(page) == "folio"
    assert (await _tokens(page))["--lv-bg"] == "#f7f2e7"
    await page.evaluate("window.lovia.openView('themes')")
    current = page.locator(".themes-card[data-current]")
    assert await current.get_attribute("data-theme-id") == "folio"

    await _pick(page, "lovia")
    assert await _tokens(page) == own
    await page.reload(wait_until="domcontentloaded")
    await page.evaluate("window.lovia.ready")
    assert await _pack(page) is None
    assert await _tokens(page) == own


async def _seed(page: Any, served: Any, script: list[Any]) -> None:
    """A chat with tool cards, an answer with code and a table, and an
    approval card waiting on the user."""
    (served.workspace / "cart.py").write_text("def total(items):\n    ...\n", "utf-8")
    script += [
        call("list_files", {"path": "."}, call_id="c1"),
        call("read_file", {"path": "cart.py"}, call_id="c2"),
        text(ANSWER),
        call("shell", {"command": "rm -rf build && pytest -q"}, call_id="c3"),
    ]
    await page.fill("#prompt", "Why is the cart total off by a cent?")
    await page.keyboard.press("Enter")
    await page.locator(".lv-turn .lv-body table").wait_for()
    await page.fill("#prompt", "Clean the build and run the tests")
    await page.keyboard.press("Enter")
    await page.locator(".lv-approval").wait_for()


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_every_theme_reads(
    lovia_web: Any, script: list[Any], browser: Any, scheme: str
) -> None:
    served = await lovia_web("themes", ENTRY)
    context = await browser.new_context(
        color_scheme=scheme,
        viewport={"width": 1280, "height": 1120},
        locale="en-US" if scheme == "light" else "zh-CN",
    )
    page = await context.new_page()
    await page.goto(served.url, wait_until="domcontentloaded")
    await page.evaluate("window.lovia.ready")
    await _seed(page, served, script)

    for theme in ["lovia", *THEMES]:
        await page.evaluate(
            "(id) => id === 'lovia' ? localStorage.removeItem('lovia-themes')"
            " : localStorage.setItem('lovia-themes', id)",
            theme,
        )
        await page.reload(wait_until="domcontentloaded")
        await page.evaluate("window.lovia.ready")
        await page.locator(".lv-approval").wait_for()
        await page.evaluate(OPEN_UP)
        await page.mouse.move(0, 0)
        if os.environ.get("THEMES_SHOTS"):
            await page.wait_for_timeout(800)  # the messages' fade-in
        await _shot(page, f"chat-{theme}-{scheme}")
        if theme == "lovia":
            continue  # lovia's own colours are lovia's business
        floor = 7 if theme == "contrast" else 4.5
        for what, sel in READS.items():
            ratios = await page.evaluate(CONTRAST, sel)
            assert ratios, f"{what}: nothing matched {sel}"
            assert min(ratios) >= floor, f"{theme} {scheme}: {what} at {min(ratios)}:1"

    await page.evaluate("window.lovia.openView('themes')")
    await page.locator(".themes-card").first.wait_for()
    await page.locator('.themes-card[data-theme-id="tide"]').click()
    await page.mouse.move(0, 0)
    await page.wait_for_timeout(300)  # the cross-fade
    await _shot(page, f"picker-{scheme}")
    await context.close()
