"""The ledger: every finished run's tokens, copied from lovia's run records,
and the sums the page shows.

lovia deletes a chat's run records with the chat, so the extension keeps its
own copy: a deleted chat's spend still counts. Each run is filed under the
chat at the top of its task tree (a background task's run counts toward the
chat that started it) and under the model it ran on.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

#: Days a period covers, today included; None: everything kept.
PERIODS: dict[str, int | None] = {"today": 1, "7d": 7, "30d": 30, "all": None}
#: Chats listed by name; the rest are counted.
TOP_CHATS = 10
#: Past this many days, "all" is drawn by month.
MONTHS_AFTER = 92

TOKENS = ("input", "output", "cache_read", "cache_write")


@dataclass
class Ledger:
    """What the extension keeps, in one JSON file."""

    path: Path
    #: run id → {at, chat, task, model, input, output, cache_read, cache_write}
    runs: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: chat id → {title, parent, model, gone}: what runs are filed by.
    chats: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: model key → the name Settings → Models gives it.
    labels: dict[str, str] = field(default_factory=dict)
    #: The newest ``finished_at`` copied: the next copy starts near it.
    cursor: float | None = None

    @classmethod
    def load(cls, path: Path) -> Ledger:
        if not path.exists():
            return cls(path)
        raw = json.loads(path.read_text("utf-8"))
        return cls(
            path,
            runs=raw.get("runs", {}),
            chats=raw.get("chats", {}),
            labels=raw.get("labels", {}),
            cursor=raw.get("cursor"),
        )

    def save(self) -> None:
        body = {
            "version": 1,
            "cursor": self.cursor,
            "runs": self.runs,
            "chats": self.chats,
            "labels": self.labels,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False), "utf-8")
        os.replace(tmp, self.path)

    def top(self, chat_id: str) -> tuple[str, str | None]:
        """The chat at the top of ``chat_id``'s task tree, and the model id
        nearest it: the task's own pick, else the chat's above it."""
        model, seen = None, set()
        while True:
            chat = self.chats.get(chat_id) or {}
            model = model or chat.get("model")
            parent = chat.get("parent")
            if not parent or parent in seen:
                return chat_id, model
            seen.add(chat_id)
            chat_id = parent


# ------------------------------------------------------------------ costs -


def run_cost(run: dict[str, Any], price: dict[str, Any] | None) -> float | None:
    """What a run cost at ``price`` (per million tokens), or None unpriced.

    ``input`` counts every prompt token, cached ones included (lovia's
    ``Usage``), so cache reads and writes are priced apart from the rest;
    a cache price left blank is the input price.
    """
    if not price or (price.get("input") is None and price.get("output") is None):
        return None
    base = price.get("input") or 0.0
    read = base if price.get("cache_read") is None else price["cache_read"]
    write = base if price.get("cache_write") is None else price["cache_write"]
    fresh = max(0, run["input"] - run["cache_read"] - run["cache_write"])
    return (
        fresh * base
        + run["cache_read"] * read
        + run["cache_write"] * write
        + run["output"] * (price.get("output") or 0.0)
    ) / 1e6


@dataclass
class _Sum:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    runs: int = 0
    tasks: int = 0  # tokens of background tasks' runs
    cost: float | None = None
    unpriced: int = 0  # tokens of runs whose model has no price

    def add(self, run: dict[str, Any], cost: float | None) -> None:
        for name in TOKENS:
            setattr(self, name, getattr(self, name) + run[name])
        total = run["input"] + run["output"]
        self.runs += 1
        if run["task"]:
            self.tasks += total
        if cost is None:
            self.unpriced += total
        else:
            self.cost = (self.cost or 0.0) + cost

    def out(self) -> dict[str, Any]:
        return {
            **{name: getattr(self, name) for name in TOKENS},
            "total": self.input + self.output,
            "runs": self.runs,
            "tasks": self.tasks,
            "cost": self.cost,
            "unpriced": self.unpriced,
        }


# ------------------------------------------------------------------- sums -


def _buckets(start: datetime, end: datetime, unit: str) -> list[str]:
    keys, at = [], start
    while at <= end:
        keys.append(_key(at, unit))
        if unit == "hour":
            at += timedelta(hours=1)
        elif unit == "day":
            at = (at + timedelta(days=1, hours=1)).replace(hour=0)
        else:
            at = (at.replace(day=1) + timedelta(days=32)).replace(day=1)
    return keys


def _key(at: datetime, unit: str) -> str:
    return at.strftime({"hour": "%Y-%m-%dT%H", "day": "%Y-%m-%d", "month": "%Y-%m"}[unit])


def summarize(
    ledger: Ledger,
    prices: dict[str, Any],
    period: str,
    zone: tzinfo | None,
    now: float,
) -> dict[str, Any]:
    """The page's numbers for ``period``, its days in ``zone`` (None: the
    server's own)."""
    days = PERIODS[period]
    today = datetime.fromtimestamp(now, zone).replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1) if days else None
    since = start.timestamp() if start else float("-inf")
    runs = [r for r in ledger.runs.values() if r["at"] >= since]

    first = start or (
        datetime.fromtimestamp(min(r["at"] for r in runs), zone).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        if runs
        else today
    )
    unit = (
        "hour" if period == "today" else "month" if (today - first).days > MONTHS_AFTER else "day"
    )
    end = today.replace(hour=23) if unit == "hour" else datetime.fromtimestamp(now, zone)
    series = {key: _Sum() for key in _buckets(first, end, unit)}

    by_price = prices.get("models", {})
    total, models, chats = _Sum(), {}, {}
    for run in runs:
        cost = run_cost(run, by_price.get(run["model"]))
        total.add(run, cost)
        key = _key(datetime.fromtimestamp(run["at"], zone), unit)
        series.setdefault(key, _Sum()).add(run, cost)
        models.setdefault(run["model"], _Sum()).add(run, cost)
        chats.setdefault(run["chat"], _Sum()).add(run, cost)

    def ranked(sums: dict[str, _Sum]) -> list[tuple[str, _Sum]]:
        return sorted(sums.items(), key=lambda kv: kv[1].input + kv[1].output, reverse=True)

    top = ranked(chats)
    return {
        "period": period,
        "unit": unit,
        "totals": total.out(),
        "series": [{"at": key, **s.out()} for key, s in sorted(series.items())],
        "models": [
            {"key": key, "label": ledger.labels.get(key) or key, **s.out()}
            for key, s in ranked(models)
        ],
        "chats": [
            {
                "id": chat_id,
                "title": (ledger.chats.get(chat_id) or {}).get("title"),
                "gone": bool((ledger.chats.get(chat_id) or {}).get("gone")),
                **s.out(),
            }
            for chat_id, s in top[:TOP_CHATS]
        ],
        "chats_more": max(0, len(top) - TOP_CHATS),
        "known_models": [
            {"key": key, "label": ledger.labels.get(key) or key}
            for key in sorted({r["model"] for r in ledger.runs.values()})
        ],
        "prices": prices,
        "empty": not ledger.runs,
    }
