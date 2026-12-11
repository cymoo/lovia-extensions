"""``lovia web`` with snake installed, as its CLI builds it: an app to test
in-process, or listening on loopback for a browser. The model always answers
"Done." — enough for a run to finish."""

from __future__ import annotations

import contextlib
import json
import os
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

SRC = Path(__file__).parents[1] / "src"
if str(SRC) not in sys.path:  # a src layout: importable without installing it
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
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: Any) -> Iterator[None]:
    """No test reads the developer's ``~/.lovia`` or API keys, and an
    extension's ``site/`` joins ``sys.path`` for no longer than a test."""
    home = tmp_path_factory.mktemp("user-home")
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        # Playwright looks for its browsers under the home that is about to go.
        where = {"darwin": "Library/Caches", "win32": "AppData/Local"}.get(sys.platform, ".cache")
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / where / "ms-playwright"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for var in _LEAKY_VARS:
        monkeypatch.delenv(var, raising=False)
    path = list(sys.path)
    yield
    sys.path[:] = path


def _place(home: Path) -> None:
    """Install snake by hand, as ``pip install --target`` leaves it: its
    metadata in ``site/``, its code importable from ``src``."""
    from lovia_snake import __version__

    info = home / "extensions" / "snake" / "site" / f"lovia_snake-{__version__}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: lovia-snake\nVersion: {__version__}\n", "utf-8"
    )
    (info / "entry_points.txt").write_text(
        "[lovia.web.extensions]\nsnake = lovia_snake:extension\n", "utf-8"
    )


@pytest.fixture
def lovia_web(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., Any]:
    """``lovia_web(*argv)``: the app ``lovia web --home <tmp>/home ARGV
    <tmp>/workspace`` would listen with, snake installed."""
    from lovia.testing import ScriptedProvider, text
    from lovia.web import __main__ as cli
    from lovia.web.config import models as models_module

    class Done(ScriptedProvider):
        def _pop(self, input: Any) -> Any:
            return text("Done.")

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
    _place(home)
    monkeypatch.chdir(workspace)
    monkeypatch.setattr(models_module, "provider_from_string", lambda *a, **k: Done([]))

    def serve(*argv: str) -> Any:
        served: dict[str, Any] = {}
        monkeypatch.setattr(cli, "_listen", lambda app, **kw: served.update(app=app, **kw))
        assert cli.main(["--home", str(home), *argv, str(workspace)]) == 0
        return served["app"]

    return serve


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def url(lovia_web: Callable[..., Any]) -> Iterator[str]:
    """Where ``lovia web`` listens, on loopback, until the test ends."""
    with _listening(lovia_web()) as base:
        yield base


@contextlib.contextmanager
def _listening(app: Any) -> Iterator[str]:
    import uvicorn
    from sse_starlette.sse import AppStatus

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started:
            assert time.monotonic() < deadline, "lovia web did not start"
            time.sleep(0.02)
        yield f"http://127.0.0.1:{port}"
    finally:
        # What uvicorn's signal handler does: open event streams end only
        # once sse-starlette hears of the exit.
        AppStatus.should_exit = True
        server.should_exit = True
        thread.join(30)
        AppStatus.should_exit = False
