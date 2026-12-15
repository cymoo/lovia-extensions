from __future__ import annotations

from pathlib import Path

import lovia
import pytest
from lovia import UserError

import lovia_telegram


def test_an_older_lovia_is_refused_with_the_version_it_needs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lovia, "__version__", "0.9.442")
    with pytest.raises(UserError) as refused:
        lovia_telegram.extension(None)  # type: ignore[arg-type]
    assert "0.9.442" in str(refused.value)
    assert _NEEDED in (refused.value.hint or "")


_NEEDED = ".".join(map(str, lovia_telegram.REQUIRES_LOVIA))


@pytest.mark.parametrize("version", [_NEEDED, "0.9.500", "0.10.0", "1.0.0", "1.0.0rc1"])
def test_this_lovia_and_newer_pass(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    monkeypatch.setattr(lovia, "__version__", version)
    lovia_telegram._check_lovia()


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
