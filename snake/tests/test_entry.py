"""The entry point: the lovia it needs, and the page it adds to ``lovia web``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import lovia_snake
import pytest

STATIC = Path(lovia_snake.__file__).parent / "static"


def test_it_needs_the_lovia_its_readmes_name(host: Any) -> None:
    assert host.extra == ["lovia[web]>=0.9.446"]
    assert host.readmes == {"README.md": {"0.9.446"}, "README-zh.md": {"0.9.446"}}


def test_the_package_lists_no_dependencies() -> None:
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["name"] == "lovia-snake"
    assert project["dependencies"] == []
    assert project["version"] == lovia_snake.__version__
    assert project["entry-points"]["lovia.web.extensions"] == {"snake": "lovia_snake:extension"}


async def test_lovia_web_loads_it_and_serves_its_page(lovia_web: Any) -> None:
    client = (await lovia_web()).client
    rows = {row["id"]: row for row in (await client.get("/api/extensions")).json()["extensions"]}
    assert rows["snake"]["status"] == "running", rows["snake"]
    assert rows["snake"]["version"] == lovia_snake.__version__

    page = await client.get("/")
    assert page.status_code == 200
    assert "/ext/snake/static/view.js" in page.text

    for name in ("view.js", "ui.js", "snake.css"):
        served = await client.get(f"/ext/snake/static/{name}")
        assert served.status_code == 200, name
        assert served.content == (STATIC / name).read_bytes()
    script = await client.get("/ext/snake/static/view.js")
    assert "javascript" in script.headers["content-type"]
