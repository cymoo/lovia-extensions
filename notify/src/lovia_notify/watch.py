"""Turns lovia's lifecycle events into notices: a chat's run finished or
failed, or a run waits for an approval or an answer.

Everything comes from ``ctx.api``: ``/api/events`` says that something
happened, ``/api/runs`` what a run waits on (the call, its tool and its
arguments), ``/api/sessions?ids=`` a chat's title and whether it is a
background task's, and ``/api/sessions/{id}`` the answer of a finished run.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from typing import Any
from urllib.parse import quote

import httpx

from .channels import Event, Notice
from .store import Settings, Store

log = logging.getLogger("lovia_notify")

WORDS = {
    "en": {
        "untitled": "lovia",
        "done": "Done",
        "failed": "Failed: {error}",
        "approve": "Approve {what}?",
        "question": "Asks: {question}",
        "answer": "Waiting for your answer",
        "test": "Test notification: this channel works.",
    },
    "zh": {
        "untitled": "lovia",
        "done": "已完成",
        "failed": "出错了：{error}",
        "approve": "等你同意：{what}",
        "question": "问你：{question}",
        "answer": "等你回答",
        "test": "测试通知：这个渠道能收到。",
    },
}
BODY_MAX = 180


def words(settings: Settings) -> dict[str, str]:
    return WORDS.get(settings.lang.split("-")[0], WORDS["en"])


def link(settings: Settings, session_id: str | None) -> str | None:
    if not settings.address:
        return None
    base = settings.address.rstrip("/")
    return f"{base}/?session={quote(session_id)}" if session_id else f"{base}/"


def _cut(text: str, limit: int = BODY_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def first_line(markdown: str) -> str:
    """The answer's first line of prose, its Markdown marks dropped."""
    for line in markdown.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            continue
        line = re.sub(r"^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)", "", line)
        line = re.sub(r"\*\*|__|`", "", line).strip()
        if line:
            return _cut(line)
    return ""


def answer(entries: list[dict[str, Any]]) -> str:
    """The first line of what the assistant said after the user last spoke."""
    said = ""
    for entry in entries:
        role = entry.get("role")
        if role == "user":
            said = ""
        elif role == "assistant" or (role == "tool" and entry.get("direct")):
            said = _text(entry.get("content")) or said
    return first_line(said)


def _args(arguments: str | None) -> dict[str, Any]:
    """A call's arguments; none when lovia left them out (past 4 KB)."""
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        return {}
    return args if isinstance(args, dict) else {}


def _call(name: str, arguments: str | None) -> str:
    """A tool call in a few words: its name and its first plain argument."""
    args = _args(arguments)
    first = next((v for v in args.values() if isinstance(v, str) and v.strip()), None)
    return _cut(f"{name} · {first}" if first else name, 120)


async def _sse(response: httpx.Response) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    event = ""
    async for line in response.aiter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:") and event:
            try:
                data = json.loads(line[5:])
            except ValueError:
                continue
            if isinstance(data, dict):
                yield event, data


def _task(source: Any) -> bool:
    # A background task's own run; its report to the chat that started it is
    # ``subagent-report:`` and is that chat's run.
    return isinstance(source, str) and source.startswith("subagent:")


class Watcher:
    #: Seconds before following the events again after losing them.
    retry_delay = 2.0

    def __init__(
        self, api: httpx.AsyncClient, store: Store, send: Callable[[Notice], Awaitable[None]]
    ) -> None:
        self.api = api
        self.store = store
        self.send = send
        #: When each live run started (epoch seconds), by run id.
        self._starts: dict[str, float] = {}
        #: The calls already told about: one notice per approval or question.
        self._asked: OrderedDict[str, None] = OrderedDict()
        self._tasks: set[asyncio.Task[None]] = set()
        self._seeded = False
        #: Whether lovia's lifecycle events are being read.
        self.watching = False

    async def run(self) -> None:
        try:
            while True:
                try:
                    async with self.api.stream("GET", "/api/events") as res:
                        if res.status_code < 400:
                            self.watching = True
                            # After subscribing, so nothing slips in between;
                            # what the stream says meanwhile waits in it.
                            await self._seed()
                            async for event, data in _sse(res):
                                self._on(event, data)
                except httpx.HTTPError as exc:
                    log.debug("notify: lost lovia's events: %s", type(exc).__name__)
                except Exception:  # whatever it was, the watch must go on
                    log.exception("notify: following lovia's events failed")
                self.watching = False
                await asyncio.sleep(self.retry_delay)
        finally:
            for task in list(self._tasks):
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)

    # ------------------------------------------------------------ events -

    async def _seed(self) -> None:
        """The runs already live. At the first connection what they wait on
        is not news (a notice went out before a restart, if it was due);
        after a reconnection it may be."""
        for run in await self._runs():
            self._starts.setdefault(run["run_id"], run.get("started_at") or time.time())
            if self._seeded:
                self._spawn(self._waiting(run["session_id"], run["run_id"]))
            elif waits := run.get("waits_on"):
                self._mark(run["run_id"], waits["id"])
        self._seeded = True

    def _on(self, event: str, data: dict[str, Any]) -> None:
        session_id, run_id = data.get("session_id"), data.get("run_id")
        if not isinstance(session_id, str) or not isinstance(run_id, str):
            return
        if event == "run_started":
            self._starts[run_id] = time.time()
        elif event == "run_status":
            self._spawn(self._waiting(session_id, run_id))
        elif event == "run_finished":
            started = self._starts.pop(run_id, None)
            status, error = data.get("status"), data.get("error") or {}
            if status == "waiting":  # suspended: told about when it started waiting
                self._spawn(self._waiting(session_id, run_id))
            elif _task(data.get("source")):
                pass
            elif status == "completed":
                self._spawn(self._finished("finished", session_id, started, None))
            elif status in ("failed", "interrupted") and error.get("code") not in (
                None,
                "cancelled",
            ):
                said = str(error.get("message") or "")
                self._spawn(self._finished("failed", session_id, started, said))

    def _spawn(self, job: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(self._guarded(job))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _guarded(self, job: Coroutine[Any, Any, None]) -> None:
        try:
            await job
        except httpx.HTTPError as exc:
            log.debug("notify: lovia's API did not answer: %s", type(exc).__name__)
        except Exception:  # one event's trouble must not end the watch
            log.exception("notify: an event could not be handled")

    def _mark(self, run_id: str, call_id: str) -> bool:
        """Whether the run's call is new; remembered from now on. By run too:
        a provider may use a call id again."""
        key = f"{run_id}:{call_id}"
        if key in self._asked:
            return False
        self._asked[key] = None
        while len(self._asked) > 512:
            self._asked.popitem(last=False)
        return True

    # ------------------------------------------------------------ notices -

    def _due(self, event: Event, started: float | None) -> bool:
        """Whether an ``event`` of a run that started at ``started`` is told."""
        settings = self.store.settings
        if not settings.active() or not getattr(settings.events, event):
            return False
        return started is None or time.time() - started >= settings.min_seconds

    async def _finished(
        self, event: Event, session_id: str, started: float | None, error: str | None
    ) -> None:
        if not self._due(event, started):
            return
        # Only a reply needs the chat itself: its answer is the notice's body.
        chat = await (self._chat(session_id) if error is None else self._row(session_id))
        if chat is None or chat.get("parent_id"):  # a background task's chat
            return
        said = words(self.store.settings)
        if error is not None:
            body = said["failed"].format(error=_cut(error))
        else:
            body = answer(chat.get("entries") or []) or said["done"]
        await self._notify(event, chat, body)

    async def _waiting(self, session_id: str, run_id: str) -> None:
        """Tell about what the run waits on, once per call. A run younger
        than the threshold is given until then to be answered at the desk."""
        if not self._due("waiting", None):
            return
        run = await self._run(run_id)
        waits = (run or {}).get("waits_on") or {}
        if run is None or waits.get("kind") not in ("approval", "question"):
            return
        if not self._mark(run_id, waits["id"]):
            return
        started = self._starts.get(run_id) or run.get("started_at") or time.time()
        wait = started + self.store.settings.min_seconds - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
            run = await self._run(run_id)
            if run is None or ((run.get("waits_on") or {}).get("id")) != waits["id"]:
                return  # answered meanwhile
            if not self._due("waiting", None):
                return
        said = words(self.store.settings)
        if waits["kind"] == "approval":
            body = said["approve"].format(what=_call(waits["name"], waits.get("arguments")))
        else:
            question = _args(waits.get("arguments")).get("question")
            question = _cut(question) if isinstance(question, str) else ""
            body = said["question"].format(question=question) if question else said["answer"]
        # A background task's approval shows in the chat that started it.
        chat = await self._row(session_id)
        for _ in range(4):
            if chat is None or not chat.get("parent_id"):
                break
            chat = await self._row(chat["parent_id"])
        if chat is not None:
            await self._notify("waiting", chat, body)

    async def _notify(self, event: Event, chat: dict[str, Any], body: str) -> None:
        settings = self.store.settings
        title = _cut(chat.get("title") or "", 80) or words(settings)["untitled"]
        await self.send(Notice(event, title, body, chat["id"], link(settings, chat["id"])))

    # ----------------------------------------------------------- lovia API -

    async def _runs(self) -> list[dict[str, Any]]:
        res = await self.api.get("/api/runs")
        return res.json() if res.status_code == 200 else []  # type: ignore[no-any-return]

    async def _run(self, run_id: str) -> dict[str, Any] | None:
        return next((r for r in await self._runs() if r.get("run_id") == run_id), None)

    async def _row(self, session_id: str) -> dict[str, Any] | None:
        """The chat's row (title, parent), without its transcript."""
        res = await self.api.get("/api/sessions", params={"ids": session_id})
        rows = res.json() if res.status_code == 200 else []
        return rows[0] if rows else None  # type: ignore[no-any-return]

    async def _chat(self, session_id: str) -> dict[str, Any] | None:
        res = await self.api.get(f"/api/sessions/{quote(session_id)}")
        return res.json() if res.status_code == 200 else None  # type: ignore[no-any-return]
