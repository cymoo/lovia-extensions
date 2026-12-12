from __future__ import annotations

from typing import Any

from lovia.testing import call, text

from lovia_bookmarks.app import excerpt, locate
from lovia_bookmarks.store import Store

ENTRY = "lovia_bookmarks:extension"


async def _chat(served: Any, script: list[Any], *turns: tuple[str, str]) -> str:
    """A chat of ``(question, answer)`` turns; its id."""
    session = None
    for question, answer in turns:
        script.append(text(answer))
        res = await served.client.post(
            "/api/chat", json={"message": question, "session_id": session}
        )
        assert res.status_code == 200, res.text
        session = res.json()["session_id"]
    assert session is not None
    return session


async def _messages(served: Any, session: str) -> list[dict[str, Any]]:
    return (await served.client.get(f"/api/sessions/{session}")).json()["entries"]


def _ref(messages: list[dict[str, Any]], question: str) -> str:
    return next(m["ref"] for m in messages if m["role"] == "user" and m["content"] == question)


async def test_bookmark_list_and_gone(lovia_web: Any, script: list[Any]) -> None:
    served = await lovia_web("bookmarks", ENTRY)
    session = await _chat(
        served, script, ("first question", "first **answer**"), ("second question", "second")
    )
    messages = await _messages(served, session)
    second = _ref(messages, "second question")

    # A question and its reply are two bookmarks under one ref.
    res = await served.client.post(
        "/ext/bookmarks/items",
        json={"session_id": session, "ref": second, "role": "user", "text": "second question"},
    )
    assert res.status_code == 201, res.text
    asked = res.json()
    res = await served.client.post(
        "/ext/bookmarks/items",
        json={"session_id": session, "ref": second, "role": "assistant", "text": "second"},
    )
    answered = res.json()
    assert (asked["run"], answered["run"]) == (second.split(":")[0],) * 2
    assert answered["index"] > asked["index"]
    # Landing on it is what the page does with these: the entries are the messages'.
    question = next(m for m in messages if m.get("ref") == second)
    assert question["at"]["first"] == asked["index"]

    # Bookmarking again changes nothing.
    again = await served.client.post(
        "/ext/bookmarks/items",
        json={"session_id": session, "ref": second, "role": "user", "text": "x"},
    )
    assert again.status_code == 200 and again.json()["id"] == asked["id"]

    first = _ref(messages, "first question")
    await served.client.post(
        "/ext/bookmarks/items",
        json={"session_id": session, "ref": first, "role": "assistant", "text": "first **answer**"},
    )
    await served.client.patch(f"/api/sessions/{session}", json={"title": "Plans"})
    listed = (await served.client.get("/ext/bookmarks/listing")).json()
    assert [(b["role"], b["excerpt"]) for b in listed] == [
        ("assistant", "first answer"),
        ("assistant", "second"),
        ("user", "second question"),
    ]
    assert {b["title"] for b in listed} == {"Plans"}
    assert all(b["gone"] is None for b in listed)

    # Rewound: the second turn's two are gone; the first stays.
    res = await served.client.post(f"/api/sessions/{session}/rewind", json={"ref": second})
    assert res.status_code == 200, res.text
    listed = (await served.client.get("/ext/bookmarks/listing")).json()
    assert [b["gone"] for b in listed] == [None, "message", "message"]

    # Deleted: every one of the chat's, still with its title.
    assert (await served.client.delete(f"/api/sessions/{session}")).status_code == 200
    listed = (await served.client.get("/ext/bookmarks/listing")).json()
    assert [(b["gone"], b["title"]) for b in listed] == [("chat", "Plans")] * 3


async def test_note_remove_restore(lovia_web: Any, script: list[Any]) -> None:
    served = await lovia_web("bookmarks", ENTRY)
    session = await _chat(served, script, ("hello", "hi"))
    ref = _ref(await _messages(served, session), "hello")
    made = (
        await served.client.post(
            "/ext/bookmarks/items",
            json={"session_id": session, "ref": ref, "role": "user", "text": "hello"},
        )
    ).json()

    res = await served.client.patch(
        f"/ext/bookmarks/items/{made['id']}", json={"note": "  read   later "}
    )
    assert res.json()["note"] == "read later"

    assert (await served.client.delete(f"/ext/bookmarks/items/{made['id']}")).status_code == 204
    assert (await served.client.delete(f"/ext/bookmarks/items/{made['id']}")).status_code == 404
    assert (await served.client.get("/ext/bookmarks/items")).json() == []
    back = await served.client.post("/ext/bookmarks/items/restore", json=res.json())
    assert back.status_code == 201
    assert (await served.client.get("/ext/bookmarks/items")).json() == [res.json()]

    # A chat or a message that is not there is refused.
    missing = await served.client.post(
        "/ext/bookmarks/items",
        json={"session_id": session, "ref": "no-run:0", "role": "user", "text": "?"},
    )
    assert missing.status_code == 404


async def test_a_reply_after_tool_calls_lands_on_its_first_answer(
    lovia_web: Any, script: list[Any]
) -> None:
    served = await lovia_web("bookmarks", ENTRY)
    script.append(call("current_time", {}))
    session = await _chat(served, script, ("what time is it", "noon"))
    messages = await _messages(served, session)
    ref = _ref(messages, "what time is it")
    run, index = locate(messages, ref, "assistant") or ("", -1)
    reply = [m for m in messages if m.get("at") and m["at"]["run"] == run][1]
    assert reply["role"] == "assistant" and reply["at"]["first"] == index


def test_excerpt() -> None:
    assert excerpt("# Title\n\n- one **bold**\n- see [docs](http://x)\n\n`code`") == (
        "Title one bold see docs code"
    )
    long = excerpt("word " * 200)
    assert len(long) == 280 and long.endswith("…")


def test_store_survives_a_restart(tmp_path: Any) -> None:
    store = Store(tmp_path / "b.json")
    made = store.add(session_id="s", ref="r:0", role="user", run="r", index=0, excerpt="x")
    again = Store(tmp_path / "b.json")
    assert again.find("s", "r:0", "user") == made
    assert again.find("s", "r:0", "assistant") is None
