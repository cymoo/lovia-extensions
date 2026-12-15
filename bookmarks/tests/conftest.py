from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest


@pytest.fixture
def following() -> Callable[..., Any]:
    """``await following(served, session_id)``: retitles that chat, which has a
    bookmark, until the stored bookmark takes the title: the extension follows
    lovia's events. It subscribes a moment after the server starts: past
    this, a rewind is heard as an event, not found by the recheck at ``open``.
    Returns the title."""

    async def wait(served: Any, session_id: str) -> str:
        for n in range(200):
            title = f"Probe {n}"
            await served.client.patch(f"/api/sessions/{session_id}", json={"title": title})
            await asyncio.sleep(0.05)
            stored = (await served.client.get("/ext/bookmarks/items")).json()
            if any(b["session_id"] == session_id and b["title"] == title for b in stored):
                return title
        raise AssertionError("the extension never heard lovia's events")

    return wait
