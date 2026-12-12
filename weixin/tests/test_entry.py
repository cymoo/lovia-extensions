from __future__ import annotations

import lovia
import pytest
from lovia.exceptions import UserError

import lovia_weixin


def test_an_older_lovia_is_refused_with_the_version_it_needs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lovia, "__version__", "0.9.441")
    with pytest.raises(UserError) as refused:
        lovia_weixin.extension(None)  # type: ignore[arg-type]
    assert "0.9.441" in str(refused.value)
    assert _NEEDED in (refused.value.hint or "")


_NEEDED = ".".join(map(str, lovia_weixin.REQUIRES_LOVIA))


@pytest.mark.parametrize("version", [_NEEDED, "0.9.500", "0.10.0", "1.0.0", "1.0.0rc1"])
def test_this_lovia_and_newer_pass(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    monkeypatch.setattr(lovia, "__version__", version)
    lovia_weixin._check_lovia()


def test_the_package_lists_no_lovia() -> None:
    from pathlib import Path

    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    names = [d.split(">")[0].split("=")[0].split("[")[0].strip() for d in project["dependencies"]]
    assert set(names) == {"cryptography", "segno"}
    assert project["version"] == lovia_weixin.__version__
    assert project["entry-points"]["lovia.web.extensions"] == {"weixin": "lovia_weixin:extension"}
