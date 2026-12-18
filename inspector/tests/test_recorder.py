"""The hooks of one run, fed its events by hand: how each way a call can end
is recorded."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from lovia import Usage, events
from lovia.exceptions import ContextOverflowError, ProviderError, RunCancelled, RunSuspended
from lovia.transcript import AssistantTextEntry, InputEntry

from lovia_inspector.recorder import Recording, hooks_for
from lovia_inspector.store import Leg, Store

ASKED = [InputEntry("system", "Be brief."), InputEntry("user", "hi")]
CTX: Any = SimpleNamespace(run_entries=[ASKED[1]], session_id="chat", run_id="run")


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    made = Store(tmp_path)
    made.start()
    yield made
    made.stop()


def started(turn: int = 1) -> events.ModelCallStarted:
    return events.ModelCallStarted(
        agent=None,  # type: ignore[arg-type]
        turn=turn,
        provider=SimpleNamespace(model="m"),  # type: ignore[arg-type]
        entries=list(ASKED),
        tools=[],
        settings=None,  # type: ignore[arg-type]
        response_format=None,
        injected=0,
    )


def statuses(store: Store) -> list[tuple[str, str | None]]:
    store.flush()
    with store.read() as db:
        return [tuple(row) for row in db.execute("SELECT status, error FROM calls ORDER BY id")]


@pytest.mark.parametrize(
    ("error", "status", "message"),
    [
        (RunCancelled("user requested stop"), "cancelled", None),
        (RunSuspended("waiting"), "suspended", None),
        (ProviderError("Bad key", status_code=401), "failed", "Bad key"),
        # Over the window, and no compaction made it fit: the run ended there.
        (ContextOverflowError("prompt is too long"), "overflow", "too long"),
    ],
)
async def test_a_run_that_ends_in_a_call_closes_it(
    store: Store, error: Exception, status: str, message: str | None
) -> None:
    hooks, teardown = hooks_for(store, Leg("chat", "run"))
    await hooks.dispatch(started(), CTX)
    assert statuses(store) == [("running", None)]
    await hooks.dispatch(events.RunFailed(error=error), CTX)
    await teardown()
    ((recorded, said),) = statuses(store)
    assert recorded == status and (message is None or message in str(said))


async def test_a_call_with_no_answer_before_the_next_overflowed(store: Store) -> None:
    hooks, teardown = hooks_for(store, Leg("chat", "run"))
    await hooks.dispatch(started(), CTX)
    await hooks.dispatch(started(), CTX)
    done = events.MessageCompleted(
        entries=[AssistantTextEntry("hello")],
        usage=Usage(input_tokens=10, output_tokens=2),
        context_window=1000,
        finish_reason="stop",
    )
    await hooks.dispatch(done, CTX)
    # A run that failed after its last call closed changes nothing.
    await hooks.dispatch(events.RunFailed(error=RunCancelled("stop")), CTX)
    await teardown()
    assert statuses(store) == [("overflow", None), ("ok", None)]


async def test_a_run_torn_down_mid_call_was_cut(store: Store) -> None:
    hooks, teardown = hooks_for(store, Leg("chat", "run"))
    await hooks.dispatch(started(), CTX)
    await teardown()  # a hard cancel sends no RunFailed
    assert statuses(store) == [("cut", None)]


async def test_paused_mid_run_the_open_call_still_closes(store: Store) -> None:
    hooks, _ = hooks_for(store, Leg("chat", "run"))
    await hooks.dispatch(started(), CTX)
    store.paused = True
    await hooks.dispatch(events.RunFailed(error=RunCancelled("stop")), CTX)
    await hooks.dispatch(started(2), CTX)
    assert statuses(store) == [("cancelled", None)]


async def test_a_run_with_no_chat_is_not_recorded(store: Store) -> None:
    plugin = Recording(store)
    nowhere: Any = SimpleNamespace(session_id=None, run_id="run")
    assert (await plugin.setup(nowhere)).hooks is None
    assert (await plugin.setup(CTX)).hooks is not None
