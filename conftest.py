"""Shared by every extension's tests: the extension, from its project's
source, on lovia's test server (``lovia.web.testing.serve_extension``), with
a scripted model behind it.

Run from the repository root: ``pytest weixin``.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from lovia.testing import ScriptedProvider
from lovia.transcript import TextDelta

if sys.version_info >= (3, 11):
    import tomllib
else:  # lovia[web] brings tomli on Python 3.10
    import tomli as tomllib

ROOT = Path(__file__).parent
#: The test server's token: a page signs in with ``/?token=``.
TOKEN = "test-token"

# Each extension is a src-layout package: its tests import it from there.
for _src in sorted(ROOT.glob("*/src")):
    if str(_src) not in sys.path:
        sys.path.insert(0, str(_src))


class Gate:
    """A scripted turn the model does not start until ``open()``: a run that
    is still going for as long as a test needs it to."""

    def __init__(self, then: Any) -> None:
        self.then = then
        #: The model was called: the run has read its input. A message sent
        #: before this joins the first turn instead of steering a later one.
        self.reached = False
        self._opened = asyncio.Event()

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


class Scripted(ScriptedProvider):
    """Takes the next turn from ``turns`` as each call starts: a
    :class:`Gate` waits there, a :class:`Trickle` slows the text down."""

    def __init__(self, turns: list[Any]) -> None:
        super().__init__([])
        self.turns = turns

    async def stream(self, entries: Any, **kwargs: Any) -> Any:
        turn = self.turns.pop(0) if self.turns else None
        if isinstance(turn, Gate):
            await turn.wait()
            turn = turn.then
        trickle = None
        if isinstance(turn, Trickle):
            trickle, turn = turn, turn.then
        if turn is not None:
            self.extend([turn])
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


class Turns(list):  # type: ignore[type-arg]
    """The model's script; ``seen`` holds what it was sent on each call."""

    def __init__(self) -> None:
        super().__init__()
        self.model = Scripted(self)

    @property
    def seen(self) -> list[list[Any]]:
        return self.model.entries


@pytest.fixture
def script() -> Turns:
    """The model's turns, in order: ``lovia.testing``'s ``text`` and
    ``call``, or a :class:`Gate` or :class:`Trickle` around one. Every model
    call the server makes takes one; chats get no generated title."""
    return Turns()


@dataclass(frozen=True)
class Host:
    #: The entries of the pyproject's ``host`` extra: the lovia it runs on.
    extra: list[str]
    #: Each README's "needs lovia X or newer", as the versions it names.
    readmes: dict[str, set[str]]


@pytest.fixture
def host(request: pytest.FixtureRequest) -> Host:
    """The lovia the test's extension declares, and the one its READMEs name."""
    project = ROOT / request.path.relative_to(ROOT).parts[0]
    table = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))["project"]
    needs = re.compile(r"lovia\s+(\d+\.\d+\.\d+)\s*(?:or newer|或更新)")
    return Host(
        extra=table.get("optional-dependencies", {}).get("host", []),
        readmes={
            name: set(needs.findall((project / name).read_text("utf-8")))
            for name in ("README.md", "README-zh.md")
        },
    )


@dataclass(frozen=True)
class Served:
    #: Signed in; streams read as they arrive.
    client: httpx.AsyncClient
    url: str
    workspace: Path
    #: The extension's ``ctx.data``.
    data: Path
    #: For a page: open ``{url}/?token={token}`` first.
    token: str


@pytest.fixture
async def lovia_web(
    request: pytest.FixtureRequest, tmp_path: Path, script: Turns
) -> AsyncIterator[Callable[..., Awaitable[Served]]]:
    """``await lovia_web()``: the test's extension, from its source, on
    ``lovia web`` until the test ends, ``script`` behind it. Call it again
    for a restart: the same home, workspace and data. ``prepare(data)`` runs
    before the extension's function."""
    from lovia.web.testing import serve_extension

    project = ROOT / request.path.relative_to(ROOT).parts[0]
    running: list[contextlib.AsyncExitStack] = []

    async def stop() -> None:
        while running:
            await running.pop().aclose()

    async def serve(*, prepare: Callable[[Path], None] | None = None) -> Served:
        await stop()
        stack = contextlib.AsyncExitStack()
        running.append(stack)
        web = await stack.enter_async_context(
            serve_extension(
                project, model=script.model, root=tmp_path, token=TOKEN, prepare=prepare
            )
        )
        return Served(web.client, web.url, web.workspace, web.data, TOKEN)

    try:
        yield serve
    finally:
        await stop()
