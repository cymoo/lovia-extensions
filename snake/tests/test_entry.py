"""The entry point: the lovia it needs, and the page it adds to ``lovia web``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import lovia
import lovia_snake
import pytest
from fastapi.testclient import TestClient
from lovia.exceptions import UserError

STATIC = Path(lovia_snake.__file__).parent / "static"


def test_an_older_lovia_is_refused_with_the_version_it_needs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lovia, "__version__", "0.9.442")
    with pytest.raises(UserError) as refused:
        lovia_snake.extension(None)  # type: ignore[arg-type]
    assert "0.9.442" in str(refused.value)
    assert _NEEDED in (refused.value.hint or "")


_NEEDED = ".".join(map(str, lovia_snake.REQUIRES_LOVIA))


@pytest.mark.parametrize("version", [_NEEDED, "0.9.500", "0.10.0", "1.0.0", "1.0.0rc1"])
def test_this_lovia_and_newer_pass(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    monkeypatch.setattr(lovia, "__version__", version)
    lovia_snake._check_lovia()


def test_the_package_lists_no_dependencies() -> None:
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["name"] == "lovia-snake"
    assert project["dependencies"] == []
    assert project["version"] == lovia_snake.__version__
    assert project["entry-points"]["lovia.web.extensions"] == {"snake": "lovia_snake:extension"}


def test_lovia_web_loads_it_and_serves_its_page(lovia_web: Any) -> None:
    with TestClient(lovia_web(), base_url="http://localhost") as client:
        rows = {row["id"]: row for row in client.get("/api/extensions").json()}
        assert rows["snake"]["status"] == "running", rows["snake"]
        assert rows["snake"]["version"] == lovia_snake.__version__

        page = client.get("/")
        assert page.status_code == 200
        assert "/ext/snake/static/view.js" in page.text

        for name in ("view.js", "ui.js", "snake.css"):
            served = client.get(f"/ext/snake/static/{name}")
            assert served.status_code == 200, name
            assert served.content == (STATIC / name).read_bytes()
        assert "javascript" in client.get("/ext/snake/static/view.js").headers["content-type"]
