"""The extension: two tools that let the assistant keep the user's to-dos,
the routes the page reads and edits them through, and a listener that keeps
the titles of the chats they came from current."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Annotated, Any, TypeGuard

from fastapi import APIRouter, FastAPI, HTTPException, Response
from lovia import Agent, RunContext, tool
from lovia.plugins import PluginInstance
from lovia.transcript import InputEntry
from lovia.web import is_task_run
from lovia.web.extensions import Extension, ExtensionContext
from pydantic import BaseModel, Field

from .store import Store, Todo

log = logging.getLogger("lovia_todos")

#: Most done to-dos the page is sent: the newest; the rest are counted.
DONE_SHOWN = 50
#: Longest quote kept of what the user said.
QUOTE_MAX = 200

INSTRUCTIONS = """\
## The user's to-dos
When the user says they intend or need to do something themselves ("remind me \
to call Wang tomorrow", "I need to renew my passport before March", "the report \
is due next week"), call `note_todo` at once, without asking, even when it is \
only implied and the message is about something else. Give `due` when a day is \
said or implied. Then mention it in one short line. It is for what the user \
will do, not for steps of work you are doing now. When they say one is done, \
call `complete_todo`. The list reminds no one: never offer or promise a reminder."""


def _by_person(entry: object) -> TypeGuard[InputEntry]:
    return isinstance(entry, InputEntry) and entry.role == "user" and entry.origin in (None, "user")


def _place(ctx: RunContext[Any]) -> int | None:
    """Where in this run the person last wrote: its index in the run's entries,
    which with ``ctx.run_id`` names that message for good."""
    entries = ctx.run_entries
    return next((i for i in reversed(range(len(entries))) if _by_person(entries[i])), None)


def _said(ctx: RunContext[Any]) -> str | None:
    """The newest message the person wrote, cut to a quote."""
    for entry in reversed(ctx.entries):
        if _by_person(entry):
            content = entry.content
            text = (
                content
                if isinstance(content, str)
                else " ".join(str(getattr(p, "text", "")) for p in content)
            )
            text = " ".join(text.split())
            return text[: QUOTE_MAX - 1] + "…" if len(text) > QUOTE_MAX else text or None
    return None


def _when(due: date | None) -> str:
    return f" (due {due:%a %Y-%m-%d})" if due else ""


def capture_tools(store: Store) -> list[Any]:
    @tool
    async def note_todo(
        ctx: RunContext[Any],
        text: Annotated[str, "The to-do as a short imperative, in the user's language."],
        due: Annotated[str | None, "The day it is due, YYYY-MM-DD, if one is said."] = None,
        quote: Annotated[str | None, "The user's own words it came from, verbatim."] = None,
    ) -> str:
        """Add something the user intends to do to their to-do list."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("text is empty")
        try:
            day = date.fromisoformat(due) if due else None
        except ValueError:
            raise ValueError("due is a day as YYYY-MM-DD") from None
        words = " ".join(quote.split())[:QUOTE_MAX] if quote else _said(ctx)
        todo, new = store.note(
            text,
            due=day,
            session_id=ctx.session_id,
            run_id=ctx.run_id,
            index=_place(ctx),
            quote=words,
        )
        head = "Added to" if new else "Already on"
        said = f"{head} the user's to-do list: {todo.text}{_when(todo.due)}."
        near = store.related(todo)
        if not near:
            return said
        lines = "\n".join(f"[{t.id}] {t.text}{_when(t.due)}" for t in near)
        return (
            f"{said}\nAlso open, from earlier:\n{lines}\n"
            "If what the user said finishes one of these, call complete_todo with its id."
        )

    @tool
    async def complete_todo(
        ctx: RunContext[Any],
        match: Annotated[str, "The to-do's words as the user put them, or its id."],
    ) -> str:
        """Tick off a to-do on the user's list that they say is done."""
        found = store.complete(match)
        if isinstance(found, Todo):
            return f"Ticked off: {found.text}."
        if not found:
            return "No open to-do matches; nothing was ticked off."
        lines = "\n".join(f"[{t.id}] {t.text}" for t in found)
        return f"More than one open to-do could be meant; call again with one id:\n{lines}"

    return [note_todo, complete_todo]


@dataclass(frozen=True)
class Capture:
    """The plugin the assistant gets: the two tools and when to use them."""

    tools: list[Any] = field(default_factory=list)
    name: str = "user-todos"

    async def setup(self, ctx: RunContext[Any]) -> PluginInstance:
        # A background task takes its tasks from the assistant, not from the
        # person: what it is told is no to-do of theirs.
        if is_task_run():
            return PluginInstance()
        return PluginInstance(tools=list(self.tools), instructions=INSTRUCTIONS)


# ---------------------------------------------------------------- the page -


class ChatRef(BaseModel):
    id: str
    title: str | None = None
    gone: bool = False


class TodoOut(Todo):
    chat: ChatRef | None = None


class Listing(BaseModel):
    open: list[TodoOut]
    done: list[TodoOut]
    done_total: int


class TodoIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    due: date | None = None


class TodoPatch(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=500)
    due: date | None = None
    done: bool | None = None


def _out(store: Store, todo: Todo) -> TodoOut:
    chat = None
    if todo.session_id is not None:
        known = store.chat(todo.session_id)
        chat = ChatRef(
            id=todo.session_id,
            title=known.title if known else None,
            gone=known.gone if known else False,
        )
    return TodoOut(**todo.model_dump(), chat=chat)


def build_router(store: Store, api: Any) -> APIRouter:
    router = APIRouter()

    async def learn_titles() -> None:
        """The titles of chats seen for the first time, read once each."""

        async def one(session_id: str) -> None:
            try:
                res = await api.get(f"/api/sessions/{session_id}")
                res.raise_for_status()
                body = res.json()
            except Exception as exc:  # a title is a nicety: never fail the list
                log.warning("title of chat %s: %s", session_id, exc)
                return
            # An event that came during the read is newer than what it read.
            if session_id not in store.unknown_chats():
                return
            if body.get("exists") is False:
                store.chats_gone([session_id])
            else:
                store.retitle(session_id, body.get("title"))

        await asyncio.gather(*(one(sid) for sid in store.unknown_chats()))

    @router.get("/items", response_model=Listing)
    async def items() -> Listing:
        await learn_titles()
        todos = store.todos
        done = sorted(
            (t for t in todos if t.done_at is not None),
            key=lambda t: t.done_at or 0,
            reverse=True,
        )
        return Listing(
            open=[_out(store, t) for t in todos if t.done_at is None],
            done=[_out(store, t) for t in done[:DONE_SHOWN]],
            done_total=len(done),
        )

    @router.post("/items", response_model=TodoOut, status_code=201)
    async def add(body: TodoIn) -> TodoOut:
        text = " ".join(body.text.split())
        if not text:
            raise HTTPException(422, "the to-do is empty")
        return _out(store, store.add(text, body.due))

    @router.post("/items/restore", response_model=TodoOut, status_code=201)
    async def restore(body: Todo) -> TodoOut:
        """Undo a removal: the to-do as ``GET /items`` sent it."""
        return _out(store, store.restore(body))

    @router.patch("/items/{todo_id}", response_model=TodoOut)
    async def edit(todo_id: str, body: TodoPatch) -> TodoOut:
        changes = body.model_dump(include=body.model_fields_set)
        if changes.get("text") is not None:
            changes["text"] = " ".join(changes["text"].split())
        if "text" in changes and not changes["text"]:
            raise HTTPException(422, "the to-do is empty")
        if "done" in changes and changes["done"] is None:
            del changes["done"]
        todo = store.edit(todo_id, **changes)
        if todo is None:
            raise HTTPException(404, "no such to-do")
        return _out(store, todo)

    @router.delete("/items/{todo_id}", status_code=204)
    async def remove(todo_id: str) -> Response:
        if not store.remove(todo_id):
            raise HTTPException(404, "no such to-do")
        return Response(status_code=204)

    return router


# ------------------------------------------------------------ the listener -


def on_event(store: Store, event: str, data: dict[str, Any]) -> None:
    """Keep what the page shows of a chat current."""
    if event in ("session_retitled", "session_created") and data.get("session_id"):
        store.retitle(data["session_id"], data.get("title"))
    elif event == "session_deleted":
        store.chats_gone(None if data.get("all") else list(data.get("session_ids") or []))


async def follow_events(store: Store, api: Any, retry: float = 2.0) -> None:
    """Read ``/api/events`` for as long as the server runs, reconnecting."""
    while True:
        try:
            async with api.stream("GET", "/api/events") as res:
                res.raise_for_status()
                # The stream replays nothing: read each title again, once.
                store.doubt_chats()
                event = ""
                async for line in res.aiter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:") and event:
                        with contextlib.suppress(ValueError):
                            data = json.loads(line[5:])
                            if isinstance(data, dict):
                                on_event(store, event, data)
                    elif not line:
                        event = ""
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the stream dropped: come back to it
            log.debug("event stream: %s", exc)
        await asyncio.sleep(retry)


# ---------------------------------------------------------------- assembly -


def build(ctx: ExtensionContext) -> Extension:
    store = Store(ctx.data / "todos.json")
    capture = Capture(tools=capture_tools(store))

    def customize(agent: Agent[Any]) -> Agent[Any]:
        return agent.clone(plugins=[*agent.plugins, capture])

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(follow_events(store, ctx.api))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["view.js"],
        styles=["view.css"],
        router=build_router(store, ctx.api),
        lifespan=lifespan,
        customize=customize,
    )
