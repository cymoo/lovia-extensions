"""The extension in a real ``lovia web``: runs finish, fail and wait, and
the fake push server hears about it."""

from __future__ import annotations

import asyncio
import json
import stat
from typing import Any

import pytest
from lovia.testing import call, text


async def _start(lovia_web: Any, until: Any) -> Any:
    served = await lovia_web()
    rows = {
        row["id"]: row for row in (await served.client.get("/api/extensions")).json()["extensions"]
    }
    assert rows["notify"]["status"] == "running", rows

    async def watching() -> bool:
        return (await served.client.get("/ext/notify/settings")).json()["watching"]

    for _ in range(200):  # the watcher connects a moment after the start
        if await watching():
            break
        await asyncio.sleep(0.05)
    assert await watching()
    return served


def _settings(push: Any, **over: Any) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "events": {"finished": True, "failed": True, "waiting": True},
        "min_seconds": 0,
        "address": "http://192.168.1.5:5683",
        "lang": "en",
        "ntfy": {"on": True, "server": push.url, "topic": "lovia-test", "token": "tk_secret_1234"},
        "bark": {"on": True, "server": push.url, "key": "barkkey_abcd"},
        "webhook": {"on": True, "url": f"{push.url}/hook"},
    }
    for key, value in over.items():
        settings[key] = {**settings[key], **value} if isinstance(value, dict) else value
    return settings


async def _configure(served: Any, push: Any, **over: Any) -> dict[str, Any]:
    res = await served.client.put("/ext/notify/settings", json=_settings(push, **over))
    assert res.status_code == 200, res.text
    return res.json()  # type: ignore[no-any-return]


async def _chat(served: Any, message: str) -> str:
    res = await served.client.post("/api/chat", json={"message": message})
    assert res.status_code == 200, res.text
    return res.json()["session_id"]  # type: ignore[no-any-return]


@pytest.fixture
async def served(lovia_web: Any, until: Any, push: Any) -> Any:
    return await _start(lovia_web, until)


async def test_it_needs_setup_until_a_channel_is_on(served: Any, push: Any) -> None:
    async def needs_setup() -> bool:  # what lovia's Settings → Extensions says of it
        rows = (await served.client.get("/api/extensions")).json()["extensions"]
        return bool({row["id"]: row for row in rows}["notify"]["needs_setup"])

    assert await needs_setup()
    off = {"on": False}
    await _configure(served, push, bark=off, webhook=off)  # ntfy stays on
    assert not await needs_setup()
    await _configure(served, push, ntfy=off, bark=off, webhook=off)
    assert await needs_setup()


# ----------------------------------------------------------------- events -


async def test_a_finished_run_reaches_every_channel(
    served: Any, push: Any, script: list[Any], until: Any
) -> None:
    await _configure(served, push)
    script.append(text("## Here is the **plan**\n\n1. Do it"))
    session = await _chat(served, "Plan my week")
    await until(lambda: push.ntfy and push.bark and push.webhook)
    link = f"http://192.168.1.5:5683/?session={session}"
    title = "Plan my week"  # the chat's title: its first message's words

    assert push.ntfy == [
        {"topic": "lovia-test", "title": title, "message": "Here is the plan", "click": link}
    ]
    assert push.auth == ["Bearer tk_secret_1234"]
    assert push.bark == [
        {
            "device_key": "barkkey_abcd",
            "title": title,
            "body": "Here is the plan",
            "group": "lovia",
            "url": link,
        }
    ]
    assert push.webhook == [
        {
            "event": "finished",
            "title": title,
            "body": "Here is the plan",
            "chat_id": session,
            "url": link,
        }
    ]


async def test_a_failed_run_says_why(served: Any, push: Any, script: list[Any], until: Any) -> None:
    await _configure(served, push, address="", lang="zh")
    res = await served.client.post("/api/chat", json={"message": "hi"})  # no turn scripted
    assert res.status_code >= 400
    hook = await until(lambda: push.webhook)
    assert hook[0]["event"] == "failed"
    assert hook[0]["body"].startswith("出错了：")
    assert hook[0]["url"] is None
    assert "click" not in push.ntfy[0] and "url" not in push.bark[0]


async def test_an_approval_is_told_once_then_the_answer(
    served: Any, push: Any, script: list[Any], until: Any
) -> None:
    await _configure(served, push)
    (served.workspace / "build").mkdir()
    script += [call("shell", {"command": "rm -rf build"}), text("Removed it.")]
    async with served.client.stream(
        "POST", "/api/chat/stream", json={"message": "clean build"}
    ) as run:
        call_id = session = None
        async for line in run.aiter_lines():
            if line.startswith("data:"):
                data = json.loads(line[5:])
                session = data.get("session_id", session)
                if "expires_at" in data:  # approval_required
                    call_id = data["id"]
                    break
    hook = await until(lambda: push.webhook)
    assert hook[0]["event"] == "waiting"
    assert hook[0]["body"] == "Approve shell · rm -rf build?"
    assert push.ntfy[0]["priority"] == 4 and push.bark[0]["level"] == "timeSensitive"

    res = await served.client.post(
        "/api/chat/approve",
        json={"session_id": session, "call_id": call_id, "decision": "approve"},
    )
    assert res.status_code == 200, res.text
    await until(lambda: len(push.webhook) == 2)
    assert [h["event"] for h in push.webhook] == ["waiting", "finished"]
    assert push.webhook[1]["body"] == "Removed it."


async def test_a_question_is_told(served: Any, push: Any, script: list[Any], until: Any) -> None:
    await _configure(served, push)
    script += [call("ask_human", {"question": "Which city?"}), text("Paris it is.")]
    task = asyncio.create_task(served.client.post("/api/chat", json={"message": "trip"}))
    hook = await until(lambda: push.webhook)
    assert hook[0] == {**hook[0], "event": "waiting", "body": "Asks: Which city?"}
    res = await served.client.post(
        "/api/chat/answer", json={"session_id": hook[0]["chat_id"], "answer": "Paris"}
    )
    assert res.status_code == 200, res.text
    await task
    await until(lambda: len(push.webhook) == 2)


async def test_a_background_tasks_approval_comes_under_its_chat(
    served: Any, push: Any, script: list[Any], until: Any
) -> None:
    await _configure(served, push)
    (served.workspace / "build").mkdir()
    # The chat's next turn and the task's race for the two calls: both wait.
    shell = call("shell", {"command": "rm -rf build"})
    script += [call("spawn_subagent", {"prompt": "clean"}), shell, shell]
    async with served.client.stream("POST", "/api/chat/stream", json={"message": "tidy"}) as run:
        async for line in run.aiter_lines():
            if line.startswith("data:") and (parent := json.loads(line[5:]).get("session_id")):
                break
        await until(lambda: len(push.webhook) == 2)
    runs = (await served.client.get("/api/runs")).json()
    assert len({r["session_id"] for r in runs if r.get("waits_on")}) == 2
    assert [(h["chat_id"], h["body"]) for h in push.webhook] == [
        (parent, "Approve shell · rm -rf build?")
    ] * 2


# ------------------------------------------------------------ what stays quiet -


async def test_quick_runs_and_events_turned_off_stay_quiet(
    served: Any, push: Any, script: list[Any], until: Any
) -> None:
    await _configure(served, push, min_seconds=30)
    script.append(text("quick"))
    await _chat(served, "one")
    await _configure(served, push, events={"finished": False})
    script.append(text("off"))
    await _chat(served, "two")
    await _configure(served, push)
    script.append(text("told"))
    await _chat(served, "three")
    await until(lambda: push.webhook)
    await asyncio.sleep(0.3)
    assert [h["body"] for h in push.webhook] == ["told"]


async def test_an_approval_answered_in_time_stays_quiet(
    served: Any, push: Any, script: list[Any], until: Any
) -> None:
    await _configure(served, push, min_seconds=1)
    script += [call("ask_human", {"question": "Quick one?"}), text("ok")]
    task = asyncio.create_task(served.client.post("/api/chat", json={"message": "q"}))
    runs: list[dict[str, Any]] = []
    for _ in range(100):
        runs = (await served.client.get("/api/runs")).json()
        if runs and runs[0].get("waits_on"):
            break
        await asyncio.sleep(0.05)
    session = runs[0]["session_id"]
    await served.client.post("/api/chat/answer", json={"session_id": session, "answer": "yes"})
    await task
    await asyncio.sleep(1.5)
    assert push.webhook == []

    # Unanswered past the threshold, it is told.
    script += [call("ask_human", {"question": "Slow one?"}), text("ok")]
    task = asyncio.create_task(served.client.post("/api/chat", json={"message": "q2"}))
    hook = await until(lambda: push.webhook)
    assert hook[0]["body"] == "Asks: Slow one?"
    await served.client.post(
        "/api/chat/answer", json={"session_id": hook[0]["chat_id"], "answer": "fine"}
    )
    await task


async def test_a_background_task_is_not_told(
    served: Any, push: Any, script: list[Any], until: Any
) -> None:
    await _configure(served, push)
    # The chat's turn and the task's race for the next two; the task's report
    # then wakes the chat for the last.
    script += [call("spawn_subagent", {"prompt": "dig"}), text("A"), text("B"), text("C")]
    parent = await _chat(served, "research this")
    await until(lambda: len(push.webhook) == 2)
    await asyncio.sleep(0.5)
    assert len(push.webhook) == 2
    assert {h["chat_id"] for h in push.webhook} == {parent}
    assert push.webhook[1]["body"] == "C"
    tasks = (await served.client.get(f"/api/sessions?parent={parent}")).json()
    assert len(tasks) == 1  # there was a task, and it finished unheard


# --------------------------------------------------------------- channels -


async def test_a_failing_channel_keeps_nothing_from_the_others(
    served: Any, push: Any, script: list[Any], until: Any
) -> None:
    closed = f"http://127.0.0.1:{_closed_port()}"
    await _configure(
        served,
        push,
        ntfy={"topic": "denied"},
        bark={"server": closed},
        webhook={"url": f"{push.url}/broken"},
    )
    script.append(text("first"))
    await _chat(served, "one")

    async def tried() -> dict[str, Any]:
        """How each channel went, once all three have: one push can land
        before the others are done."""
        for _ in range(200):
            if len(last := (await served.client.get("/ext/notify/settings")).json()["last"]) == 3:
                break
            await asyncio.sleep(0.05)
        return last  # type: ignore[no-any-return]

    first = await tried()
    assert all(outcome["error"] for outcome in first.values())
    assert "could not reach 127.0.0.1:" in first["bark"]["error"]

    await _configure(served, push, ntfy={"topic": "denied"}, webhook={"url": f"{push.url}/broken"})
    script.append(text("second"))
    await _chat(served, "two")
    await until(lambda: push.bark)
    assert [b["body"] for b in push.bark] == ["second"]

    last = await tried()
    assert last["ntfy"]["error"].endswith("answered 403: forbidden")
    assert last["webhook"]["error"] == "127.0.0.1:" + push.url.rsplit(":", 1)[1] + " answered 500"
    assert last["bark"]["error"] is None


def _closed_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_send_test_uses_the_form_as_it_stands(served: Any, push: Any) -> None:
    await _configure(served, push)
    draft = _settings(push, bark={"key": None, "server": push.url})
    res = await served.client.post("/ext/notify/test", json={"channel": "bark", "settings": draft})
    assert res.json()["error"] is None
    assert push.bark[0]["device_key"] == "barkkey_abcd"  # the saved key, kept
    assert push.bark[0]["url"] == "http://192.168.1.5:5683/"

    draft = _settings(push, bark={"key": "bad"})
    res = await served.client.post("/ext/notify/test", json={"channel": "bark", "settings": draft})
    assert "answered 400" in res.json()["error"]
    draft = _settings(push, ntfy={"topic": "has space"})
    res = await served.client.post("/ext/notify/test", json={"channel": "ntfy", "settings": draft})
    assert res.status_code == 400 and res.json()["detail"] == {"problem": "ntfy_topic"}


# --------------------------------------------------------------- settings -


async def test_secrets_are_masked_and_kept_private(served: Any, push: Any) -> None:
    shown = (await _configure(served, push))["settings"]
    assert shown["ntfy"]["token"] == "••••1234"
    assert shown["bark"]["key"] == "••••abcd"
    assert shown["webhook"]["url"] == f"{push.url}/…"
    page = (await served.client.get("/ext/notify/settings")).text
    assert "tk_secret" not in page and "barkkey" not in page and "/hook" not in page

    saved = served.data / "settings.json"
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    # A secret left out keeps the saved one; "" clears it.
    keep = _settings(push, ntfy={"token": None}, bark={"key": None}, webhook={"url": None})
    await served.client.put("/ext/notify/settings", json=keep)
    stored = json.loads(saved.read_text("utf-8"))
    assert stored["ntfy"]["token"] == "tk_secret_1234" and stored["bark"]["key"] == "barkkey_abcd"
    await served.client.put("/ext/notify/settings", json=_settings(push, ntfy={"token": ""}))
    assert json.loads(saved.read_text("utf-8"))["ntfy"]["token"] == ""

    for over, code in [
        ({"address": "192.168.1.5"}, "address"),
        ({"bark": {"key": ""}}, "bark_key"),
        ({"webhook": {"url": "ftp://x"}}, "webhook_url"),
        ({"ntfy": {"server": "ntfy.sh"}}, "ntfy_server"),
    ]:
        res = await served.client.put("/ext/notify/settings", json=_settings(push, **over))
        assert res.status_code == 400 and res.json()["detail"] == {"problem": code}, over
    # A channel that is off is not checked.
    off = _settings(push, bark={"on": False, "key": ""})
    assert (await served.client.put("/ext/notify/settings", json=off)).status_code == 200
