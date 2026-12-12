from __future__ import annotations

import re
from pathlib import Path
from typing import Any

THEMES = ["folio", "tide", "contrast"]
SHEET = Path(__file__).parents[1] / "src" / "lovia_themes" / "static" / "themes.css"


def _block(selector: str) -> dict[str, str]:
    """The tokens the sheet's block for ``selector`` sets, with their values."""
    block = re.search(re.escape(selector) + r" \{(.*?)\}", SHEET.read_text("utf-8"), re.S)
    assert block, selector
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block.group(1)))


def test_dark_sets_again_every_colour_light_sets() -> None:
    # The sheet is outside lovia's layer: a light colour it sets would beat
    # lovia's own dark one. A var() follows the mode by itself.
    for theme in THEMES:
        light = _block(f'[data-lv-pack="{theme}"]')
        dark = _block(f'[data-lv-pack="{theme}"][data-theme="dark"]')
        missing = {k for k, v in light.items() if not v.startswith("var(")} - dark.keys()
        assert not missing, (theme, missing)


async def test_the_page_links_the_sheet_and_imports_the_script(lovia_web: Any) -> None:
    served = await lovia_web("themes", "lovia_themes:extension")
    rows = {row["id"]: row for row in (await served.client.get("/api/extensions")).json()}
    assert rows["themes"]["status"] == "running", rows
    assert "/ext/themes/static/themes.css" in (await served.client.get("/")).text
    sheet = (await served.client.get("/ext/themes/static/themes.css")).text
    for theme in THEMES:
        assert f'[data-lv-pack="{theme}"][data-theme="dark"]' in sheet
    script = (await served.client.get("/ext/themes/static/themes.js")).text
    assert "registerView('themes'" in script
