from __future__ import annotations

import re
from pathlib import Path
from typing import Any

PALETTES = ["folio", "tide", "contrast"]
SHEET = Path(__file__).parents[1] / "src" / "lovia_themes" / "static" / "themes.css"


def _block(selector: str) -> dict[str, str]:
    """The tokens the sheet's block for ``selector`` sets, with their values."""
    block = re.search(re.escape(selector) + r" \{(.*?)\}", SHEET.read_text("utf-8"), re.S)
    assert block, selector
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block.group(1)))


def test_dark_sets_again_every_colour_light_sets() -> None:
    # The sheet is outside lovia's layer: a light colour it sets would beat
    # lovia's own dark one. A var() follows the mode by itself.
    for palette in PALETTES:
        light = _block(f'[data-lv-palette="{palette}"]')
        dark = _block(f'[data-theme="dark"][data-lv-palette="{palette}"]')
        missing = {k for k, v in light.items() if not v.startswith("var(")} - dark.keys()
        assert not missing, (palette, missing)


async def test_the_page_links_the_sheet_and_imports_the_script(lovia_web: Any) -> None:
    served = await lovia_web()
    rows = {
        row["id"]: row for row in (await served.client.get("/api/extensions")).json()["extensions"]
    }
    assert rows["themes"]["status"] == "running", rows
    assert "/ext/themes/static/themes.css" in (await served.client.get("/")).text
    sheet = (await served.client.get("/ext/themes/static/themes.css")).text
    for palette in PALETTES:
        assert f'[data-theme="dark"][data-lv-palette="{palette}"]' in sheet
    script = (await served.client.get("/ext/themes/static/themes.js")).text
    assert "registerPalette(" in script


def test_it_needs_the_lovia_its_readmes_name(host: Any) -> None:
    assert host.extra == ["lovia[web]>=0.9.457"]
    assert host.readmes == {"README.md": {"0.9.457"}, "README-zh.md": {"0.9.457"}}
