"""The extension in a real ``lovia web``: runs are copied as they end, a
deleted chat's spend stays counted, and prices turn tokens into costs."""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

import pytest
from lovia.messages import Usage
from lovia.testing import call, text


def _said(words: str, inp: int, out: int, cached: int = 0) -> Any:
    usage = Usage(input_tokens=inp, output_tokens=out, cache_read_tokens=cached)
    return dataclasses.replace(text(words), usage=usage)


async def _chat(served: Any, message: str, session_id: str | None = None) -> str:
    body: dict[str, Any] = {"message": message}
    if session_id:
        body["session_id"] = session_id
    res = await served.client.post("/api/chat", json=body)
    assert res.status_code == 200, res.text
    return res.json()["session_id"]


async def _summary(served: Any, period: str = "today") -> dict[str, Any]:
    res = await served.client.get(
        "/ext/usage/summary", params={"period": period, "tz": "Asia/Shanghai"}
    )
    assert res.status_code == 200, res.text
    return res.json()


async def test_runs_are_counted_by_chat_and_model(lovia_web: Any, script: list[Any]) -> None:
    served = await lovia_web("usage", "lovia_usage:extension")
    assert (await _summary(served))["empty"] is True

    script += [_said("Hi.", 1200, 300, cached=800), _said("Sure.", 2000, 500, cached=1500)]
    budget = await _chat(served, "Plan the Q4 budget")
    await _chat(served, "And travel?", budget)
    script.append(_said("Done.", 400, 100))
    other = await _chat(served, "Write a haiku")

    got = await _summary(served)
    assert got["empty"] is False and got["unit"] == "hour" and len(got["series"]) == 24
    t = got["totals"]
    assert (t["input"], t["output"], t["cache_read"], t["runs"]) == (3600, 900, 2300, 3)
    assert t["total"] == 4500 and t["cost"] is None and t["unpriced"] == 4500
    assert sum(s["total"] for s in got["series"]) == 4500
    [model] = got["models"]
    assert model["key"] == "openai:gpt-x" and model["runs"] == 3
    assert [(c["id"], c["total"], c["runs"]) for c in got["chats"]] == [
        (budget, 4000, 2),
        (other, 500, 1),
    ]

    # Prices: per million tokens; cache reads priced apart from the rest.
    res = await served.client.put(
        "/ext/usage/prices",
        json={
            "currency": "¥",
            "models": {"openai:gpt-x": {"input": 2, "output": 8, "cache_read": 0.5}, "x": {}},
        },
    )
    assert res.status_code == 200 and list(res.json()["models"]) == ["openai:gpt-x"]
    t = (await _summary(served, "7d"))["totals"]
    assert t["cost"] == pytest.approx((1300 * 2 + 2300 * 0.5 + 900 * 8) / 1e6)
    assert t["unpriced"] == 0
    assert (await served.client.get("/ext/usage/prices")).json()["currency"] == "¥"

    # A deleted chat takes its run records with it in lovia; not here.
    res = await served.client.delete(f"/api/sessions/{budget}")
    assert res.status_code in (200, 204)
    for _ in range(100):  # the event reaches the listener
        chats = (await _summary(served))["chats"]
        if chats[0]["gone"]:
            break
        await asyncio.sleep(0.05)
    assert chats[0]["id"] == budget and chats[0]["gone"] and chats[0]["total"] == 4000
    assert (await _summary(served, "all"))["totals"]["total"] == 4500


async def test_a_background_task_counts_toward_its_chat(lovia_web: Any, script: list[Any]) -> None:
    served = await lovia_web("usage", "lovia_usage:extension")
    # The chat's turns, the task's, and the one its report brings (in a run
    # of its own, or in the chat's own if that is still going).
    script += [call("spawn_subagent", {"prompt": "dig"})] + [_said("ok", 100, 10)] * 3
    chat = await _chat(served, "Look into it in the background")
    for _ in range(200):
        got = await _summary(served)
        if got["totals"]["total"] == 2 + 3 * 110:
            break
        await asyncio.sleep(0.05)
    [only] = got["chats"]
    assert only["id"] == chat and only["total"] == 332 and only["runs"] in (2, 3)
    assert only["tasks"] == 110 and got["totals"]["tasks"] == 110


async def test_a_run_is_copied_when_it_ends(lovia_web: Any, script: list[Any]) -> None:
    served = await lovia_web("usage", "lovia_usage:extension")
    ledger = served.home / "extensions" / "usage" / "data" / "ledger.json"
    script.append(_said("Hi.", 100, 10))
    await _chat(served, "Hello")
    for _ in range(100):  # copied by the listener, before any page asks
        if ledger.exists() and '"input": 100' in ledger.read_text("utf-8"):
            break
        await asyncio.sleep(0.05)
    assert '"input": 100' in ledger.read_text("utf-8")


async def test_a_bad_period_is_refused(lovia_web: Any, script: list[Any]) -> None:
    served = await lovia_web("usage", "lovia_usage:extension")
    res = await served.client.get("/ext/usage/summary", params={"period": "year"})
    assert res.status_code == 422
    res = await served.client.put("/ext/usage/prices", json={"models": {"m": {"input": -1}}})
    assert res.status_code == 422


def test_an_older_lovia_is_refused_with_the_version(monkeypatch: pytest.MonkeyPatch) -> None:
    import lovia
    from lovia.exceptions import UserError

    import lovia_usage

    monkeypatch.setattr(lovia, "__version__", "0.9.445")
    with pytest.raises(UserError) as caught:
        lovia_usage.extension(None)  # type: ignore[arg-type]
    assert ".".join(map(str, lovia_usage.REQUIRES_LOVIA)) in str(caught.value)
