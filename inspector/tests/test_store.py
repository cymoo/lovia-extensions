"""The store on its own: what an entry is stored as, that content is kept
once, and what pruning, clearing and a rewind delete."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from lovia.parts import ImagePart, TextPart
from lovia.transcript import AssistantTextEntry, InputEntry, ToolCallEntry, ToolResultEntry

from lovia_inspector import store as stores
from lovia_inspector.store import Leg, Store, project, read_view, unpack

DAY = 86_400
SYSTEM = InputEntry("system", "You are helpful.")
TOOLS = [{"name": "shell", "description": "Run a command"}]


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    made = Store(tmp_path)
    made.start()
    yield made
    made.stop()


def call(store: Store, leg: Leg, entries: list[Any], at: float | None = None, n: int = 0) -> None:
    """One finished call that sent ``entries`` and produced one more."""
    store.run(store.open_call, leg, at or time.time(), 1, "m", 0, entries, TOOLS, n)
    store.run(store.close_call, leg, "ok", 0.1, None, None, None, "stop", n)


def table(store: Store, sql: str) -> list[Any]:
    with store.read() as db:
        return [tuple(row) for row in db.execute(sql)]


def views(store: Store) -> list[list[str]]:
    with store.read() as db:
        rows = db.execute("SELECT view, chunks FROM calls ORDER BY id").fetchall()
        return [read_view(db, view, chunks) for view, chunks in rows]


def test_an_entry_is_stored_without_what_the_model_is_never_sent() -> None:
    names: dict[str, str] = {}
    assert project(ToolCallEntry("c1", "shell", '{"command":"ls"}'), names)[:3] == (
        "tool_call",
        "shell",
        16,
    )
    kind, name, size, data = project(ToolResultEntry("c1", "a.txt", raw=object()), names)
    assert (kind, name, size) == ("tool_result", "shell", 5)
    assert "raw" not in data

    picture = ImagePart(data="QUJD" * 1000, mime_type="image/png")
    kind, name, size, data = project(
        InputEntry("user", [TextPart("look"), picture], origin="user"), names
    )
    assert (kind, name, size) == ("user", "user", 4)
    stub = data["content"][1]
    assert "data" not in stub
    assert (stub["type"], stub["mime_type"], stub["bytes"]) == ("image", "image/png", 3000)
    assert len(stub["sha"]) == 16


def test_content_is_stored_once_across_calls_and_runs(store: Store) -> None:
    asked, said = InputEntry("user", "hi"), AssistantTextEntry("hello")
    first = Leg("chat", "run-1")
    call(store, first, [SYSTEM, asked])
    call(store, first, [SYSTEM, asked, said, InputEntry("user", "more")])
    # A later run has objects of its own for the same history.
    again = Leg("chat", "run-2")
    call(store, again, [InputEntry("system", "You are helpful."), InputEntry("user", "hi")])

    one, two, three = views(store)
    assert two[:2] == one == three
    assert table(store, "SELECT count(*) FROM blobs") == [(5,)]  # 4 entries + the tools


def test_a_long_request_is_listed_in_runs_its_calls_share(store: Store) -> None:
    leg = Leg("chat", "run")
    entries = [SYSTEM, *(InputEntry("user", f"message {n}") for n in range(150))]
    call(store, leg, entries)
    call(store, leg, [*entries, AssistantTextEntry("reply")])
    call(store, Leg("chat", "run-2"), [*entries, AssistantTextEntry("other")])

    one, two, three = views(store)
    assert len(one) == 151 and two[:151] == one == three[:151] and two[151] != three[151]
    # 153 entries and the tools, and the two full runs of 64, once each.
    assert table(store, "SELECT kind, count(*) FROM blobs WHERE kind = 'view'") == [("view", 2)]
    assert table(store, "SELECT count(*) FROM blobs") == [(156,)]
    assert table(store, "SELECT chunks, length(view) FROM calls ORDER BY id") == [
        (2, 8 * (2 + 23)),
        (2, 8 * (2 + 24)),
        (2, 8 * (2 + 24)),
    ]
    store.run(store.forget, None)
    assert table(store, "SELECT count(*) FROM blobs") == [(0,)]


def test_only_what_follows_the_shared_start_is_hashed_again(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    hashed: list[Any] = []
    real = stores.project
    monkeypatch.setattr(stores, "project", lambda e, names: hashed.append(e) or real(e, names))
    leg = Leg("chat", "run")
    a, b, c = (InputEntry("user", text) for text in "abc")
    call(store, leg, [SYSTEM, a, b])
    call(store, leg, [SYSTEM, a, b, c])
    assert hashed == [SYSTEM, a, b, c]

    # A stand-in takes b's place: from there on, the objects are looked at again.
    summary = InputEntry("user", "summary")
    call(store, leg, [SYSTEM, a, summary, c])
    assert hashed[4:] == [summary, c]
    one, two, three = views(store)
    assert two[:3] == one and three[:2] == two[:2] and three[3] == two[3] and three[2] != two[2]

    # An object made for one call may give its id to a later one: the leg
    # holds the last call's entries, so a match is the same object.
    assert leg.sent[0] == [SYSTEM, a, summary, c] and leg.sent[1] == [id(e) for e in leg.sent[0]]


def test_the_start_two_requests_share() -> None:
    shared = stores._shared
    assert shared([], [1, 2]) == 0
    assert shared([1, 2], [1, 2, 3]) == 2
    assert shared([1, 2, 3], [1, 2]) == 2
    assert shared([1, 2, 3, 4], [1, 2, 9, 4]) == 2
    assert shared([1, 2], [9, 2]) == 0
    assert all(
        shared(list(range(n)), [*range(k), -1, *range(k + 1, n)]) == k
        for n in range(1, 20)
        for k in range(n)
    )


def test_a_huge_entry_keeps_its_two_ends(store: Store) -> None:
    leg = Leg("chat", "run")
    huge = "a" * 200_000 + "b" * 200_000
    call(store, leg, [SYSTEM, ToolResultEntry("c1", huge)])
    with store.read() as db:
        body = unpack(db.execute("SELECT body FROM blobs WHERE kind = 'tool_result'").fetchone()[0])
    assert body["truncated"] > 400_000
    assert len(body["output"]) < 2 * stores.KEEP + 100
    assert body["output"].startswith("aaa") and body["output"].endswith("bbb")
    assert "[… 272000 …]" in body["output"]

    # The limit is in bytes: 100,000 characters of three bytes each are over it.
    wide = "\U00004e2d" * 50_000 + "\U00006587" * 50_000
    assert len(wide) < stores.ENTRY_MAX < len(wide.encode())
    call(store, leg, [SYSTEM, InputEntry("user", wide)])
    with store.read() as db:
        body = unpack(db.execute("SELECT body FROM blobs WHERE kind = 'user'").fetchone()[0])
    assert body["truncated"] > 300_000
    assert len(body["content"].encode()) < 2 * stores.KEEP + 100
    assert body["content"][0] == wide[0] and body["content"][-1] == wide[-1]


def test_a_call_is_dropped_after_seven_days_with_what_only_it_sent(store: Store) -> None:
    now = time.time()
    shared = InputEntry("user", "in both")
    call(
        store, Leg("old", "run-1"), [SYSTEM, shared, InputEntry("user", "old only")], now - 8 * DAY
    )
    store.run(store.decide, Leg("old", "run-1"), now - 8 * DAY, "rejected", {"reason": "no"})
    call(store, Leg("new", "run-2"), [SYSTEM, shared], now - 6 * DAY)

    store.run(store.prune, now)
    assert table(store, "SELECT session_id FROM calls") == [("new",)]
    assert table(store, "SELECT count(*) FROM decisions") == [(0,)]
    assert table(store, "SELECT count(*) FROM blobs") == [(3,)]


def test_over_its_cap_the_oldest_runs_go_first(store: Store) -> None:
    for n in range(20):
        text = f"{n}" + "".join(chr(0x4E00 + (n * 7919 + i * 31) % 20000) for i in range(8000))
        call(store, Leg("chat", f"run-{n}"), [SYSTEM, InputEntry("user", text)])
    with store.read() as db:
        full = store.used(db)

    store.run(store.prune, time.time(), full // 2)
    left = [run for (run,) in table(store, "SELECT run_id FROM calls ORDER BY id")]
    assert 0 < len(left) < 20
    assert left == [f"run-{n}" for n in range(20 - len(left), 20)]
    with store.read() as db:
        assert store.used(db) <= full // 2
        # Every freed page went back to the disk.
        assert db.execute("PRAGMA freelist_count").fetchone()[0] == 0
        assert db.execute("PRAGMA page_count").fetchone()[0] * 4096 <= full // 2
    assert store.path.stat().st_size <= full // 2


def test_an_idle_server_still_drops_what_is_past_its_days(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stores, "PRUNE_EVERY", 0.3)
    call(store, Leg("old", "run-1"), [SYSTEM], time.time() - 8 * DAY)
    assert table(store, "SELECT count(*) FROM calls") == [(1,)]
    for _ in range(100):  # nothing is queued: the worker wakes for it
        if table(store, "SELECT count(*) FROM calls") == [(0,)]:
            break
        time.sleep(0.05)
    assert table(store, "SELECT count(*) FROM calls, blobs") == [(0,)]


def test_clearing_a_chat_keeps_the_others(store: Store) -> None:
    shared = InputEntry("user", "in both")
    one, other = Leg("one", "run-1"), Leg("other", "run-2")
    call(store, one, [SYSTEM, shared, InputEntry("user", "one only")])
    store.run(store.decide, one, time.time(), "rejected", {"reason": "no"})
    call(store, other, [SYSTEM, shared])

    store.run(store.forget, ["one"])
    assert table(store, "SELECT session_id FROM calls") == [("other",)]
    assert table(store, "SELECT count(*) FROM decisions") == [(0,)]
    assert table(store, "SELECT count(*) FROM blobs") == [(3,)]
    # Its blobs went: a leg's cached hashes are checked again.
    call(store, one, [SYSTEM, shared, InputEntry("user", "one only")])
    assert table(store, "SELECT count(*) FROM blobs") == [(4,)]

    store.run(store.forget, None)
    assert table(store, "SELECT count(*) FROM calls") == [(0,)]
    assert table(store, "SELECT count(*) FROM blobs") == [(0,)]


def test_a_call_asked_about_twice_is_one_approval(store: Store) -> None:
    """A run suspended at an approval asks again when it resumes: the same
    call, in a leg of its own."""
    asked = {"call_id": "c1", "name": "shell"}
    first, resumed = Leg("chat", "run"), Leg("chat", "run")
    call(store, first, [SYSTEM])
    store.run(store.decide, first, time.time(), "approval", asked)
    store.run(store.decide, resumed, time.time(), "approval", asked)
    store.run(store.decide, resumed, time.time(), "approval", {"call_id": "c2", "name": "shell"})
    store.run(store.decide, Leg("other", "run-2"), time.time(), "approval", asked)
    assert table(store, "SELECT session_id, after_call_id FROM decisions ORDER BY id") == [
        ("chat", 1),
        ("chat", 1),
        ("other", 0),
    ]


def test_a_rewind_deletes_the_calls_it_cut(store: Store) -> None:
    now = time.time()
    first, second = Leg("chat", "run-1"), Leg("chat", "run-2")
    call(store, first, [SYSTEM], now - 50, n=1)  # the reply at 1
    call(store, second, [SYSTEM], now - 40, n=1)  # a tool call at 1
    store.run(store.decide, second, now - 35, "approval", {"call_id": "c", "name": "shell"})
    # A compaction shapes the call after it: it goes with that call.
    store.run(store.decide, second, now - 33, "compaction", {"reason": "budget"})
    call(store, second, [SYSTEM], now - 30, n=3)  # the reply at 3
    store.run(store.decide, Leg("chat", "run-1"), now - 45, "rejected", {"reason": "kept"})
    # A run that started after the rewind, written before the event is.
    call(store, Leg("chat", "run-3"), [SYSTEM], now + 5, n=1)
    call(store, Leg("other", "run-9"), [SYSTEM], now - 30, n=3)

    # Back to run-2's tool call: its reply, and nothing else, is gone.
    store.run(store.rewound, "chat", {"run-1": 1, "run-2": 2}, now)
    assert table(store, "SELECT run_id, out_first FROM calls ORDER BY id") == [
        ("run-1", 1),
        ("run-2", 1),
        ("run-3", 1),
        ("run-9", 3),
    ]
    assert table(store, "SELECT kind FROM decisions ORDER BY id") == [("approval",), ("rejected",)]

    # Back to before run-2: its calls and what was decided in it.
    store.run(store.rewound, "chat", {"run-1": 1}, now)
    assert table(store, "SELECT run_id FROM calls ORDER BY id") == [
        ("run-1",),
        ("run-3",),
        ("run-9",),
    ]
    assert table(store, "SELECT kind FROM decisions") == [("rejected",)]


def test_a_call_open_when_the_server_stopped_was_cut(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.start()
    store.run(store.open_call, Leg("chat", "run"), time.time(), 1, "m", 0, [SYSTEM], TOOLS, 1)
    store.stop()

    store = Store(tmp_path)
    store.start()
    assert table(store, "SELECT status FROM calls") == [("cut",)]
    store.stop()


def test_pausing_is_remembered(tmp_path: Path) -> None:
    store = Store(tmp_path)
    assert not store.paused
    store.set_paused(True)
    assert Store(tmp_path).paused
