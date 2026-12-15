"""Snake's page tests drive Playwright's sync API: the repository conftest's
``lovia web`` runs here on a thread of its own instead, its model always
answering "Done." — enough for a run to finish."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("fastapi")

PROJECT = Path(__file__).parents[1]
TOKEN = "test-token"


@pytest.fixture
def served(tmp_path: Path) -> Iterator[Any]:
    """``served.url`` and ``served.token``: snake on ``lovia web``, until
    the test ends. A page opens ``{url}/?token={token}`` first."""
    from lovia.testing import ScriptedProvider, text
    from lovia.web.testing import serve_extension

    class Done(ScriptedProvider):
        async def stream(self, entries: Any, **kwargs: Any) -> Any:
            self.extend([text("Done.")])
            async for delta in super().stream(entries, **kwargs):
                yield delta

    started = threading.Event()
    held: dict[str, Any] = {}

    async def serve() -> None:
        stop = held["stop"] = asyncio.Event()
        held["loop"] = asyncio.get_running_loop()
        try:
            async with serve_extension(PROJECT, model=Done([]), root=tmp_path, token=TOKEN) as web:
                held["url"] = web.url
                started.set()
                await stop.wait()
        except Exception as exc:  # said by the fixture, below
            held["error"] = exc
        finally:
            started.set()

    thread = threading.Thread(target=asyncio.run, args=(serve(),), daemon=True)
    thread.start()
    started.wait(30)
    if "url" not in held:
        raise RuntimeError("lovia web did not start") from held.get("error")
    try:
        yield SimpleNamespace(url=held["url"], token=TOKEN)
    finally:
        held["loop"].call_soon_threadsafe(held["stop"].set)
        thread.join(30)
