from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
from lovia.testing import text

from lovia_bookmarks.app import excerpt, follow_events
from lovia_bookmarks.store import Store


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


async def _bookmark(served: Any, session: str, question: str, role: str) -> Any:
    """Bookmark a question or its answer, as the message action does."""
    messages = (await served.client.get(f"/api/sessions/{session}")).json()["entries"]
    i = next(i for i, m in enumerate(messages) if m["role"] == "user" and m["content"] == question)
    msg = messages[i] if role == "user" else messages[i + 1]
    body = {
        "session_id": session,
        "ref": messages[i]["ref"],
        "role": role,
        "run": msg["at"]["run"],
        "index": msg["at"]["first"],
        "text": msg["content"],
    }
    return await served.client.post("/ext/bookmarks/items", json=body)


async def test_bookmark_list_and_gone(lovia_web: Any, script: list[Any], following: Any) -> None:
    served = await lovia_web()
    session = await _chat(
        served, script, ("first question", "first **answer**"), ("second question", "second")
    )

    # A question and its reply are two bookmarks under one ref.
    res = await _bookmark(served, session, "second question", "user")
    assert res.status_code == 201, res.text
    asked = res.json()
    answered = (await _bookmark(served, session, "second question", "assistant")).json()
    assert answered["ref"] == asked["ref"] and answered["index"] > asked["index"]

    # Bookmarking again changes nothing.
    again = await _bookmark(served, session, "second question", "user")
    assert again.status_code == 200 and again.json()["id"] == asked["id"]

    await _bookmark(served, session, "first question", "assistant")
    await served.client.patch(f"/api/sessions/{session}", json={"title": "Plans"})
    listed = (await served.client.get("/ext/bookmarks/listing")).json()
    assert [(b["role"], b["excerpt"]) for b in listed] == [
        ("assistant", "first answer"),
        ("assistant", "second"),
        ("user", "second question"),
    ]
    assert {b["title"] for b in listed} == {"Plans"}
    assert all(b["gone"] is None for b in listed)

    # Rewound, no page open: the second turn's two are gone; the first stays.
    await following(served, session)
    res = await served.client.post(f"/api/sessions/{session}/rewind", json={"ref": asked["ref"]})
    assert res.status_code == 200, res.text
    for _ in range(200):  # the extension hears of it through lovia's events
        listed = (await served.client.get("/ext/bookmarks/listing")).json()
        if [b["gone"] for b in listed] == [None, "message", "message"]:
            break
        await asyncio.sleep(0.05)
    assert [b["gone"] for b in listed] == [None, "message", "message"]

    # Deleted: every one of the chat's, still with its title, the last one
    # even if no page listed it.
    await served.client.patch(f"/api/sessions/{session}", json={"title": "Plans B"})
    assert (await served.client.delete(f"/api/sessions/{session}")).status_code == 200
    for _ in range(200):
        listed = (await served.client.get("/ext/bookmarks/listing")).json()
        if [(b["gone"], b["title"]) for b in listed] == [("chat", "Plans B")] * 3:
            break
        await asyncio.sleep(0.05)
    assert [(b["gone"], b["title"]) for b in listed] == [("chat", "Plans B")] * 3


async def test_note_remove_restore(lovia_web: Any, script: list[Any]) -> None:
    served = await lovia_web()
    session = await _chat(served, script, ("hello", "hi"))
    made = (await _bookmark(served, session, "hello", "user")).json()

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

    # A chat that is not there is refused.
    missing = await served.client.post(
        "/ext/bookmarks/items",
        json={"session_id": "nope", "ref": "r:0", "role": "user", "run": "r", "index": 0},
    )
    assert missing.status_code == 404


def test_excerpt() -> None:
    assert excerpt("# Title\n\n- one **bold**\n- see [docs](http://x)\n\n`code`") == (
        "Title one bold see docs code"
    )
    long = excerpt("word " * 200)
    assert len(long) == 280 and long.endswith("…")


async def test_each_open_rechecks_what_a_rewind_cut_unheard(tmp_path: Any) -> None:
    store = Store(tmp_path / "b.json")

    def mark(session_id: str) -> Any:
        return store.add(
            session_id=session_id, ref="r:0", role="user", run="r", index=0, excerpt="x"
        )

    kept, cut, deleted = mark("kept"), mark("cut"), mark("deleted")
    held = [{"role": "user", "at": {"run": "r", "first": 0, "last": 0}}]
    chats: dict[str, list[dict[str, Any]]] = {"kept": held, "cut": []}

    def answer_api(request: httpx.Request) -> httpx.Response:
        session_id = request.url.path.rsplit("/", 1)[-1]
        if session_id not in chats:
            return httpx.Response(404)
        return httpx.Response(200, json={"id": session_id, "entries": chats[session_id]})

    def lost() -> set[str]:
        return {b.id for b in store.all() if b.lost}

    async def events() -> Any:
        yield "open", {}
        assert lost() == {cut.id}  # a deleted chat's are not lost: the listing says so
        yield "close", {}
        chats["kept"] = []  # rewound while nothing was heard
        yield "open", {}

    async with httpx.AsyncClient(
        base_url="http://lovia", transport=httpx.MockTransport(answer_api)
    ) as api:
        await follow_events(store, SimpleNamespace(api=api, events=events))  # type: ignore[arg-type]
    assert lost() == {cut.id, kept.id} and deleted.id not in lost()


def test_store_survives_a_restart(tmp_path: Any) -> None:
    store = Store(tmp_path / "b.json")
    made = store.add(session_id="s", ref="r:0", role="user", run="r", index=0, excerpt="x")
    store.lose({made.id})
    again = Store(tmp_path / "b.json")
    assert again.find("s", "r:0", "user") == made and made.lost
    assert again.find("s", "r:0", "assistant") is None


def test_it_needs_the_lovia_its_readmes_name(host: Any) -> None:
    assert host.extra == ["lovia[web]>=0.9.492"]
    assert host.readmes == {"README.md": {"0.9.492"}, "README-zh.md": {"0.9.492"}}
