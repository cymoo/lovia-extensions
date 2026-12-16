from __future__ import annotations

from typing import Any

import pytest

import lovia_weixin


def test_it_needs_the_lovia_its_readmes_name(host: Any) -> None:
    assert host.extra == ["lovia[web]>=0.9.478"]
    assert host.readmes == {"README.md": {"0.9.478"}, "README-zh.md": {"0.9.478"}}


def test_the_package_lists_no_lovia() -> None:
    from pathlib import Path

    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    names = [d.split(">")[0].split("=")[0].split("[")[0].strip() for d in project["dependencies"]]
    assert set(names) == {"cryptography", "segno"}
    assert project["version"] == lovia_weixin.__version__
    assert project["entry-points"]["lovia.web.extensions"] == {"weixin": "lovia_weixin:extension"}
