"""A real ``lovia web`` with this extension loaded, listening on loopback, a
scripted model behind it, and a fake Telegram Bot API in front.

Run from the repository root: ``pytest telegram``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

HERE = Path(__file__).parent
for _path in (HERE, HERE.parent / "src"):  # importable without installing it
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from fake_bot import OWNER, TOKEN, FakeBot  # noqa: E402 - after the path lines above

from lovia_telegram import bridge as bridge_module  # noqa: E402
from lovia_telegram.botapi import BotAPI  # noqa: E402
from lovia_telegram.outbox import Outbox  # noqa: E402

_LEAKY_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "LOVIA_MODEL",
    "LOVIA_WEB_TOKEN",
    "LOVIA_MAX_UPLOAD_MB",
    "LOVIA_UPLOAD_ALLOWED_EXT",
)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: Any) -> None:
    """No test reads the developer's ``~/.lovia`` or their API keys."""
    home = tmp_path_factory.mktemp("user-home")
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        # Playwright looks for its browsers under the home that is about to go.
        real = Path.home()
        where = {"darwin": "Library/Caches", "win32": "AppData/Local"}.get(sys.platform, ".cache")
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(real / where / "ms-playwright"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for var in _LEAKY_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(autouse=True)
def _own_imports() -> Iterator[None]:
    """An extension's ``site/`` joins ``sys.path`` for good: not past a test."""
    path = list(sys.path)
    yield
    sys.path[:] = path


class Gate:
    """A scripted turn the model does not start until ``open()``: a run that
    is still going for as long as a test needs it to."""

    def __init__(self, then: Any) -> None:
        self.then = then
        self._opened = asyncio.Event()
        #: The model call is held here: its turn has read its input, so a
        #: message steered in now is read by the next turn.
        self.reached = False

    def open(self) -> None:
        self._opened.set()

    async def wait(self) -> None:
        self.reached = True
        await self._opened.wait()


class Trickle:
    """A scripted turn whose text arrives a few characters at a time."""

    def __init__(self, then: Any, every: float = 0.02, size: int = 3) -> None:
        self.then, self.every, self.size = then, every, size


@pytest.fixture
def gated() -> type[Gate]:
    """``gate = gated(text("..."))``: a turn held back until ``gate.open()``."""
    return Gate


@pytest.fixture
def trickled() -> type[Trickle]:
    """``trickled(text("..."))``: a turn whose text comes a little at a time."""
    return Trickle


class Turns(list[Any]):
    """The script; ``seen`` holds what each turn the model took was given."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[list[Any]] = []


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Turns:
    """The model's turns, in order (``lovia.testing``'s ``text`` and ``call``,
    or a :class:`Gate` or :class:`Trickle` around one). The chat's title is
    not one of them."""
    from lovia.testing import ScriptedProvider, text
    from lovia.transcript import TextDelta
    from lovia.web.config import models as models_module
    from lovia.web.titles import TITLE_INSTRUCTIONS

    turns = Turns()

    def _titling(entries: Any) -> bool:
        return any(getattr(e, "content", None) == TITLE_INSTRUCTIONS for e in entries)

    class Scripted(ScriptedProvider):
        def __init__(self) -> None:
            super().__init__([])
            self._script = turns  # shared: every agent the server builds pops it

        def _pop(self, input: Any) -> Any:
            if _titling(input):
                return text("A title")
            turns.seen.append(list(input))
            return super()._pop(input)

        async def stream(self, entries: Any, **kwargs: Any) -> Any:
            if _titling(entries):
                # A title, asked as a run ends: never held by, or unwrapping,
                # the next run's gate.
                async for delta in super().stream(entries, **kwargs):
                    yield delta
                return
            if turns and isinstance(turns[0], Gate):
                gate = turns[0]
                await gate.wait()
                if turns and turns[0] is gate:
                    turns[0] = gate.then
            trickle = None
            if turns and isinstance(turns[0], Trickle):
                trickle, turns[0] = turns[0], turns[0].then
            pending = ""
            async for delta in super().stream(entries, **kwargs):
                if trickle is not None and isinstance(delta, TextDelta):
                    pending += delta.text
                    if len(pending) >= trickle.size:
                        await asyncio.sleep(trickle.every)
                        yield TextDelta(text=pending)
                        pending = ""
                    continue
                if pending:
                    yield TextDelta(text=pending)
                    pending = ""
                yield delta

    monkeypatch.setattr(models_module, "provider_from_string", lambda *a, **k: Scripted())
    return turns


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
    #: Signed in as the page would be; streams read as they arrive.
    client: httpx.AsyncClient
    home: Path
    workspace: Path
    app: Any


@pytest.fixture
async def lovia_web(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: list[Any]
) -> AsyncIterator[Callable[..., Any]]:
    """``await lovia_web()``: the server ``lovia web --home <tmp>/home
    <tmp>/workspace`` would be, with this extension, listening until the test
    ends. Call it again for a restart."""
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
            # What uvicorn's signal handler does: the open event streams end
            # only once sse-starlette hears of the exit, and no signal comes.
            AppStatus.should_exit = True
            server.should_exit = True
            try:
                await asyncio.wait_for(task, 30)
            finally:
                AppStatus.should_exit = False

    async def serve(*argv: str) -> Served:
        await stop()
        if not (home / "extensions" / "telegram" / "site").exists():
            place(home, "telegram", "lovia_telegram:extension")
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


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeBot:
    """Telegram's servers, faked; the bridge's waits cut to test size."""
    server = FakeBot()
    monkeypatch.setattr(
        bridge_module, "new_http_client", lambda: httpx.AsyncClient(transport=server.transport())
    )
    for name, seconds in {
        "album_window": 0.3,
        "typing_interval": 0.2,
        "retry_delay": 0.01,
        "backoff_delay": 0.05,
    }.items():
        monkeypatch.setattr(bridge_module.Bridge, name, seconds)
    monkeypatch.setattr(Outbox, "gap", 0.05)
    monkeypatch.setattr(BotAPI, "retry_unit", 0.05)
    return server


@pytest.fixture
def bridges(monkeypatch: pytest.MonkeyPatch) -> list[bridge_module.Bridge]:
    """Each bridge an entry point builds, newest last."""
    from lovia_telegram import app as app_module

    made: list[bridge_module.Bridge] = []

    def record(*args: Any, **kwargs: Any) -> bridge_module.Bridge:
        made.append(bridge_module.Bridge(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(app_module, "Bridge", record)
    return made


@pytest.fixture
async def served(
    lovia_web: Callable[..., Any],
    fake: FakeBot,
    bridges: list[bridge_module.Bridge],
    tmp_path: Path,
) -> Any:
    """lovia web with the extension, its bot already paired with the owner."""
    from lovia_telegram.store import Account, Store

    data = tmp_path / "home" / "extensions" / "telegram" / "data"
    data.mkdir(parents=True)
    Store(data).save_account(Account(TOKEN, fake.bot_id, fake.username, owner=OWNER))
    return await lovia_web()


Until = Callable[..., Awaitable[Any]]


@pytest.fixture
def until() -> Until:
    """``await until(lambda: ...)``: poll until it holds, and return it.
    ``describe`` says what there was instead, when it never does."""

    async def _until(
        check: Callable[[], Any],
        timeout: float = 10.0,
        describe: Callable[[], Any] | None = None,
    ) -> Any:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            found = check()
            if asyncio.iscoroutine(found):
                found = await found
            if found:
                return found
            if loop.time() >= deadline:
                said = describe() if describe is not None else None
                if asyncio.iscoroutine(said):
                    said = await said
                raise AssertionError(f"timed out waiting; found {said!r}" if describe else
                                     "timed out waiting")  # fmt: skip
            await asyncio.sleep(0.02)

    return _until
