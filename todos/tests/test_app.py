"""The extension in a real ``lovia web``: the assistant notes and ticks
to-dos through its tools, the page's routes list and edit them, and a
deleted chat leaves its to-dos behind."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from lovia.testing import call, text


async def _chat(served: Any, message: str, session_id: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"message": message}
    if session_id:
        body["session_id"] = session_id
    res = await served.client.post("/api/chat", json=body)
    assert res.status_code == 200, res.text
    return res.json()


async def _items(served: Any) -> dict[str, Any]:
    res = await served.client.get("/ext/todos/items")
    assert res.status_code == 200, res.text
    return res.json()


async def _message_at(served: Any, todo: dict[str, Any]) -> dict[str, Any] | None:
    """The message of the to-do's chat its place (``run_id``, ``index``) names,
    found the way lovia web finds it."""
    assert todo["run_id"] and isinstance(todo["index"], int)
    res = await served.client.get(f"/api/sessions/{todo['chat']['id']}")
    for m in res.json()["entries"]:
        at = m.get("at")
        if at and at["run"] == todo["run_id"] and at["first"] <= todo["index"] <= at["last"]:
            return {"role": m["role"], "content": m["content"]}
    return None


def _tool_results(seen: list[Any]) -> list[str]:
    return [
        str(getattr(e, "content", "") or getattr(e, "output", ""))
        for turn in seen
        for e in turn
        if type(e).__name__ == "ToolResultEntry"
    ]


async def test_the_assistant_notes_a_todo_with_where_it_was_said(
    lovia_web: Any, script: Any
) -> None:
    served = await lovia_web()
    said = "差旅那一栏按上季度的 80% 算。另外提醒我明天给王总回电话。"
    script.extend(
        [
            call("note_todo", {"text": "给王总回电话", "due": "2026-12-12"}),
            text("好的，记到待办了。"),
        ]
    )
    chat = await _chat(served, said)

    # The assistant was told when to use it, and offered the tool.
    system = next(e for e in script.seen[0] if getattr(e, "role", None) == "system")
    assert "## The user's to-dos" in system.content

    listing = await _items(served)
    assert listing["done"] == [] and listing["done_total"] == 0
    [todo] = listing["open"]
    assert todo["text"] == "给王总回电话"
    assert todo["due"] == "2026-12-12"
    assert todo["by"] == "assistant"
    assert todo["quote"] == said  # no quote given: the message it came from
    assert todo["chat"]["id"] == chat["session_id"] and todo["chat"]["gone"] is False
    assert await _message_at(served, todo) == {"role": "user", "content": said}

    # Later in the same chat: the place is in its own run, past the earlier one.
    script.extend([call("note_todo", {"text": "订会议室"}), text("记下了。")])
    await _chat(served, "周五的会我来订会议室", chat["session_id"])
    later = next(t for t in (await _items(served))["open"] if t["text"] == "订会议室")
    assert later["run_id"] != todo["run_id"]
    assert await _message_at(served, later) == {"role": "user", "content": "周五的会我来订会议室"}

    # Said again in another chat: the same to-do, not a second one.
    script.extend(
        [
            call("note_todo", {"text": "给王总回个电话", "quote": "记得给王总回个电话"}),
            text("已经在待办里了。"),
        ]
    )
    await _chat(served, "记得给王总回个电话")
    assert any("Already on the user's to-do list" in r for r in _tool_results(script.seen))
    assert [t["id"] for t in (await _items(served))["open"]] == [todo["id"], later["id"]]


async def test_the_assistant_ticks_one_off_when_told(lovia_web: Any, script: Any) -> None:
    served = await lovia_web()
    added = await served.client.post("/ext/todos/items", json={"text": "交物业费"})
    assert added.status_code == 201
    script.extend([call("complete_todo", {"match": "物业费交了"}), text("勾掉了。")])
    await _chat(served, "物业费交了")
    listing = await _items(served)
    assert listing["open"] == []
    [done] = listing["done"]
    assert done["text"] == "交物业费" and done["done_by"] == "assistant"


async def test_a_new_todo_names_the_open_ones_it_may_finish(lovia_web: Any, script: Any) -> None:
    served = await lovia_web()
    book = (await served.client.post("/ext/todos/items", json={"text": "约牙医"})).json()
    await served.client.post("/ext/todos/items", json={"text": "给猫买猫粮"})
    script.extend(
        [
            call("note_todo", {"text": "去看牙医", "due": "2026-12-17"}),
            call("complete_todo", {"match": book["id"]}),
            text("约好了，记下周四去看牙医。"),
        ]
    )
    await _chat(served, "牙医约好了，周四下午三点。")

    noted = next(r for r in _tool_results(script.seen) if "Added to" in r)
    assert f"[{book['id']}] 约牙医" in noted and "猫粮" not in noted
    listing = await _items(served)
    assert [t["text"] for t in listing["done"]] == ["约牙医"]
    assert {t["text"] for t in listing["open"]} == {"去看牙医", "给猫买猫粮"}


async def test_a_repeated_todo_names_them_too(lovia_web: Any, script: Any) -> None:
    served = await lovia_web()
    book = (await served.client.post("/ext/todos/items", json={"text": "约牙医"})).json()
    await served.client.post("/ext/todos/items", json={"text": "去看牙医"})
    script.extend([call("note_todo", {"text": "去看牙医"}), text("已经在待办里了。")])
    await _chat(served, "牙医约好了。")

    [noted] = _tool_results(script.seen)
    assert "Already on" in noted and f"[{book['id']}] 约牙医" in noted


async def test_the_page_adds_edits_ticks_and_removes(lovia_web: Any, script: Any) -> None:
    served = await lovia_web()
    c = served.client
    res = await c.post(
        "/ext/todos/items", json={"text": "  读完 《置身事内》 ", "due": "2026-12-20"}
    )
    assert res.status_code == 201
    todo = res.json()
    assert todo["text"] == "读完 《置身事内》" and todo["by"] == "you" and todo["chat"] is None

    url = f"/ext/todos/items/{todo['id']}"
    edited = (await c.patch(url, json={"text": "读完第三章", "due": None})).json()
    assert edited["text"] == "读完第三章" and edited["due"] is None
    ticked = (await c.patch(url, json={"done": True})).json()
    assert ticked["done_at"] and ticked["done_by"] == "you"
    assert (await _items(served))["done_total"] == 1
    assert (await c.patch(url, json={"done": False})).json()["done_at"] is None

    assert (await c.post("/ext/todos/items", json={"text": "   "})).status_code == 422
    assert (await c.patch(url, json={"text": ""})).status_code == 422
    assert (await c.patch("/ext/todos/items/nope", json={"done": True})).status_code == 404
    [listed] = (await _items(served))["open"]
    assert (await c.delete(url)).status_code == 204
    assert (await c.delete(url)).status_code == 404
    assert (await _items(served))["open"] == []

    # Undo: the to-do comes back as the list had it.
    back = await c.post("/ext/todos/items/restore", json=listed)
    assert back.status_code == 201 and back.json() == listed
    assert (await _items(served))["open"] == [listed]


async def test_a_deleted_chat_leaves_its_todos(lovia_web: Any, script: Any) -> None:
    served = await lovia_web()
    script.extend(
        [call("note_todo", {"text": "Renew my passport", "due": "2027-03-01"}), text("Noted.")]
    )
    chat = await _chat(served, "I need to renew my passport before March")
    session = f"/api/sessions/{chat['session_id']}"
    [todo] = (await _items(served))["open"]  # the title, read once it is first listed
    assert todo["chat"]["title"]

    # A rename reaches the listener once its stream is up (it starts with the
    # server, before the socket listens, and backs off until it connects).
    for n in range(100):
        await served.client.patch(session, json={"title": f"Travel {n}"})
        [todo] = (await _items(served))["open"]
        if todo["chat"]["title"] == f"Travel {n}":
            break
        await asyncio.sleep(0.1)
    assert todo["chat"]["title"].startswith("Travel ")

    res = await served.client.delete(session)
    assert res.status_code in (200, 204), res.text
    for _ in range(100):  # the event reaches the extension's listener
        [todo] = (await _items(served))["open"]
        if todo["chat"]["gone"]:
            break
        await asyncio.sleep(0.05)
    assert todo["chat"]["gone"] is True
    assert todo["text"] == "Renew my passport"


async def test_a_bad_due_date_goes_back_to_the_model(lovia_web: Any, script: Any) -> None:
    served = await lovia_web()
    script.extend([call("note_todo", {"text": "交报告", "due": "下周五"}), text("…")])
    await _chat(served, "下周五要交报告")
    assert any("YYYY-MM-DD" in r for r in _tool_results(script.seen))
    assert (await _items(served))["open"] == []


async def test_a_background_task_gets_neither_the_tools_nor_their_instructions(
    tmp_path: Any,
) -> None:
    # What a task is told comes from the assistant, not the person; a fork
    # runs the assistant itself, so the plugin asks the run, not the agent.
    from lovia import Agent
    from lovia.web.run_deps import RUN_IN_TASK

    from lovia_todos.app import Capture, capture_tools
    from lovia_todos.store import Store

    capture = Capture(tools=capture_tools(Store(tmp_path / "todos.json")))
    ctx: Any = None
    own = await capture.setup(ctx)
    assert [t.name for t in own.tools] == ["note_todo", "complete_todo"]
    assert own.instructions

    token = RUN_IN_TASK.set(True)  # what lovia web sets in a task chat's run
    try:
        task = await capture.setup(ctx)
    finally:
        RUN_IN_TASK.reset(token)
    assert task.tools == [] and task.instructions is None

    # So the background child is given the plugin like the assistant.
    from lovia_todos import app

    built = app.build(type("Ctx", (), {"data": tmp_path, "api": None})())
    assert built.customize is not None
    child = built.customize(Agent(name="lovia.sub"))
    assert [p.name for p in child.plugins] == ["user-todos"]


async def test_each_open_of_the_events_reads_the_titles_again(tmp_path: Any) -> None:
    from lovia_todos.app import follow_events
    from lovia_todos.store import Store

    store = Store(tmp_path / "todos.json")
    store.note("a", session_id="s1")
    store.retitle("s1", "预算")
    assert store.unknown_chats() == []

    async def events() -> Any:
        yield "open", {}
        assert store.unknown_chats() == ["s1"]
        yield "session_retitled", {"session_id": "s1", "title": "预算"}
        assert store.unknown_chats() == []
        yield "close", {}
        assert store.unknown_chats() == []
        yield "open", {}  # reconnected: what was missed meanwhile is read again

    await follow_events(store, events())
    assert store.unknown_chats() == ["s1"]


def test_an_older_lovia_is_refused_with_the_version(monkeypatch: pytest.MonkeyPatch) -> None:
    import lovia
    from lovia import UserError

    import lovia_todos

    monkeypatch.setattr(lovia, "__version__", "0.9.443")
    with pytest.raises(UserError) as caught:
        lovia_todos.extension(None)  # type: ignore[arg-type]
    assert ".".join(map(str, lovia_todos.REQUIRES_LOVIA)) in str(caught.value)
