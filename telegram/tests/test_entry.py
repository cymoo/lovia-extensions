from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import lovia_telegram


def test_it_needs_the_lovia_its_readmes_name(host: Any) -> None:
    assert host.extra == ["lovia[web]>=0.9.492"]
    assert host.readmes == {"README.md": {"0.9.492"}, "README-zh.md": {"0.9.492"}}


async def test_the_bots_client_takes_lovias_network_settings() -> None:
    from lovia_telegram.bridge import new_http_client

    async with new_http_client() as client:
        assert client.timeout.connect == 15.0


def test_the_package_lists_no_lovia() -> None:
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["dependencies"] == []
    assert project["name"] == "lovia-telegram"
    assert project["version"] == lovia_telegram.__version__
    assert project["entry-points"]["lovia.web.extensions"] == {
        "telegram": "lovia_telegram:extension"
    }
