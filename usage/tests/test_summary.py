"""How runs are filed from lovia's run records (tasks under the chat that
started them, each under the model it names) and how the sums are cut."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from lovia_usage import app
from lovia_usage.summary import run_cost, summarize

ZONE = ZoneInfo("Asia/Shanghai")


def _at(day: str, hour: int = 12) -> float:
    return datetime.fromisoformat(f"{day}T{hour:02d}:00").replace(tzinfo=ZONE).timestamp()


def _run(at: float, chat: str | None = "c1", model: str | None = "m", **n: int) -> Any:
    tokens = {"input": 1000, "output": 100, "cache_read": 0, "cache_write": 0, **n}
    return {"at": at, "chat": chat, "task": False, "model": model, **tokens}


def _sums(runs: list[Any], prices: Any = None, period: str = "all", now: float = 0) -> Any:
    return summarize(runs, {}, {}, prices or {}, period, ZONE, now)


class FakeLovia:
    """lovia's API as the extension reads it."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []  # newest started first
        self.chats: dict[str, dict[str, Any]] = {}
        self.asked: list[httpx.URL] = []
        #: Runs that start while the first page is read.
        self.starting: list[dict[str, Any]] = []

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.asked.append(req.url)
        q = req.url.params
        if req.url.path == "/api/runs/history":
            start = int(q["offset"])
            page = self.runs[start : start + int(q["limit"])]
            self.runs[:0], self.starting = self.starting, []
            return httpx.Response(200, json=page)
        if req.url.path == "/api/sessions":
            ids = q["ids"].split(",")
            assert len(ids) <= app.IDS
            return httpx.Response(200, json=[self.chats[i] for i in ids if i in self.chats])
        if req.url.path == "/api/config":
            models = [
                {"id": "fast", "model": "openai:gpt-mini", "display_name": "Mini"},
                {"id": "big", "model": "anthropic:claude-x", "display_name": "Claude X"},
            ]
            return httpx.Response(200, json={"models": models})
        return httpx.Response(404)

    def chat(self, sid: str, title: str | None = None, parent: str | None = None) -> None:
        self.chats[sid] = {"id": sid, "title": title, "parent_id": parent}

    def run(self, rid: str, sid: str | None, model: str | None, **over: Any) -> dict[str, Any]:
        usage = {"input_tokens": 1000, "output_tokens": 100, "cache_read_tokens": 0}
        row = {"run_id": rid, "session_id": sid, "model": model, "finished_at": 100.0}
        self.runs.append({**row, "usage": usage, **over})
        return self.runs[-1]


async def test_runs_are_filed_by_their_top_chat_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app, "PAGE", 3)
    monkeypatch.setattr(app, "IDS", 2)
    lovia = FakeLovia()
    lovia.chat("top", "Refactor")
    lovia.chat("mini", "Quick one")
    lovia.chat("t1", "dig", parent="top")
    lovia.chat("t2", "dig deeper", parent="t1")  # a task of a task
    lovia.run("r1", "top", "claude-x")
    lovia.run("r2", "t1", "claude-x")
    lovia.run("r3", "t2", "gpt-mini")
    lovia.run("r4", "mini", "gpt-mini")
    lovia.run("r5", None, "claude-x")  # its chat was deleted: still spent
    lovia.run("r6", "mini", None)  # from before lovia named the model
    lovia.run("r7", "top", "claude-x", finished_at=None)  # still going
    lovia.run("r8", "top", "claude-x", usage=None)  # called no model
    # One starts while the first page is read: the rest move one down.
    lovia.starting = [{**lovia.runs[0], "run_id": "new", "finished_at": None}]

    runs, titles, labels = await app.read(
        httpx.AsyncClient(transport=httpx.MockTransport(lovia.handle), base_url="http://x")
    )
    assert [(r["chat"], r["task"], r["model"]) for r in runs] == [
        ("top", False, "claude-x"),
        ("top", True, "claude-x"),
        ("top", True, "gpt-mini"),
        ("mini", False, "gpt-mini"),
        (None, False, "claude-x"),
        ("mini", False, None),
    ]
    assert titles["top"] == "Refactor"
    assert labels == {"gpt-mini": "Mini", "claude-x": "Claude X"}
    # Chats are read by id, the tasks' parents after them; never one by one.
    assert not [u for u in lovia.asked if u.path.startswith("/api/sessions/")]

    got = summarize(runs, titles, labels, {}, "all", ZONE, now=200.0)
    assert [(c["id"], c["title"], c["gone"], c["runs"], c["tasks"]) for c in got["chats"]] == [
        ("top", "Refactor", False, 3, 2200),
        ("mini", "Quick one", False, 2, 0),
        (None, None, True, 1, 0),
    ]
    assert [(m["key"], m["label"], m["runs"]) for m in got["models"]] == [
        ("claude-x", "Claude X", 3),
        ("gpt-mini", "Mini", 2),
        (None, None, 1),
    ]
    assert got["totals"]["runs"] == 6
    # No price for runs whose model is unknown: it would be a guess.
    assert [m["key"] for m in got["known_models"]] == ["claude-x", "gpt-mini"]


def test_periods_are_cut_at_local_midnight() -> None:
    runs = [
        _run(_at("2026-12-12", 0) + 1),  # just after midnight, Shanghai
        _run(_at("2026-12-11", 23)),
        _run(_at("2026-12-06", 1)),
        _run(_at("2026-12-05", 23)),  # 7 days back is one too many
        _run(_at("2026-11-01"), model="n"),
    ]
    now = _at("2026-12-12", 18)
    today = _sums(runs, period="today", now=now)
    assert today["totals"]["runs"] == 1 and today["unit"] == "hour"
    assert [b["at"] for b in today["series"]][:2] == ["2026-12-12T00", "2026-12-12T01"]
    assert len(today["series"]) == 24 and today["series"][0]["total"] == 1100

    week = _sums(runs, period="7d", now=now)
    assert week["totals"]["runs"] == 3 and week["unit"] == "day"
    assert [b["at"] for b in week["series"]] == [f"2026-12-{d:02d}" for d in range(6, 13)]
    assert _sums(runs, period="30d", now=now)["totals"]["runs"] == 4

    everything = _sums(runs, now=now)
    assert everything["totals"]["runs"] == 5 and everything["unit"] == "day"
    assert everything["series"][0]["at"] == "2026-11-01"
    assert [m["key"] for m in everything["known_models"]] == ["m", "n"]

    longer = _sums([*runs, _run(_at("2026-03-10"))], now=now)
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

    got = _sums([run, _run(0, model="free"), _run(0, model=None)], {"models": {"m": full}})
    assert got["totals"]["cost"] == pytest.approx(run_cost(run, full))
    assert got["totals"]["unpriced"] == 2_200
    assert [m["cost"] for m in got["models"]] == [pytest.approx(run_cost(run, full)), None, None]


def test_a_price_kept_under_a_vendor_prefix_still_counts(tmp_path: Path) -> None:
    path = tmp_path / "prices.json"
    path.write_text('{"models": {"anthropic:claude-x": {"input": 3}, "gpt-y": {"input": 1}}}')
    models = app.load_prices(path).models
    assert models["claude-x"].input == 3 and models["gpt-y"].input == 1
