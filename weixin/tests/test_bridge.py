"""The bridge end to end: the fake WeChat backend on one side, a real
``lovia web`` with a scripted model on the other, the extension loaded by
lovia's own loader in between."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable
from typing import Any

import pytest
from fake_ilink import OWNER, STRANGER, FakeILink, aes_decrypt
from lovia.testing import call, text

from lovia_weixin.bridge import Bridge

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


async def _messages(served: Any, session_id: str) -> list[dict[str, Any]]:
    """The chat's entries, once its run has ended: an answer reaches WeChat
    a moment before the run is saved."""
    for _ in range(250):
        if not (await served.client.get("/api/runs")).json():
            break
        await asyncio.sleep(0.02)
    res = await served.client.get(f"/api/sessions/{session_id}")
    assert res.status_code == 200, res.text
    return list(res.json()["entries"])


async def _chat(served: Any) -> str:
    status = (await served.client.get("/ext/weixin/status")).json()
    return str(status["session_id"])


async def test_the_routes_log_in_over_http(
    lovia_web: Callable[..., Any], fake: FakeILink, script: list[Any], until: Any
) -> None:
    served = await lovia_web("weixin", "lovia_weixin:extension")
    get = served.client.get
    rows = {row["id"]: row for row in (await get("/api/extensions")).json()}
    assert rows["weixin"]["status"] == "running", rows
    assert (await get("/ext/weixin/status")).json() == {"state": "disconnected"}

    fake.pin = "1234"
    started = (await served.client.post("/ext/weixin/login")).json()
    assert started["state"] == "scanning" and started["qr"].startswith("data:image/svg+xml")
    fake.scan()

    async def current() -> str:
        return str((await get("/ext/weixin/status")).json()["state"])

    await until(lambda: _is(current, "need_pin"))
    pinned = await served.client.post("/ext/weixin/login/pin", json={"code": "1234"})
    assert pinned.status_code == 200
    await until(lambda: _is(current, "connected"))

    # No restart: it already answers.
    script.append(text("pong"))
    fake.says_text("ping")
    await until(lambda: fake.texts() == ["pong"])

    assert (await served.client.post("/ext/weixin/logout")).json() == {"state": "disconnected"}
    assert (await served.client.post("/ext/weixin/login/cancel")).json() == {
        "state": "disconnected"
    }


async def _is(read: Callable[[], Any], wanted: str) -> bool:
    return bool(await read() == wanted)


async def test_text_in_and_out(served: Any, fake: FakeILink, script: list[Any], until: Any) -> None:
    script.append(text("# Hello\n\nIt is **done**, see `x.py`."))
    fake.says_text("你好")
    await until(lambda: fake.texts())
    # Markdown made plain; the latest context_token echoed.
    assert fake.texts() == ["Hello\n\nIt is done, see x.py."]
    assert fake.sent[0]["context_token"] == "ctx-1"
    assert fake.sent[0]["message_type"] == 2 and fake.sent[0]["message_state"] == 2

    session_id = await _chat(served)
    messages = await _messages(served, session_id)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "你好"

    # Typing was shown with the ticket, and cancelled at the end.
    await until(lambda: fake.typing and fake.typing[-1] == 2)
    assert fake.typing[0] == 1
    shown = fake.calls("/sendtyping")[0]["json"]
    assert shown["ilink_user_id"] == OWNER
    assert shown["typing_ticket"] == base64.b64encode(b"ticket").decode()
    assert fake.calls("/getconfig")[0]["json"]["context_token"] == "ctx-1"

    # The next message goes on in the same chat.
    script.append(text("second answer"))
    fake.says_text("再来")
    await until(lambda: len(fake.texts()) == 2)
    assert fake.sent[-1]["context_token"] == "ctx-2"
    assert len(await _messages(served, session_id)) == 4
    status = (await served.client.get("/ext/weixin/status")).json()
    assert status["state"] == "connected" and status["last_message_at"] > 0


async def test_a_long_answer_is_sent_in_parts(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    answer = "\n\n".join(["段落" * 900] * 5)  # 9000 characters
    script.append(text(answer))
    fake.says_text("写长一点")
    # So many deltas at once that lovia drops the reader: the bridge
    # reconnects, and the answer still arrives, once.
    await until(lambda: len(fake.texts()) >= 3)
    assert all(len(part) <= 4000 for part in fake.texts())
    assert "\n\n".join(fake.texts()) == answer


async def test_an_image_arrives_as_an_attachment(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    param, key = fake.put_media(PNG)
    script.append(text("a tiny picture"))
    fake.says(
        {
            "type": 2,
            "image_item": {"aeskey": key.hex(), "media": {"encrypt_query_param": param}},
        }
    )
    # An image waits for its burst to end; text that follows joins it.
    fake.says_text("这是什么")
    await until(lambda: fake.texts() == ["a tiny picture"])

    session_id = await _chat(served)
    name = "image.png"
    stored = await served.client.get(f"/api/sessions/{session_id}/attachments/{name}")
    assert stored.status_code == 200 and stored.content == PNG  # decrypted on the way
    user = (await _messages(served, session_id))[0]
    assert "这是什么" in json.dumps(user, ensure_ascii=False)
    assert name in json.dumps(user, ensure_ascii=False)
    assert len(await _messages(served, session_id)) == 2  # one turn, not two


async def test_a_file_arrives_under_its_name(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    param, key = fake.put_media(b"a,b\n1,2\n")
    script.append(text("two columns"))
    fake.says(
        {
            "type": 4,
            "file_item": {
                "file_name": "table.csv",
                "media": {
                    "encrypt_query_param": param,
                    # The other key form: base64 of the hex text.
                    "aes_key": base64.b64encode(key.hex().encode()).decode(),
                },
            },
        }
    )
    await until(lambda: fake.texts() == ["two columns"])
    session_id = await _chat(served)
    stored = await served.client.get(
        f"/api/sessions/{session_id}/attachments/table.csv", params={"download": 1}
    )
    assert stored.content == b"a,b\n1,2\n"


async def test_voice_uses_its_transcription(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    fake.says({"type": 3, "voice_item": {"playtime": 900}})
    await until(lambda: fake.texts())
    assert "语音" in fake.texts()[0]
    script.append(text("heard"))
    fake.says({"type": 3, "voice_item": {"text": "明天提醒我"}})
    await until(lambda: fake.texts()[-1] == "heard")
    messages = await _messages(served, await _chat(served))
    assert messages[0]["content"] == "明天提醒我"


def _taken(bridges: list[Bridge]) -> bool:
    """Whether the bridge has handled everything the owner sent so far."""
    peer = bridges[-1]._peers.get(OWNER)
    return peer is not None and peer.queue.empty() and not peer.open and not peer.busy


async def test_an_approval_is_answered_with_1(
    served: Any, fake: FakeILink, bridges: list[Bridge], script: list[Any], until: Any
) -> None:
    script += [call("shell", {"command": "rm -rf build"}), text("removed")]
    (served.workspace / "build").mkdir()
    fake.says_text("清一下 build")
    await until(lambda: fake.texts())
    asked = fake.texts()[0]
    assert asked.startswith("需要你同意：shell\ncommand: rm -rf build")
    assert asked.endswith("回复 1 同意，2 拒绝")
    assert (served.workspace / "build").exists()

    # Anything else is an ordinary message: steered in, and the card waits.
    fake.says_text("等等，先别急")
    await until(lambda: _taken(bridges))
    runs = (await served.client.get("/api/runs")).json()
    assert runs[0]["status"] == "blocked_on_approval"

    fake.says_text("1")
    await until(lambda: fake.texts()[-1] == "removed")
    assert not (served.workspace / "build").exists()
    contents = [m.get("content") for m in await _messages(served, await _chat(served))]
    assert "等等，先别急" in contents and "1" not in contents


async def test_an_approval_is_refused_with_2(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [call("shell", {"command": "rm -rf build"}), text("left alone")]
    (served.workspace / "build").mkdir()
    fake.says_text("清一下 build")
    await until(lambda: fake.texts())
    fake.says_text("2")
    await until(lambda: fake.texts()[-1] == "left alone")
    assert (served.workspace / "build").exists()


async def test_a_question_is_answered_by_the_next_reply(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [
        call(
            "ask_human",
            {
                "question": "Which city?",
                "options": [{"label": "Paris"}, {"label": "Rome"}],
            },
        ),
        text("Rome it is"),
    ]
    fake.says_text("订票")
    await until(lambda: fake.texts())
    assert fake.texts()[0].startswith("Which city?\n1. Paris\n2. Rome")
    fake.says_text("2")
    await until(lambda: fake.texts()[-1] == "Rome it is")
    messages = await _messages(served, await _chat(served))
    assert "Rome" in json.dumps(messages[-2])


async def test_a_message_during_a_run_steers_it(
    served: Any,
    fake: FakeILink,
    bridges: list[Bridge],
    script: list[Any],
    gated: Any,
    until: Any,
) -> None:
    gate = gated(text("first answer"))
    script += [gate, text("answer to both")]
    fake.says_text("第一条")
    session_id = await until(lambda: _session(served))
    await until(lambda: gate.reached)
    fake.says_text("第二条")
    await until(lambda: len(fake.cursors) and fake.cursors[-1] == "2" and _taken(bridges))
    gate.open()
    await until(lambda: fake.texts() == ["first answer", "answer to both"])
    # One run took both: no second run was started.
    await _messages(served, session_id)
    history = await served.client.get("/api/runs/history", params={"session_id": session_id})
    assert len(history.json()) == 1


async def _session(served: Any) -> str | None:
    status = (await served.client.get("/ext/weixin/status")).json()
    return status.get("session_id")


async def test_new_keeps_the_mode_set_on_the_page(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [text("one"), text("two")]
    fake.says_text("first chat")
    await until(lambda: fake.texts() == ["one"])
    first = await _chat(served)
    await _messages(served, first)
    res = await served.client.patch(f"/api/sessions/{first}", json={"workspace_mode": "readonly"})
    assert res.status_code == 200, res.text

    fake.says_text("/new")
    await until(lambda: len(fake.texts()) == 2)
    fake.says_text("second chat")
    await until(lambda: fake.texts()[-1] == "two")
    second = await _chat(served)
    assert second != first
    await _messages(served, second)
    made = (await served.client.get(f"/api/sessions/{second}")).json()
    was = (await served.client.get(f"/api/sessions/{first}")).json()
    assert made["workspace_mode"] == "readonly"
    assert made["workspace_root"] == was["workspace_root"]


async def test_new_and_stop(
    served: Any, fake: FakeILink, script: list[Any], gated: Any, until: Any
) -> None:
    script.append(text("one"))
    fake.says_text("first chat")
    await until(lambda: fake.texts() == ["one"])
    first = await _chat(served)

    fake.says_text("/new")
    await until(lambda: len(fake.texts()) == 2)
    second = await _chat(served)
    assert second != first

    gate = gated(text("never said"))
    script.append(gate)
    fake.says_text("second chat")
    await until(lambda: gate.reached)
    fake.says_text("/stop")
    await until(lambda: fake.texts()[-1] == "已停止。")
    await until(lambda: _idle(served))
    gate.open()
    assert len(await _messages(served, first)) == 2
    assert (await _messages(served, second))[0]["content"] == "second chat"

    fake.says_text("/stop")
    await until(lambda: fake.texts()[-1] == "现在没有在进行的回答。")
    fake.says_text("/help")
    await until(lambda: "/new" in fake.texts()[-1])
    assert "never said" not in fake.texts()


async def _idle(served: Any) -> bool:
    return not (await served.client.get("/api/runs")).json()


async def test_a_stranger_is_ignored(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    fake.says_text("let me in", sender=STRANGER)
    fake.says_text("/new", sender=STRANGER)
    fake.says_text("group talk", group_id="group-1")
    script.append(text("hello owner"))
    fake.says_text("hi")
    await until(lambda: fake.texts() == ["hello owner"])
    assert all(message["to_user_id"] == OWNER for message in fake.sent)
    sessions = (await served.client.get("/api/sessions")).json()
    rows = sessions["sessions"] if isinstance(sessions, dict) else sessions
    assert len(rows) == 1


async def test_a_run_error_is_said_briefly(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    fake.says_text("hi")  # the script is empty: the model call fails
    await until(lambda: fake.texts())
    assert fake.texts()[0].startswith("出错了：")
    script.append(text("better"))
    fake.says_text("again")  # and the bridge goes on
    await until(lambda: fake.texts()[-1] == "better")


async def test_send_weixin_file_reaches_wechat(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    (served.workspace / "report.pdf").write_bytes(b"%PDF-1.4 report")
    (served.workspace / "chart.png").write_bytes(PNG)
    script += [
        call("send_weixin_file", {"path": "report.pdf", "caption": "给你"}, call_id="c1"),
        call("send_weixin_file", {"path": "chart.png"}, call_id="c2"),
        text("sent both"),
    ]
    fake.says_text("把报告发我")
    await until(lambda: fake.texts()[-1:] == ["sent both"])

    assert fake.texts() == ["给你", "sent both"]
    file_item, image_item = (m["item_list"][0] for m in fake.sent if m["item_list"][0]["type"] != 1)
    assert file_item["type"] == 4
    assert file_item["file_item"]["file_name"] == "report.pdf"
    assert file_item["file_item"]["len"] == str(len(b"%PDF-1.4 report"))
    media = file_item["file_item"]["media"]
    key = bytes.fromhex(base64.b64decode(media["aes_key"]).decode())
    assert aes_decrypt(fake.cdn[media["encrypt_query_param"]], key) == b"%PDF-1.4 report"
    assert image_item["type"] == 2 and image_item["image_item"]["mid_size"] == 80
    kinds = sorted(u["media_type"] for u in fake.uploads.values())
    assert kinds == [1, 3]


def _system(turn: list[Any]) -> str:
    return next(str(e.content) for e in turn if getattr(e, "role", None) == "system")


async def test_a_wechat_chat_is_told_so(
    served: Any, fake: FakeILink, script: Any, until: Any
) -> None:
    script.append(text("hi"))
    fake.says_text("hello")
    await until(lambda: fake.texts() == ["hi"])
    assert "## This chat is on WeChat" in _system(script.seen[0])


async def test_a_page_chat_has_no_wechat_note_or_file_tool(
    served: Any, fake: FakeILink, script: Any
) -> None:
    (served.workspace / "report.pdf").write_bytes(b"%PDF-1.4 report")
    script += [call("send_weixin_file", {"path": "report.pdf"}), text("could not")]
    # A chat started from the page, not from WeChat.
    res = await served.client.post("/api/chat", json={"message": "send me the report"})
    assert res.status_code == 200, res.text
    assert "WeChat" not in _system(script.seen[0])
    messages = await _messages(served, res.json()["session_id"])
    result = next(m for m in messages if m["role"] == "tool")
    assert "send_weixin_file" in result["content"]  # no such tool here
    assert not fake.uploads and not fake.sent


async def test_a_restart_replays_nothing(
    served: Any, lovia_web: Callable[..., Any], fake: FakeILink, script: list[Any], until: Any
) -> None:
    script.append(text("one"))
    fake.says_text("before the restart")
    await until(lambda: fake.texts() == ["one"])
    first = await _chat(served)

    fake.cursors.clear()
    again = await lovia_web("weixin", "lovia_weixin:extension")
    await until(lambda: fake.cursors)
    assert fake.cursors[0] == "1"
    assert fake.notified[:3] == ["start", "stop", "start"]

    script.append(text("two"))
    fake.says_text("after the restart")
    await until(lambda: fake.texts() == ["one", "two"])
    assert await _chat(again) == first  # the same chat goes on
    assert len(await _messages(again, first)) == 4


@pytest.fixture
def suspend_soon(monkeypatch: pytest.MonkeyPatch) -> None:
    """A card nobody answers suspends its run at once, not after a minute."""
    from lovia.web import default

    monkeypatch.setattr(default, "SUSPEND_AFTER", 0.3)


async def _waiting(served: Any) -> bool:
    runs = (await served.client.get("/api/runs")).json()
    return bool(runs) and runs[0]["status"] == "waiting"


async def test_an_approval_answered_after_its_run_suspended(
    suspend_soon: None, served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [call("shell", {"command": "rm -rf build"}), text("removed")]
    (served.workspace / "build").mkdir()
    fake.says_text("清一下 build")
    await until(lambda: fake.texts())
    # Nobody answered in time: the run stopped at the card, and waits.
    await until(lambda: _waiting(served))

    fake.says_text("1")  # the answer resumes it, and its reply still arrives
    await until(lambda: fake.texts()[-1] == "removed")
    assert not (served.workspace / "build").exists()
    assert len(fake.texts()) == 2


async def test_a_question_answered_after_its_run_suspended(
    suspend_soon: None, served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [call("ask_human", {"question": "Which city?"}), text("Rome it is")]
    fake.says_text("订票")
    await until(lambda: fake.texts())
    await until(lambda: _waiting(served))
    fake.says_text("Rome")
    await until(lambda: fake.texts()[-1] == "Rome it is")
    assert fake.texts() == ["Which city?\n直接回复即可。", "Rome it is"]  # asked once


async def test_a_run_lovia_starts_itself_reaches_wechat(
    served: Any, fake: FakeILink, bridges: list[Bridge], script: list[Any], until: Any
) -> None:
    script.append(text("one"))
    fake.says_text("hi")
    await until(lambda: fake.texts() == ["one"])
    session_id = await _chat(served)
    await _messages(served, session_id)
    await until(lambda: bridges[-1].watching)

    # A schedule that continues the WeChat chat fires: no client started it.
    made = await served.client.post(
        "/api/schedules",
        json={
            "input": "daily report",
            "session_id": session_id,
            "trigger_kind": "every",
            "trigger_expr": "3600",
        },
    )
    assert made.status_code < 300, made.text
    script.append(text("the report"))
    fired = await served.client.post(f"/api/schedules/{made.json()['id']}/run")
    assert fired.status_code < 300, fired.text
    await until(lambda: fake.texts() == ["one", "the report"])
