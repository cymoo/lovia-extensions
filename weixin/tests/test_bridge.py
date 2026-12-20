"""WeChat's side end to end: the fake WeChat backend on one side, a real
``lovia web`` with a scripted model on the other, the extension loaded by
lovia's own loader in between. Following runs, steering, ``/new``'s carried
mode, suspended requests and the runs lovia starts itself are
``lovia.web.bridge``'s, and tested there."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from fake_ilink import OWNER, STRANGER, FakeILink, aes_decrypt
from lovia.testing import call, text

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
    served = await lovia_web()
    get = served.client.get

    async def needs_setup() -> bool:  # what lovia's Settings → Extensions says of it
        rows = {row["id"]: row for row in (await get("/api/extensions")).json()["extensions"]}
        assert rows["weixin"]["status"] == "running", rows
        return bool(rows["weixin"]["needs_setup"])

    assert await needs_setup()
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
    assert not await needs_setup()

    # No restart: it already answers.
    script.append(text("pong"))
    fake.says_text("ping")
    await until(lambda: fake.texts() == ["pong"])

    assert (await served.client.post("/ext/weixin/logout")).json() == {"state": "disconnected"}
    assert await needs_setup()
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


async def test_only_answers_are_sent(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [replace(call("clock", {}), content="让我看看时间"), text("现在是下午")]
    fake.says_text("几点了")
    await until(lambda: fake.texts())
    await _messages(served, await _chat(served))
    assert fake.texts() == ["现在是下午"]


async def test_a_long_answer_is_sent_in_parts(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    answer = "\n\n".join(["段落" * 900] * 5)  # 9000 characters
    script.append(text(answer))
    fake.says_text("写长一点")
    await until(lambda: len(fake.texts()) >= 3)
    assert all(len(part) <= 4000 for part in fake.texts())
    assert "\n\n".join(fake.texts()) == answer


async def test_an_image_burst_arrives_as_one_message(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    param, key = fake.put_media(PNG)
    plain, _ = fake.put_media(PNG)
    script.append(text("two tiny pictures"))
    fake.says(
        {
            "type": 2,
            "image_item": {"aeskey": key.hex(), "media": {"encrypt_query_param": param}},
        }
    )
    fake.cdn[plain] = PNG  # an image with no key was sent plain
    fake.says({"type": 2, "image_item": {"media": {"encrypt_query_param": plain}}})
    # An image waits for its burst to end; text that follows joins it.
    fake.says_text("这是什么")
    await until(lambda: fake.texts() == ["two tiny pictures"])

    session_id = await _chat(served)
    user = (await _messages(served, session_id))[0]
    said = json.dumps(user, ensure_ascii=False)
    assert "这是什么" in said
    # WeChat does not say the type: the name comes from the bytes.
    for name in ("image.png", "image-1.png"):
        assert name in said
        stored = await served.client.get(f"/api/sessions/{session_id}/attachments/{name}")
        assert stored.status_code == 200 and stored.content == PNG  # decrypted on the way
    assert len(await _messages(served, session_id)) == 2  # one turn, not three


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


async def test_a_file_wechat_will_not_give_is_said(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script.append(text("got the words"))
    fake.says(
        {"type": 1, "text_item": {"text": "看看这个"}},
        {"type": 4, "file_item": {"file_name": "gone.pdf", "media": {}}},
    )
    await until(lambda: len(fake.texts()) == 2)
    assert fake.texts() == ["没能从微信取到这个文件：gone.pdf", "got the words"]


async def test_voice_uses_its_transcription(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    fake.says({"type": 3, "voice_item": {"playtime": 900}})
    await until(lambda: fake.texts())
    assert fake.texts() == ["这条语音没能转成文字，请发文字。"]
    script.append(text("heard"))
    fake.says({"type": 3, "voice_item": {"text": "明天提醒我"}})
    await until(lambda: fake.texts()[-1] == "heard")
    messages = await _messages(served, await _chat(served))
    assert messages[0]["content"] == "明天提醒我"


async def test_an_approval_is_answered_with_1(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [call("shell", {"command": "rm -rf build"}), text("removed")]
    (served.workspace / "build").mkdir()
    fake.says_text("清一下 build")
    await until(lambda: fake.texts())
    asked = fake.texts()[0]
    assert asked.startswith("需要你同意：shell\ncommand: rm -rf build")
    assert asked.endswith("回复 1 同意，2 拒绝")
    assert (served.workspace / "build").exists()

    fake.says_text("1")
    await until(lambda: fake.texts()[-1] == "removed")
    assert not (served.workspace / "build").exists()
    contents = [m.get("content") for m in await _messages(served, await _chat(served))]
    assert "1" not in contents
    assert len(fake.texts()) == 2  # nothing said as the request closed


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


async def test_a_question_is_answered_by_a_number(
    served: Any, fake: FakeILink, script: list[Any], until: Any
) -> None:
    script += [
        call(
            "ask_human",
            {
                "question": "Which city?",
                "options": [{"label": "Paris"}, {"label": "Rome"}],
            },
            call_id="q1",
        ),
        text("Rome it is"),
        call("ask_human", {"question": "When?"}, call_id="q2"),
        text("Monday then"),
    ]
    fake.says_text("订票")
    await until(lambda: fake.texts())
    assert fake.texts()[0] == "Which city?\n1. Paris\n2. Rome\n回复序号，或直接回答。"
    fake.says_text("2")
    await until(lambda: fake.texts()[-1] == "Rome it is")
    messages = await _messages(served, await _chat(served))
    assert "Rome" in json.dumps(messages[-2])

    fake.says_text("再订一张")
    await until(lambda: fake.texts()[-1] == "When?\n直接回复即可。")
    fake.says_text("周一")
    await until(lambda: fake.texts()[-1] == "Monday then")


def test_a_question_with_no_words_is_drawn_in_chinese() -> None:
    from lovia.web.bridge import Ask

    from lovia_weixin.bridge import _drawn

    assert _drawn(Ask(id="0a1b2c3d", kind="question", title="", typed=True)) == (
        "助手有个问题要问你。\n直接回复即可。"
    )


async def test_the_commands_are_said_in_chinese(
    served: Any, fake: FakeILink, script: list[Any], gated: Any, until: Any
) -> None:
    script.append(text("one"))
    fake.says_text("first chat")
    await until(lambda: fake.texts() == ["one"])
    first = await _chat(served)

    fake.says_text("/new")
    await until(lambda: fake.texts()[-1] == "已开新对话。")
    assert await _chat(served) != first

    gate = gated(text("never said"))
    script.append(gate)
    fake.says_text("second chat")
    await until(lambda: gate.reached)
    fake.says_text("/STOP")
    await until(lambda: fake.texts()[-1] == "已停止。")
    await until(lambda: _idle(served))
    gate.open()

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

    # In order: the caption, the file, the image, then the answer.
    assert [m["item_list"][0]["type"] for m in fake.sent] == [1, 4, 2, 1]
    assert fake.texts() == ["给你", "sent both"]
    file_item, image_item = (m["item_list"][0] for m in fake.sent if m["item_list"][0]["type"] != 1)
    assert file_item["file_item"]["file_name"] == "report.pdf"
    assert file_item["file_item"]["len"] == str(len(b"%PDF-1.4 report"))
    media = file_item["file_item"]["media"]
    key = bytes.fromhex(base64.b64decode(media["aes_key"]).decode())
    assert aes_decrypt(fake.cdn[media["encrypt_query_param"]], key) == b"%PDF-1.4 report"
    assert image_item["image_item"]["mid_size"] == 80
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
    # The answer is out before its run has ended: restarted before that, the
    # run is interrupted, and the next message resumes it, its "one" again.
    assert len(await _messages(served, first)) == 2

    fake.cursors.clear()
    again = await lovia_web()
    await until(lambda: fake.cursors)
    assert fake.cursors[0] == "1"
    assert fake.notified[:3] == ["start", "stop", "start"]

    script.append(text("two"))
    fake.says_text("after the restart")
    await until(lambda: fake.texts() == ["one", "two"])
    assert await _chat(again) == first  # the same chat goes on
    assert len(await _messages(again, first)) == 4
