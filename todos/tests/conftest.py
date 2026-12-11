"""A real ``lovia web`` with this extension loaded, listening on loopback,
and a scripted model behind it.

Run from the repository root: ``pytest todos``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import sys
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

SRC = Path(__file__).parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

_LEAKY_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "LOVIA_MODEL",
    "LOVIA_WEB_TOKEN",
)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: Any) -> None:
    """No test reads the developer's ``~/.lovia`` or their API keys."""
    home = tmp_path_factory.mktemp("user-home")
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        # Playwright looks for its browsers under the home that is about to go.
        where = {"darwin": "Library/Caches", "win32": "AppData/Local"}.get(sys.platform, ".cache")
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / where / "ms-playwright"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for var in _LEAKY_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The model's turns, in order (``lovia.testing``'s ``text`` and
    ``call``). A chat's title is not one of them."""
    from lovia.testing import ScriptedProvider, text
    from lovia.web.config import models as models_module
    from lovia.web.titles import TITLE_INSTRUCTIONS

    turns = Turns()

    class Scripted(ScriptedProvider):
        def __init__(self) -> None:
            super().__init__([])
            self._script = turns  # shared: every agent the server builds pops it

        def _pop(self, input: Any) -> Any:
            if any(getattr(e, "content", None) == TITLE_INSTRUCTIONS for e in input):
                return text("A title")
            turns.seen.append(list(input))
            return super()._pop(input)

    monkeypatch.setattr(models_module, "provider_from_string", lambda *a, **k: Scripted())
    return turns


class Turns(list):  # type: ignore[type-arg]
    """The model's script; ``seen`` holds what it was sent on each turn."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[list[Any]] = []


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def place(home: Path, name: str, entry: str, version: str = "0.0.0") -> Path:
    """Install the extension ``name`` by hand: what ``pip install --target``
    leaves, pointing at ``entry`` (``package:function``), already importable."""
    module = entry.split(":")[0].split(".")[0]
    site = home / "extensions" / name / "site"
    info = site / f"{module}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {module}\nVersion: {version}\n", "utf-8"
    )
    (info / "entry_points.txt").write_text(f"[lovia.web.extensions]\n{name} = {entry}\n", "utf-8")
    return site.parent


@dataclass
class Served:
    url: str
    #: Signed in as the page would be.
    client: httpx.AsyncClient
    home: Path
    workspace: Path
    app: Any


@pytest.fixture
async def lovia_web(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: list[Any]
) -> AsyncIterator[Callable[..., Any]]:
    """``await lovia_web()``: the server ``lovia web --home <tmp>/home
    <tmp>/workspace`` would be, with this extension, listening until the
    test ends."""
    import uvicorn
    from lovia.web import __main__ as cli

    home, workspace = tmp_path / "home", tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    (home / "config.json").write_text(
        json.dumps(
            {
                "version": 3,
                "models": [
                    {"id": "default", "model": "openai:gpt-x", "api_key": "sk-test-0000000000"}
                ],
            }
        ),
        "utf-8",
    )
    monkeypatch.chdir(workspace)

    class Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self) -> Iterator[None]:  # the test runner's stay
            yield

    running: list[tuple[Any, asyncio.Task[None], httpx.AsyncClient]] = []

    async def stop() -> None:
        from sse_starlette.sse import AppStatus

        while running:
            server, task, client = running.pop()
            await client.aclose()
            # What uvicorn's signal handler does: open event streams end only
            # once sse-starlette hears of the exit, and no signal comes.
            AppStatus.should_exit = True
            server.should_exit = True
            try:
                await asyncio.wait_for(task, 30)
            finally:
                AppStatus.should_exit = False

    async def serve(*argv: str) -> Served:
        await stop()
        if not (home / "extensions" / "todos" / "site").exists():
            place(home, "todos", "lovia_todos:extension")
        served: dict[str, Any] = {}
        monkeypatch.setattr(cli, "_listen", lambda app, **kw: served.update(app=app, **kw))
        port = _free_port()
        assert cli.main(["--home", str(home), "--port", str(port), *argv, str(workspace)]) == 0
        server = Server(
            uvicorn.Config(served["app"], host="127.0.0.1", port=port, log_level="warning")
        )
        task = asyncio.create_task(server.serve())
        url = f"http://127.0.0.1:{port}"
        client = httpx.AsyncClient(
            base_url=url,
            timeout=httpx.Timeout(30.0),
            trust_env=False,
            transport=httpx.AsyncHTTPTransport(retries=5),
        )
        running.append((server, task, client))
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.02)
        assert server.started, "lovia web did not start"
        return Served(url=url, client=client, home=home, workspace=workspace, app=served["app"])

    yield serve
    await stop()
