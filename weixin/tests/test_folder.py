"""Where new WeChat chats work: ``/ext/weixin/folder`` over the bridge's own
folder (``lovia.web.bridge``), which sends the chats there."""

from __future__ import annotations

from pathlib import Path
from typing import Any


async def test_the_folder_is_one_the_page_lists(lovia_web: Any, tmp_path: Path) -> None:
    served = await lovia_web("weixin", "lovia_weixin:extension")
    (tmp_path / "other").mkdir()
    res = await served.client.post("/api/workspaces", json={"path": str(tmp_path / "other")})
    assert res.status_code == 200, res.text

    got = (await served.client.get("/ext/weixin/folder")).json()
    assert got["folder"] is None  # lovia's own until one is picked
    own = next(f for f in got["folders"] if f["kind"] == "default")
    other = next(f for f in got["folders"] if f["name"] == "other")
    assert own["name"] == "workspace"

    res = await served.client.post("/ext/weixin/folder", json={"root": str(tmp_path)})
    assert res.status_code == 400  # not on the page's list
    res = await served.client.post("/ext/weixin/folder", json={"root": other["root"]})
    assert res.json()["folder"] == other["root"]
    res = await served.client.post("/ext/weixin/folder", json={"root": own["root"]})
    assert res.json()["folder"] is None
