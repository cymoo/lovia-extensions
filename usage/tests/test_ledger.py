"""The ledger on its own: how runs are filed (tasks under the chat that
started them, each under its model) and how the sums are cut."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from lovia_usage.app import Copier
from lovia_usage.ledger import Ledger, run_cost, summarize

ZONE = ZoneInfo("Asia/Shanghai")


def _at(day: str, hour: int = 12) -> float:
    return datetime.fromisoformat(f"{day}T{hour:02d}:00").replace(tzinfo=ZONE).timestamp()


def _run(at: float, chat: str = "c1", model: str = "m", task: bool = False, **n: int) -> Any:
    tokens = {"input": 1000, "output": 100, "cache_read": 0, "cache_write": 0, **n}
    return {"at": at, "chat": chat, "task": task, "model": model, **tokens}


class FakeLovia:
    """lovia's API as the copier reads it."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []
        self.chats: dict[str, dict[str, Any]] = {}  # top-level, as listed
        self.tasks: dict[str, dict[str, Any]] = {}  # only by id
        self.asked: list[str] = []

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.asked.append(req.url.path)
        q = req.url.params
        path = req.url.path
        if path == "/api/runs/history":
            since = float(q.get("since", "-inf"))
            rows = [r for r in self.runs if (r["finished_at"] or 0) > since]
            start = int(q["offset"])
            return httpx.Response(200, json=rows[start : start + int(q["limit"])])
        if path == "/api/sessions":
            rows = [] if q.get("archived") == "true" else list(self.chats.values())
            start = int(q["offset"])
            return httpx.Response(200, json=rows[start : start + int(q["limit"])])
        if path.startswith("/api/sessions/"):
            sid = path.rsplit("/", 1)[1]
            known = self.chats.get(sid) or self.tasks.get(sid)
            return httpx.Response(200, json=known or {"id": sid, "exists": False})
        if path == "/api/config":
            models = [
                {"id": "fast", "model": "openai:gpt-mini", "display_name": "Mini"},
                {"id": "big", "model": "anthropic:claude-x", "display_name": "Claude X"},
            ]
            return httpx.Response(200, json={"models": models, "roles": {"chat": "big"}})
        return httpx.Response(404)

    def run(self, rid: str, sid: str, at: float, inp: int = 1000, out: int = 100) -> None:
        usage = {"input_tokens": inp, "output_tokens": out, "cache_read_tokens": 0}
        self.runs.insert(0, {"run_id": rid, "session_id": sid, "finished_at": at, "usage": usage})


@pytest.fixture
def lovia() -> FakeLovia:
    return FakeLovia()


def _copier(tmp_path: Path, fake: FakeLovia) -> Copier:
    api = httpx.AsyncClient(transport=httpx.MockTransport(fake.handle), base_url="http://x")
    return Copier(Ledger.load(tmp_path / "ledger.json"), api)


async def test_a_task_counts_toward_the_chat_that_started_it(
    tmp_path: Path, lovia: FakeLovia
) -> None:
    lovia.chats["top"] = {"id": "top", "title": "Refactor", "model": None}
    lovia.chats["mini"] = {"id": "mini", "title": "Quick one", "model": "fast"}
    # A task of a task, the inner one on a model of its own.
    lovia.tasks["t1"] = {"id": "t1", "parent_id": "top", "model": None}
    lovia.tasks["t2"] = {"id": "t2", "parent_id": "t1", "model": "fast"}
    lovia.run("r1", "top", 100.0)
    lovia.run("r2", "t1", 101.0)
    lovia.run("r3", "t2", 102.0)
    lovia.run("r4", "mini", 103.0)
    lovia.run("r5", "removed", 104.0)  # a chat that is gone by now
    copier = _copier(tmp_path, lovia)
    await copier.sync()

    runs = copier.ledger.runs
    assert {r: (v["chat"], v["task"], v["model"]) for r, v in runs.items()} == {
        "r1": ("top", False, "anthropic:claude-x"),  # no pick: the default
        "r2": ("top", True, "anthropic:claude-x"),  # the chat's model
        "r3": ("top", True, "openai:gpt-mini"),  # its own
        "r4": ("mini", False, "openai:gpt-mini"),
        "r5": ("removed", False, "anthropic:claude-x"),
    }
    assert copier.ledger.labels == {"anthropic:claude-x": "Claude X", "openai:gpt-mini": "Mini"}
    assert copier.ledger.chats["removed"]["gone"] is True

    # Kept on disk; the next copy asks only for what finished since, and
    # looks up no task twice.
    assert json.loads((tmp_path / "ledger.json").read_text("utf-8"))["cursor"] == 104.0
    lovia.asked.clear()
    lovia.run("r6", "t2", 200.0)
    del lovia.chats["mini"]  # deleted meanwhile: its runs stay, marked
    await Copier(Ledger.load(tmp_path / "ledger.json"), copier.api).sync()
    ledger = Ledger.load(tmp_path / "ledger.json")
    assert ledger.runs["r6"]["chat"] == "top" and ledger.chats["mini"]["gone"] is True
    assert not [p for p in lovia.asked if p.startswith("/api/sessions/")]
    assert len(ledger.runs) == 6

    got = summarize(ledger, {}, "all", ZONE, now=300.0)
    top = got["chats"][0]
    assert top["id"] == "top" and top["runs"] == 4 and top["tasks"] == 3300


async def test_nothing_new_asks_for_nothing_more(tmp_path: Path, lovia: FakeLovia) -> None:
    copier = _copier(tmp_path, lovia)
    await copier.sync()
    assert lovia.asked == ["/api/runs/history"]


def test_periods_are_cut_at_local_midnight() -> None:
    ledger = Ledger(Path("unused"))
    ledger.runs = {
        "a": _run(_at("2026-12-12", 0) + 1),  # just after midnight, Shanghai
        "b": _run(_at("2026-12-11", 23)),
        "c": _run(_at("2026-12-06", 1)),
        "d": _run(_at("2026-12-05", 23)),  # 7 days back is one too many
        "e": _run(_at("2026-11-01"), model="n"),
    }
    now = _at("2026-12-12", 18)
    today = summarize(ledger, {}, "today", ZONE, now)
    assert today["totals"]["runs"] == 1 and today["unit"] == "hour"
    assert [b["at"] for b in today["series"]][:2] == ["2026-12-12T00", "2026-12-12T01"]
    assert len(today["series"]) == 24 and today["series"][0]["total"] == 1100

    week = summarize(ledger, {}, "7d", ZONE, now)
    assert week["totals"]["runs"] == 3 and week["unit"] == "day"
    assert [b["at"] for b in week["series"]] == [f"2026-12-{d:02d}" for d in range(6, 13)]
    assert summarize(ledger, {}, "30d", ZONE, now)["totals"]["runs"] == 4

    everything = summarize(ledger, {}, "all", ZONE, now)
    assert everything["totals"]["runs"] == 5 and everything["unit"] == "day"
    assert everything["series"][0]["at"] == "2026-11-01"
    assert [m["key"] for m in everything["known_models"]] == ["m", "n"]

    ledger.runs["old"] = _run(_at("2026-03-10"))
    longer = summarize(ledger, {}, "all", ZONE, now)
    assert longer["unit"] == "month"
    assert [b["at"] for b in longer["series"]][:3] == ["2026-03", "2026-04", "2026-05"]
    assert longer["series"][-1]["at"] == "2026-12"


def test_costs_price_cache_tokens_apart() -> None:
    run = _run(0, input=10_000, output=1_000, cache_read=6_000, cache_write=2_000)
    full = {"input": 3, "output": 15, "cache_read": 0.3, "cache_write": 3.75}
    assert run_cost(run, full) == pytest.approx(
        (2_000 * 3 + 6_000 * 0.3 + 2_000 * 3.75 + 1_000 * 15) / 1e6
    )
    # A blank cache price is the input price; no price at all is no cost.
    assert run_cost(run, {"input": 3, "output": 15}) == pytest.approx(
        (10_000 * 3 + 1_000 * 15) / 1e6
    )
    assert run_cost(run, {"cache_read": 1}) is None and run_cost(run, None) is None

    ledger = Ledger(Path("unused"))
    ledger.runs = {"a": run, "b": _run(0, model="free")}
    got = summarize(ledger, {"models": {"m": full}}, "all", None, now=0)
    assert got["totals"]["cost"] == pytest.approx(run_cost(run, full))
    assert got["totals"]["unpriced"] == 1_100
    assert [m["cost"] for m in got["models"]] == [pytest.approx(run_cost(run, full)), None]
