"""The extension on a running ``lovia web``: what a run leaves in the record,
and what the routes make of it."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from lovia import Usage
from lovia.transcript import AssistantTextEntry, InputEntry

from lovia_inspector import report
from lovia_inspector.store import Leg, Store, project

SUMMARY = (
    "## Session intent\nfix\n## Current state\nhalf\n## Key facts & decisions\n- one\n"
    "## Artifacts\n- a.py\n## Constraints & preferences\n- none\n## Next steps\n- go"
)


async def sent(web: Any, call_id: int) -> list[Any]:
    """Every entry the call sent, as stored, in the order it was sent."""
    detail = await web.detail(call_id, expand=True)
    hashes = [detail["system"]["hash"], *(row["hash"] for row in detail["rows"])]
    return [await web.body(digest) for digest in hashes]


async def test_the_record_is_what_the_model_was_sent(
    inspected: Any, script: Any, turn: Any
) -> None:
    (inspected.served.workspace / "notes.txt").write_text("remember the milk", "utf-8")
    script += [turn.called("read_file", {"path": "notes.txt"}), turn.said("Milk.")]
    chat = await inspected.chat("What do my notes say?")
    script += [turn.said("Nothing else.")]
    await inspected.chat("Anything else?", chat)

    calls = await inspected.calls(chat)
    assert [c["status"] for c in calls] == ["ok", "ok", "ok"]
    assert len(script.seen) == 3
    for call, entries in zip(calls, script.seen, strict=True):
        names: dict[str, str] = {}
        assert await sent(inspected, call["id"]) == [project(e, names)[3] for e in entries]

    # Stored once: the three requests share their system prompt and history.
    blobs = {
        row["hash"]
        for call in calls
        for row in (await inspected.detail(call["id"], expand=True))["rows"]
    }
    assert len(blobs) == len(script.seen[-1]) - 1


async def test_a_call_is_shown_against_the_one_before(
    inspected: Any, script: Any, turn: Any
) -> None:
    (inspected.served.workspace / "notes.txt").write_text("remember the milk", "utf-8")
    script += [
        turn.called("read_file", {"path": "notes.txt"}, 900, 20, write=900),
        turn.said("Milk.", 1_000, 5, read=900),
    ]
    chat = await inspected.chat("What do my notes say?")
    script += [turn.said("Nothing else.", 1_100, 6, read=1_000)]
    await inspected.chat("Anything else?", chat)
    one, two, three = await inspected.calls(chat)

    first = await inspected.detail(one["id"])
    assert first["first"] and first["cache"] is None and first["parted"] is None
    assert first["system"]["changed"] is None and first["tools"]["changed"] is None
    assert [(r["state"], r["kind"], r["name"]) for r in first["rows"]] == [("new", "user", "user")]
    assert first["returned"] == {"text": 0, "calls": 1}
    assert (first["input"], first["output"], first["finish_reason"]) == (900, 20, "tool_calls")

    second = await inspected.detail(two["id"])
    assert second["system"]["changed"] is False and second["tools"]["changed"] is False
    assert second["rows"][0] == {"state": "same", "count": 1}
    assert [(r["state"], r["kind"], r["name"]) for r in second["rows"][1:]] == [
        ("new", "tool_call", "read_file"),
        ("new", "tool_result", "read_file"),
    ]
    assert second["cache"] is None and second["cache_read"] == 900
    assert second["returned"] == {"text": 5, "calls": 0}

    # The next run sends the same history, then the reply and the new message.
    third = await inspected.detail(three["id"])
    assert third["rows"][0] == {"state": "same", "count": 3}
    assert [(r["state"], r["kind"]) for r in third["rows"][1:]] == [
        ("new", "assistant"),
        ("new", "user"),
    ]
    opened = (await inspected.detail(three["id"], expand=True))["rows"]
    assert [r["state"] for r in opened] == ["same", "same", "same", "new", "new"]
    assert await inspected.body(opened[2]["hash"]) == await inspected.body(
        second["rows"][2]["hash"]
    )
    assert [c["flags"] for c in (one, two, three)] == [[], [], []]


async def test_calls_are_listed_under_the_message_they_answer(
    inspected: Any, script: Any, turn: Any
) -> None:
    (inspected.served.workspace / "notes.txt").write_text("remember the milk", "utf-8")
    script += [turn.called("read_file", {"path": "notes.txt"}, 900), turn.said("Milk.", 1_000)]
    chat = await inspected.chat("What do my notes say?")
    script += [turn.said("Nothing else.", 1_100)]
    await inspected.chat("Anything else?", chat)

    found = await inspected.listing(chat)
    assert found["selected"] is None and found["largest"] == 1_100
    assert [(g["label"], g["mine"], g["calls"]) for g in found["groups"]] == [
        ("What do my notes say?", True, 2),
        ("Anything else?", True, 1),
    ]
    assert [[i["n"] for i in g["items"]] for g in found["groups"]] == [[1, 2], [1]]
    one, two, three = await inspected.calls(chat)

    # A user message names its first call; a reply, wherever in it, the call
    # that wrote its end (lovia names a reply by its first entry).
    messages = await inspected.messages(chat)
    asked = [m for m in messages if m["role"] == "user"]
    assert [g["entry"] for g in found["groups"]] == [
        {"run": m["at"]["run"], "index": m["at"]["first"]} for m in asked
    ]
    for message, call in zip(asked, (one, three), strict=True):
        at = message["at"]
        picked = await inspected.listing(chat, run=at["run"], index=at["first"])
        assert picked["selected"] == call["id"]
    for call, answer in ((one, two), (two, two), (three, three)):
        detail = await inspected.detail(call["id"])
        picked = await inspected.listing(chat, run=detail["run_id"], index=detail["out_first"])
        assert picked["selected"] == answer["id"]
    reply = messages[-1]["at"]
    assert (await inspected.listing(chat, run=reply["run"], index=reply["last"]))[
        "selected"
    ] == three["id"]
    assert (await inspected.listing(chat, run="no-such-run", index=0))["selected"] is None


async def test_an_overflow_and_the_compaction_that_answered_it(
    inspected: Any, script: Any, turn: Any
) -> None:
    (inspected.served.workspace / "a.py").write_text("x = 1  # one\n" * 400, "utf-8")
    script += [
        turn.called("read_file", {"path": "a.py"}, 3_000, 20, write=3_000),
        turn.called("read_file", {"path": "a.py"}, 5_000, 20, read=3_000),
        turn.said("One. " * 200, 7_000, 900, read=5_000),
    ]
    chat = await inspected.chat("Read a.py twice.")
    script += [turn.said("Two. " * 200, 8_000, 900, read=7_000)]
    await inspected.chat("Go on.", chat)
    script += [turn.overflow(), turn.said(SUMMARY, 9_000, 300)]
    script += [turn.said("Three.", 3_000, 5, read=400)]
    await inspected.chat("And then?", chat)

    found = await inspected.listing(chat)
    items = found["groups"][-1]["items"]
    assert [i["kind"] for i in items] == ["call", "compaction", "call"]
    over, compaction, retried = items
    assert (over["status"], over["flags"], over["input"]) == ("overflow", ["overflow"], None)
    assert compaction["reactive"] is True and compaction["before"] > compaction["after"]
    assert (retried["status"], retried["flags"]) == ("ok", ["cache"])

    detail = await inspected.detail(over["id"])
    assert detail["returned"] is None and detail["cache"] is None and detail["took"] is not None
    detail = await inspected.detail(retried["id"])
    assert detail["cache"]["why"] == ["compaction"]
    assert detail["parted"]["at"] == 1 and detail["parted"]["replaced"] == 1
    assert detail["compaction"]["usage"] == {"input": 9_000, "output": 300}
    assert detail["rows"][0]["state"] == "replaced"
    assert "<context_summary>" in str(await inspected.body(detail["rows"][0]["hash"]))


async def test_a_retry_a_failure_and_a_stop(
    inspected: Any, script: Any, turn: Any, gated: Any, until: Any
) -> None:
    script += [turn.busy(), turn.said("There.", 100, 8_192, finish="length")]
    chat = await inspected.chat("Hello")
    (call,) = await inspected.calls(chat)
    assert call["flags"] == ["length", "retry"]
    detail = await inspected.detail(call["id"])
    assert [(r["attempt"], r["status"], r["error"]) for r in detail["retries"]] == [
        (1, 529, "ProviderError")
    ]
    assert len(script.seen) == 2  # one call, sent twice

    # The script is out of turns: the provider fails.
    await inspected.client.post("/api/chat", json={"message": "Again", "session_id": chat})
    _, failed = await inspected.calls(chat)
    assert (failed["status"], failed["flags"]) == ("failed", ["failed"])
    assert "canned responses" in (await inspected.detail(failed["id"]))["error"]

    gate = gated(turn.said("Never said."))
    script.append(gate)
    body = {"message": "Once more", "session_id": chat}
    running = asyncio.create_task(inspected.client.post("/api/chat/stream", json=body))
    await until(lambda: gate.reached)
    *_, live = await inspected.calls(chat)
    assert (live["status"], live["took"]) == ("running", None)
    found = await inspected.listing(chat)
    assert found["groups"][-1]["label"] == "Once more" and found["groups"][-1]["entry"] is None
    res = await inspected.client.post("/api/chat/cancel", params={"session_id": chat})
    assert res.status_code == 200, res.text
    await running  # a stop cuts the request in flight: the gate never opens
    *_, stopped = await inspected.calls(chat)
    assert (stopped["id"], stopped["status"]) == (live["id"], "cancelled")


async def test_a_page_can_follow_a_run(
    inspected: Any, script: Any, turn: Any, gated: Any, until: Any
) -> None:
    """The mark the listing carries differs once there is more to read."""

    async def mark() -> str:
        res = await inspected.client.get(f"/ext/inspector/chats/{chat}/mark")
        assert res.status_code == 200, res.text
        return str(res.json()["mark"])

    script.append(turn.said("Hi.", 100, 5))
    chat = await inspected.chat("Hello")
    ended = await inspected.listing(chat)
    assert ended["live"] is False and ended["mark"] == await mark()

    (inspected.served.workspace / "a.py").write_text("x = 1\n", "utf-8")
    first, second = gated(turn.called("read_file", {"path": "a.py"})), gated(turn.said("Read."))
    script += [first, second]
    running = asyncio.create_task(inspected.chat("Read a.py", chat))
    await until(lambda: first.reached)
    going = await inspected.listing(chat)
    assert going["live"] is True and going["mark"] != ended["mark"]
    first.open()
    await until(lambda: second.reached)

    async def moved() -> bool:  # with nobody reading the listing
        return await mark() != going["mark"]

    await until(moved)
    assert len((await inspected.listing(chat))["groups"][-1]["items"]) == 2
    second.open()
    await running
    assert (await inspected.listing(chat))["live"] is False


async def test_paused_it_records_nothing(inspected: Any, script: Any, turn: Any) -> None:
    client = inspected.client
    status = (await client.get("/ext/inspector/status")).json()
    assert status == {"paused": False, "bytes": status["bytes"], "cap": 200 * 1024**2, "days": 7}
    res = await client.put("/ext/inspector/status", json={"paused": True})
    assert res.json()["paused"] is True

    script += [turn.said("Hi.")]
    chat = await inspected.chat("Hello")
    assert (await inspected.listing(chat))["groups"] == []
    unseen = (await inspected.messages(chat))[-1]["at"]

    await client.put("/ext/inspector/status", json={"paused": False})
    script += [turn.said("Still here.")]
    await inspected.chat("Hello again", chat)
    (call,) = await inspected.calls(chat)
    # Its first recorded call: what came before is there, and not new.
    detail = await inspected.detail(call["id"])
    assert detail["first"]
    assert [r["state"] for r in detail["rows"]] == ["earlier", "new"]
    assert detail["rows"][0]["count"] == 2
    # The reply sent while paused names no call, not the one that came next.
    found = await inspected.listing(chat, run=unseen["run"], index=unseen["first"])
    assert len(found["groups"]) == 1 and found["selected"] is None


async def test_clearing_deleting_and_rewinding(
    inspected: Any, script: Any, turn: Any, until: Any
) -> None:
    client = inspected.client
    script += [turn.said("One."), turn.said("Two."), turn.said("Other.")]
    chat = await inspected.chat("First")
    await inspected.chat("Second", chat)
    other = await inspected.chat("Elsewhere")

    # Rewinding to the second message cuts its call.
    second = [m for m in await inspected.messages(chat) if m["role"] == "user"][1]
    res = await client.post(f"/api/sessions/{chat}/rewind", json={"ref": second["ref"]})
    assert res.status_code == 200, res.text

    async def left() -> int:
        return len(await inspected.calls(chat))

    await until(lambda: _is(left, 1))
    assert len(await inspected.calls(other)) == 1

    # Clearing a chat's record leaves the other's; deleting a chat clears its own.
    assert (await client.delete(f"/ext/inspector/chats/{chat}")).status_code == 204
    assert await left() == 0
    (kept,) = await inspected.calls(other)
    sent = (await inspected.detail(kept["id"]))["rows"][0]["hash"]
    assert (await client.delete(f"/api/sessions/{other}")).status_code == 200

    async def gone() -> bool:
        return bool((await client.get(f"/ext/inspector/calls/{kept['id']}")).status_code == 404)

    await until(gone)
    res = await client.get(f"/ext/inspector/blobs/{sent}")
    assert (res.status_code, res.json()["detail"]) == (404, "no longer kept")
    # A chat that is gone says so; one whose record was cleared is only empty.
    res = await client.get(f"/ext/inspector/chats/{other}")
    assert (res.status_code, res.json()["detail"]) == (404, "no such chat")
    assert (await inspected.listing(chat))["groups"] == []

    script += [turn.said("Back.")]
    again = await inspected.chat("Once more")
    assert (await client.delete("/ext/inspector/all")).status_code == 204
    assert (await inspected.listing(again))["groups"] == []


async def _is(count: Any, n: int) -> bool:
    return bool(await count() == n)


def test_what_one_call_only_was_sent_is_marked(tmp_path: Path) -> None:
    """A reminder injected into one request: after the transcript's entries,
    and never part of what the next call is compared with."""
    store = Store(tmp_path)
    store.start()
    leg = Leg("chat", "run")
    system, asked = InputEntry("system", "Be brief."), InputEntry("user", "hi", origin="user")
    said, more = AssistantTextEntry("hello"), InputEntry("user", "more", origin="user")
    now = time.time()
    store.run(
        store.open_call, leg, now, 1, "m", 1, [system, asked, InputEntry("user", "note")], [], 2
    )
    store.run(store.close_call, leg, "ok", 0.1, None, None, None, "stop", 2, [said])
    store.run(store.open_call, leg, now, 2, "m", 0, [system, asked, said, more], [{"name": "t"}], 4)
    with store.read() as db:
        one, two = report.call_detail(db, 1), report.call_detail(db, 2)
    store.stop()

    assert one is not None and two is not None
    assert [(r["state"], r["name"]) for r in one["rows"]] == [("new", "user"), ("injected", None)]
    assert two["rows"][0] == {"state": "same", "count": 1}
    assert [r["state"] for r in two["rows"][1:]] == ["new", "new"]
    assert two["parted"] is None
    assert two["tools"]["changed"] is True and two["tools"]["added"] == ["t"]
    assert (two["status"], two["returned"]) == ("running", None)


def test_how_two_requests_part() -> None:
    assert report.diff(None, ["a", "b"]) == (["earlier", "new"], None)
    assert report.diff(["a", "b"], ["a", "b", "c"]) == (["same", "same", "new"], None)
    # A summary in place of the first two; the tail the two share is not new.
    states, parted = report.diff(["a", "b", "c", "d"], ["s", "c", "d", "e"])
    assert states == ["replaced", "same", "same", "new"]
    assert parted == {"at": 1, "dropped": 2, "replaced": 1}
    states, parted = report.diff(["a", "b", "c"], ["a", "c"])
    assert states == ["same", "same"] and parted == {"at": 2, "dropped": 1, "replaced": 0}
    # An entry sent twice: the copy that stays answers one of them only.
    states, parted = report.diff(["a", "b", "a", "c"], ["a", "c"])
    assert states == ["same", "same"] and parted == {"at": 2, "dropped": 2, "replaced": 0}
    states, parted = report.diff(["a", "b", "b"], ["a", "s", "b", "b", "b"])
    assert states == ["same", "replaced", "same", "same", "new"]
    assert parted == {"at": 2, "dropped": 0, "replaced": 1}


def test_a_missed_cache() -> None:
    assert not report.missed(900, 1_000)
    assert report.missed(400, 1_000)
    assert not report.missed(0, 0)  # nothing was cached to miss
    assert not report.missed(None, 0)


def test_a_miss_needs_a_cache_to_have_missed(tmp_path: Path) -> None:
    """The list and the call agree, and neither calls a miss what follows a
    call that cached nothing: another model's, or a provider that reports none."""
    store = Store(tmp_path)
    store.start()
    asked = [InputEntry("system", "Be brief."), InputEntry("user", "hi")]
    usages = [("a", 0, 0), ("b", 0, 0), ("b", 0, 900), ("b", 100, 0), ("a", 0, 0)]
    for model, read, write in usages:
        leg = Leg("chat", f"run-{model}")
        usage = Usage(input_tokens=1_000, cache_read_tokens=read, cache_write_tokens=write)
        store.run(store.open_call, leg, time.time(), 1, model, 0, asked, [], 2)
        store.run(store.close_call, leg, "ok", 0.1, None, usage, None, "stop", 2)
    with store.read() as db:
        listed = report.listing(db, "chat", {}, None)
        details = [report.call_detail(db, n) for n in range(1, 6)]
        # One moment's record: a clear meanwhile takes nothing from this read.
        store.run(store.forget, None)
        assert report.call_detail(db, 4) == details[3]
    store.stop()

    items = sorted((i for g in listed["groups"] for i in g["items"]), key=lambda i: i["id"])
    flagged = [bool(i["flags"]) for i in items]
    assert flagged == [d is not None and d["cache"] is not None for d in details]
    assert flagged == [False, False, False, True, False]
    with store.read() as db:
        assert report.call_detail(db, 4) is None


def test_a_miss_names_every_cause_that_holds(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.start()
    leg, now = Leg("chat", "run"), time.time()
    sent = [
        ([InputEntry("system", "Be brief."), InputEntry("user", "hi")], [], 0, 900),
        ([InputEntry("system", "Be long."), InputEntry("user", "hi")], [{"name": "shell"}], 0, 900),
        ([InputEntry("system", "Be long."), InputEntry("user", "hi")], [{"name": "shell"}], 0, 0),
    ]
    for n, (asked, tools, read, write) in enumerate(sent):
        usage = Usage(input_tokens=1_000, cache_read_tokens=read, cache_write_tokens=write)
        store.run(store.open_call, leg, now + n * 400, 1, "m", 0, asked, tools, 2)
        store.run(store.close_call, leg, "ok", 0.1, None, usage, None, "stop", 2)
    with store.read() as db:
        details = [report.call_detail(db, n) for n in (2, 3)]
    store.stop()
    assert [d and d["cache"]["why"] for d in details] == [["tools", "system", "idle"], ["idle"]]


def test_an_overflow_says_whether_the_run_went_on(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.start()
    leg, asked = Leg("chat", "run"), [InputEntry("user", "hi")]
    for _ in range(2):
        store.run(store.open_call, leg, time.time(), 1, "m", 0, asked, [], 1)
        store.run(store.close_call, leg, "overflow", 0.1)
    with store.read() as db:
        one, two = report.call_detail(db, 1), report.call_detail(db, 2)
    store.stop()
    assert one is not None and two is not None
    assert (one["resent"], two["resent"]) == (True, False)


def test_it_needs_the_lovia_its_readmes_name(host: Any) -> None:
    assert host.extra == ["lovia[web]>=1.3.0"]
    assert host.readmes == {"README.md": {"1.3.0"}, "README-zh.md": {"1.3.0"}}
