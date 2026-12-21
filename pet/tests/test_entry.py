"""The entry point: the lovia it needs, and the script it adds to ``lovia web``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import lovia_pet

STATIC = Path(lovia_pet.__file__).parent / "static"


def test_it_needs_the_lovia_its_readmes_name(host: Any) -> None:
    assert host.extra == ["lovia[web]>=1.3.2"]
    assert host.readmes == {"README.md": {"1.3.2"}, "README-zh.md": {"1.3.2"}}


def test_the_package_lists_no_dependencies() -> None:
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["name"] == "lovia-pet"
    assert project["dependencies"] == []
    assert project["version"] == lovia_pet.__version__
    assert project["entry-points"]["lovia.web.extensions"] == {"pet": "lovia_pet:extension"}


async def test_lovia_web_loads_it_and_serves_its_script(lovia_web: Any) -> None:
    client = (await lovia_web()).client
    rows = {row["id"]: row for row in (await client.get("/api/extensions")).json()["extensions"]}
    assert rows["pet"]["status"] == "running", rows["pet"]
    assert rows["pet"]["version"] == lovia_pet.__version__

    page = await client.get("/")
    assert "/ext/pet/static/pet.js" in page.text
    assert "/ext/pet/static/pet.css" in page.text
    for name in ("pet.js", "cat.js", "looks.js", "mood.js", "play.js", "pet.css"):
        served = await client.get(f"/ext/pet/static/{name}")
        assert served.status_code == 200, name
        assert served.content == (STATIC / name).read_bytes()
