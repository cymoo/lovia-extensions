"""The palettes in a real browser. The page tests are skipped without
Playwright and Chromium; ``THEMES_SHOTS=<dir>`` keeps a screenshot of a chat
in every palette, light and dark, and of Settings → Appearance."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import pytest
from lovia.testing import call, text

playwright = pytest.importorskip("playwright.async_api")

ENTRY = "lovia_themes:extension"
PALETTES = ["folio", "tide", "contrast"]
#: Their names on the page, by language: lovia's own first.
NAMES = {
    "en": ["Default", "Folio", "Tide", "Contrast"],
    "zh": ["默认", "书页", "潮汐", "高对比"],
}
#: Tokens a palette sets; "default" must give every one of them back as it was.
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


async def _palette(page: Any) -> str | None:
    return await page.evaluate("document.documentElement.getAttribute('data-lv-palette')")


async def _open_appearance(page: Any, tab: str = "Appearance") -> Any:
    """Settings → Appearance; its row of palette cards."""
    await page.click("#settings-btn")
    await page.get_by_role("tab", name=tab, exact=True).click()
    return page.locator(".lv-settings-row:has(.lv-palette-pic) [role=radiogroup]")


async def _pick(cards: Any, palette: str) -> None:
    await cards.locator(f'.lv-look-choice[data-value="{palette}"]').click()
    want = "null" if palette == "default" else f"'{palette}'"
    await cards.page.wait_for_function(
        f"document.documentElement.getAttribute('data-lv-palette') === {want}"
    )


async def test_a_palette_is_picked_in_appearance_and_default_gives_lovia_back(
    lovia_web: Any, browser: Any
) -> None:
    served = await lovia_web("themes", ENTRY)
    page = await browser.new_page(viewport={"width": 1100, "height": 760}, locale="en-US")
    await page.goto(served.url, wait_until="domcontentloaded")
    await page.evaluate("window.lovia.ready")
    own = await _tokens(page)

    cards = await _open_appearance(page)
    await playwright.expect(cards.locator(".lv-theme-card-name")).to_have_text(NAMES["en"])
    # Each card is drawn in its palette's own colours, light and dark.
    half = '.lv-look-choice[data-value="folio"] .lv-palette-half'
    bg = "(el) => getComputedStyle(el).getPropertyValue('--lv-bg').trim()"
    assert await cards.locator(f'{half}[data-theme="light"]').evaluate(bg) == "#f7f2e7"
    assert await cards.locator(f'{half}[data-theme="dark"]').evaluate(bg) == "#1d1915"

    await _pick(cards, "folio")
    assert (await _tokens(page))["--lv-bg"] == "#f7f2e7"
    await page.reload(wait_until="domcontentloaded")
    await page.evaluate("window.lovia.ready")
    assert await _palette(page) == "folio"
    assert (await _tokens(page))["--lv-bg"] == "#f7f2e7"

    cards = await _open_appearance(page)
    await _pick(cards, "default")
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
async def test_every_palette_reads(
    lovia_web: Any, script: list[Any], browser: Any, scheme: str
) -> None:
    served = await lovia_web("themes", ENTRY)
    lang = "en" if scheme == "light" else "zh"
    context = await browser.new_context(
        color_scheme=scheme,
        viewport={"width": 1280, "height": 1120},
        locale="en-US" if lang == "en" else "zh-CN",
    )
    page = await context.new_page()
    await page.goto(served.url, wait_until="domcontentloaded")
    await page.evaluate("window.lovia.ready")
    await _seed(page, served, script)

    for palette in ["default", *PALETTES]:
        await page.evaluate(
            "(id) => localStorage.setItem('lovia-appearance', JSON.stringify("
            "id === 'default' ? {} : { palette: id }))",
            palette,
        )
        await page.reload(wait_until="domcontentloaded")
        await page.evaluate("window.lovia.ready")
        await page.locator(".lv-approval").wait_for()
        await page.evaluate(OPEN_UP)
        await page.mouse.move(0, 0)
        if os.environ.get("THEMES_SHOTS"):
            await page.wait_for_timeout(800)  # the messages' fade-in
        await _shot(page, f"chat-{palette}-{scheme}")
        if palette == "default":
            continue  # lovia's own colours are lovia's business
        floor = 7 if palette == "contrast" else 4.5
        for what, sel in READS.items():
            ratios = await page.evaluate(CONTRAST, sel)
            assert ratios, f"{what}: nothing matched {sel}"
            assert min(ratios) >= floor, f"{palette} {scheme}: {what} at {min(ratios)}:1"

    cards = await _open_appearance(page, "Appearance" if lang == "en" else "外观")
    await playwright.expect(cards.locator(".lv-theme-card-name")).to_have_text(NAMES[lang])
    await _pick(cards, "tide")
    await page.mouse.move(0, 0)
    await _shot(page, f"appearance-{scheme}")
    await context.close()
