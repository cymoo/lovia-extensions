"""The plugin that records a run: hooks that stamp the time, put the event's
references on the store's queue, and return. Nothing is serialised, hashed or
written on the loop; that is the store's worker thread.

This is safe because ``ModelCallStarted.entries`` is a list of its own and
the loop never changes an entry after appending it.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from lovia import AgentHooks, RunContext, events
from lovia.exceptions import ContextOverflowError, RunCancelled, RunSuspended
from lovia.plugins import PluginInstance

from .store import Leg, Store


def _notice(notice: events.CompactionNotice) -> dict[str, Any]:
    usage = notice.usage
    return {
        "reason": notice.reason,
        "reactive": notice.reactive,
        "tokens_before": notice.tokens_before,
        "tokens_after": notice.tokens_after,
        "detail": list(notice.detail),
        # The summary's text is the entry that stands in: stored once, there.
        "summary": notice.summary is not None,
        "usage": usage and {"input": usage.input_tokens, "output": usage.output_tokens},
    }


def hooks_for(store: Store, leg: Leg) -> tuple[AgentHooks, Callable[[], Awaitable[None]]]:
    """The hooks of one core run, and what to await when it ends."""
    hooks = AgentHooks()
    started = 0.0

    def close(status: str, *more: Any) -> None:
        leg.live = False
        store.put(store.close_call, leg, status, time.monotonic() - started, *more)

    @hooks.on(events.ModelCallStarted)
    def opened(ev: events.ModelCallStarted, ctx: RunContext[Any]) -> None:
        nonlocal started
        if leg.live:  # no MessageCompleted came: the request overflowed the window
            close("overflow")
        if store.paused:
            return
        leg.live = True
        started = time.monotonic()
        store.put(
            store.open_call,
            leg,
            time.time(),
            ev.turn,
            getattr(ev.provider, "model", None),
            ev.injected,
            ev.entries,
            ev.tools,
            len(ctx.run_entries),  # where what it produces will start
        )

    @hooks.on(events.ModelRetrying)
    def retrying(ev: events.ModelRetrying, ctx: RunContext[Any]) -> None:
        if leg.live:
            store.put(store.retry, leg, ev.attempt, ev.delay, ev.error)

    @hooks.on(events.MessageCompleted)
    def completed(ev: events.MessageCompleted, ctx: RunContext[Any]) -> None:
        if leg.live:
            # The transcript already holds what the call produced.
            last = len(ctx.run_entries) - 1
            close("ok", None, ev.usage, ev.context_window, ev.finish_reason, last, ev.entries)

    @hooks.on(events.RunFailed)
    def failed(ev: events.RunFailed, ctx: RunContext[Any]) -> None:
        if not leg.live:
            return
        if isinstance(ev.error, RunCancelled):
            close("cancelled")
        elif isinstance(ev.error, RunSuspended):
            close("suspended")
        elif isinstance(ev.error, ContextOverflowError):  # and nothing made it fit
            close("overflow", ev.error)
        else:
            close("failed", ev.error)

    @hooks.on((events.ContextCompacted, events.InputRejected, events.ApprovalRequired))
    def decided(ev: Any, ctx: RunContext[Any]) -> None:
        if store.paused:
            return
        if isinstance(ev, events.ContextCompacted):
            kind, data = "compaction", _notice(ev.notice)
        elif isinstance(ev, events.InputRejected):
            kind, data = "rejected", {"origin": ev.origin, "reason": ev.reason}
        else:
            kind, data = "approval", {"call_id": ev.call.id, "name": ev.call.name}
        store.put(store.decide, leg, time.time(), kind, data)

    async def teardown() -> None:
        if leg.live:  # a hard cancel sends no RunFailed
            close("cut")

    return hooks, teardown


@dataclass(frozen=True)
class Recording:
    """The plugin the assistant and its background child get."""

    store: Store
    name: str = "inspector"

    async def setup(self, ctx: RunContext[Any]) -> PluginInstance:
        if ctx.session_id is None or ctx.run_id is None:
            return PluginInstance()
        hooks, teardown = hooks_for(self.store, Leg(ctx.session_id, ctx.run_id))
        return PluginInstance(hooks=hooks, aclose=teardown)
