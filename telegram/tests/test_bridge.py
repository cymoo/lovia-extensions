"""The bridge end to end: the fake Bot API on one side, a real ``lovia web``
with a scripted model on the other, the extension loaded by lovia's own
loader in between."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fake_bot import OWNER, STRANGER, TOKEN, FakeBot
from lovia.testing import call, text

from lovia_telegram.bridge import Bridge
from lovia_telegram.store import Account, Store

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


async def _messages(served: Any, session_id: str) -> list[dict[str, Any]]:
    """The chat's entries, once its run has ended."""
    for _ in range(250):
        if not (await served.client.get("/api/runs")).json():
            break
        await asyncio.sleep(0.02)
    res = await served.client.get(f"/api/sessions/{session_id}")
    assert res.status_code == 200, res.text
    return list(res.json()["entries"])


async def _status(served: Any) -> dict[str, Any]:
    return dict((await served.client.get("/ext/telegram/status")).json())


async def _chat(served: Any) -> str:
    return str((await _status(served))["session_id"])


async def _idle(served: Any) -> bool:
    return not (await served.client.get("/api/runs")).json()


# ------------------------------------------------------------------ setup -


async def test_a_token_pairs_with_the_first_who_sends_the_code(
    lovia_web: Callable[..., Any], fake: FakeBot, script: list[Any], until: Any
) -> None:
    served = await lovia_web()
    rows = {row["id"]: row for row in (await served.client.get("/api/extensions")).json()}
    assert rows["telegram"]["status"] == "running", rows
    assert await _status(served) == {"state": "setup"}

    bad = (await served.client.post("/ext/telegram/token", json={"token": "nope"})).json()
    assert bad["state"] == "setup" and "token" in bad["error"]
    fake.token = "999:" + "x" * 35  # Telegram knows another token
    refused = (await served.client.post("/ext/telegram/token", json={"token": TOKEN})).json()
    assert refused["state"] == "setup" and "不认" in refused["error"]
    assert await _status(served) == {"state": "setup"}  # an error is the answer's only

    fake.token = TOKEN
    res = await served.client.post("/ext/telegram/token", json={"token": f"  {TOKEN}\n"})
    pairing = res.json()
    assert pairing["state"] == "pairing" and pairing["bot"] == fake.username
    code = pairing["code"].split()[1]
    assert pairing["code"] == f"/pair {code}" and len(code) == 6
    assert [c["command"] for c in fake.commands or []] == ["new", "stop", "help"]

    # The token sits in a file only the owner reads, and nowhere else.
    data = served.home / "extensions" / "telegram" / "data"
    assert (data / "account.json").stat().st_mode & 0o777 == 0o600
    assert TOKEN not in json.dumps(await _status(served))

    # Strangers and wrong codes pair nobody, and hear nothing.
    fake.says("hello", sender=STRANGER)
    fake.says("/pair 000000" if code != "000000" else "/pair 111111", sender=STRANGER)
    fake.says(f"/pair {code}", sender=STRANGER, chat_type="group", chat_id=-5)
    await until(lambda: len(fake.offsets) >= 3 and fake.offsets[-1] == 4)
    assert (await _status(served))["state"] == "pairing" and not fake.texts(STRANGER)

    fake.says(f"/pair {code}")
    await until(lambda: fake.texts())
    assert fake.texts()[0].startswith("已连接。")
    status = await _status(served)
    assert status["state"] == "connected" and status["bot"] == fake.username
    assert "code" not in status

    # It answers at once: no restart.
    script.append(text("pong"))
    fake.says("ping")
    await until(lambda: fake.texts()[-1:] == ["pong"])
    # A second /pair from the stranger, now with the code, changes nothing.
    fake.says(f"/pair {code}", sender=STRANGER)
    assert (await served.client.post("/ext/telegram/disconnect")).json() == {"state": "setup"}
    assert not (data / "account.json").exists()


async def test_wrong_codes_replace_the_code(
    lovia_web: Callable[..., Any], fake: FakeBot, until: Any
) -> None:
    served = await lovia_web()
    first = (await served.client.post("/ext/telegram/token", json={"token": TOKEN})).json()
    wrong = "000000" if first["code"] != "/pair 000000" else "111111"
    for _ in range(Bridge.pairing_tries):
        fake.says(f"/pair {wrong}", sender=STRANGER)

    async def replaced() -> bool:
        return (await _status(served))["code"] != first["code"]

    await until(replaced)


async def test_a_token_change_and_removal_apply_without_a_restart(
    served: Any, fake: FakeBot, bridges: list[Bridge], script: list[Any], until: Any
) -> None:
    script.append(text("one"))
    fake.says("hi")
    await until(lambda: fake.texts() == ["one"])
    chat = await _chat(served)

    # BotFather's /revoke: the same bot, a new token. Owner and chat stay.
    new_token = "123456789:BBAnotherTokenForTests_abcdefghijk"
    fake.token = new_token
    res = await served.client.post("/ext/telegram/token", json={"token": new_token})
    assert res.json()["state"] == "connected"
    script.append(text("two"))
    fake.says("again")
    await until(lambda: fake.texts()[-1:] == ["two"])
    assert await _chat(served) == chat

    await served.client.post("/ext/telegram/disconnect")
    polls = len(fake.offsets)
    fake.says("anyone?")
    await asyncio.sleep(0.3)
    assert len(fake.offsets) <= polls + 1  # the poller is gone
    assert fake.texts()[-1] == "two"


async def test_a_stranger_is_ignored(
    served: Any, fake: FakeBot, script: list[Any], until: Any, caplog: Any
) -> None:
    caplog.set_level(logging.DEBUG, logger="lovia_telegram")
    fake.says("let me in", sender=STRANGER)
    fake.says("/new", sender=STRANGER)
    fake.says("group talk", sender=OWNER, chat_type="group", chat_id=-100)
    fake.taps(1, "ap:deadbeef:y", sender=STRANGER)
    script.append(text("hello owner"))
    fake.says("hi")
    await until(lambda: fake.texts() == ["hello owner"])
    assert not fake.texts(STRANGER) and not fake.texts(-100)
    sessions = (await served.client.get("/api/sessions")).json()
    rows = sessions["sessions"] if isinstance(sessions, dict) else sessions
    assert len(rows) == 1
    # A stranger's id is logged, at debug level only.
    said = [r for r in caplog.records if str(STRANGER) in r.getMessage()]
    assert said and all(r.levelno == logging.DEBUG for r in said)


# -------------------------------------------------------------- answers -


async def test_an_answer_streams_by_editing_one_message(
    served: Any, fake: FakeBot, script: list[Any], trickled: Any, until: Any, caplog: Any
) -> None:
    caplog.set_level(logging.DEBUG)
    answer = "Here is **the plan**:\n\n" + "\n".join(f"- step {n} of the work" for n in range(12))
    script.append(trickled(text(answer), every=0.03, size=6))
    fake.says("plan it")
    await until(lambda: fake.texts() and "step 11" in fake.texts()[-1], timeout=20)
    await until(lambda: _idle(served))

    sends, edits = fake.calls("sendMessage"), fake.calls("editMessageText")
    assert len(sends) == 1 and len(edits) >= 2, (len(sends), len(edits))
    assert len(fake.texts()) == 1
    assert fake.texts()[0].startswith("Here is the plan:\n\n• step 0 of the work")
    assert "<b>the plan</b>" in edits[-1]["text"] and edits[-1]["parse_mode"] == "HTML"
    times = [at for name, _, at in fake.log if name in ("sendMessage", "editMessageText")]
    assert all(b - a >= 0.045 for a, b in zip(times, times[1:], strict=False))  # paced
    assert fake.calls("sendChatAction")[0] == {"chat_id": OWNER, "action": "typing"}

    session_id = await _chat(served)
    messages = await _messages(served, session_id)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "plan it"
    # The token reached no log line, httpx's included.
    assert TOKEN not in caplog.text and TOKEN.split(":")[1] not in caplog.text


async def test_html_telegram_refuses_goes_as_plain_text(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    fake.reject_html = True
    script.append(text("Some **bold** text"))
    fake.says("hi")
    await until(lambda: fake.texts() == ["Some **bold** text"])
    assert not fake.last()["html"]


async def test_a_long_answer_is_sent_in_parts(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    answer = "\n\n".join(["段落" * 900] * 5)  # 9000 characters
    script.append(text(answer))
    fake.says("写长一点")
    await until(lambda: len(fake.texts()) == 3 and "\n\n".join(fake.texts()) == answer)
    assert all(len(part) <= 4096 for part in fake.texts())


async def test_a_429_is_waited_out(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    fake.limit["sendMessage"] = 2  # 2 × 0.05 s in tests
    script.append(text("slowly"))
    fake.says("hi")
    await until(lambda: fake.texts() == ["slowly"])
    sends = [at for name, _, at in fake.log if name == "sendMessage"]
    assert len(sends) == 2 and sends[1] - sends[0] >= 0.1


async def test_a_run_error_is_said_and_the_bridge_goes_on(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    fake.says("hi")  # the script is empty: the model call fails
    await until(lambda: fake.texts())
    assert fake.texts()[0].startswith("出错了：")
    script.append(text("better"))
    fake.says("again")
    await until(lambda: fake.texts()[-1] == "better")


# -------------------------------------------------------------- approvals -


async def _card(fake: FakeBot, until: Any) -> dict[str, Any]:
    """The message with buttons, as the fake keeps it (edits show in it)."""
    found = await until(lambda: next((m for m in fake.messages.values() if m["markup"]), None))
    return found  # type: ignore[no-any-return]


async def test_an_approval_is_answered_with_a_button(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script += [call("shell", {"command": "rm -rf build"}), text("removed")]
    (served.workspace / "build").mkdir()
    fake.says("清一下 build")
    card = await _card(fake, until)
    assert card["text"].startswith("需要你同意：shell\ncommand: rm -rf build")
    (approve, yes), (deny, _) = fake.buttons(card)
    assert (approve, deny) == ("同意", "拒绝")
    assert (served.workspace / "build").exists()

    # Unanswered, it waits: a message meanwhile steers the run, the card stays.
    fake.says("等等，先别急")
    await asyncio.sleep(0.5)
    runs = (await served.client.get("/api/runs")).json()
    assert runs[0]["status"] == "blocked_on_approval"
    assert card["markup"]

    message_id = next(i for i, m in fake.messages.items() if m is card)
    fake.taps(message_id, yes)
    await until(lambda: fake.texts()[-1] == "removed")
    assert not (served.workspace / "build").exists()
    assert card["text"].startswith("已同意：shell") and card["markup"] is None
    assert fake.calls("answerCallbackQuery")[0]["callback_query_id"].startswith("cb-")
    contents = [m.get("content") for m in await _messages(served, await _chat(served))]
    assert "等等，先别急" in contents

    # A tap on a card that is over says so.
    fake.taps(message_id, yes)
    await until(lambda: len(fake.calls("answerCallbackQuery")) == 2)
    assert fake.calls("answerCallbackQuery")[1]["text"] == "这个请求已经结束了。"


async def test_an_approval_is_refused_with_a_button(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script += [call("shell", {"command": "rm -rf build"}), text("left alone")]
    (served.workspace / "build").mkdir()
    fake.says("清一下 build")
    card = await _card(fake, until)
    message_id = next(i for i, m in fake.messages.items() if m is card)
    fake.taps(message_id, fake.buttons(card)[1][1])
    await until(lambda: fake.texts()[-1] == "left alone")
    assert (served.workspace / "build").exists()
    assert card["text"].startswith("已拒绝：shell")


async def test_a_question_is_answered_by_a_button_or_the_next_reply(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script += [
        call("ask_human", {"question": "Which city?",
                           "options": [{"label": "Paris"}, {"label": "Rome"}]}),
        text("Rome it is"),
        call("ask_human", {"question": "How many?"}, call_id="call_2"),
        text("three, then"),
    ]  # fmt: skip
    fake.says("订票")
    card = await _card(fake, until)
    assert card["text"].startswith("Which city?")
    assert [label for label, _ in fake.buttons(card)] == ["Paris", "Rome"]
    message_id = next(i for i, m in fake.messages.items() if m is card)
    fake.taps(message_id, fake.buttons(card)[1][1])
    await until(lambda: fake.texts()[-1] == "Rome it is")
    assert card["text"].endswith("你的回答：Rome") and card["markup"] is None

    fake.says("再订一张")
    await until(lambda: fake.texts()[-1].startswith("How many?"))
    fake.says("3")
    await until(lambda: fake.texts()[-1] == "three, then")
    assert fake.texts()[-2].endswith("你的回答：3")
    messages = await _messages(served, await _chat(served))
    assert "Rome" in json.dumps(messages, ensure_ascii=False)
    assert "3" not in [m.get("content") for m in messages if m["role"] == "user"]


@pytest.fixture
def suspend_soon(monkeypatch: pytest.MonkeyPatch) -> None:
    """A card nobody answers suspends its run at once, not after a minute."""
    from lovia.web import default

    monkeypatch.setattr(default, "SUSPEND_AFTER", 0.3)


async def test_a_card_still_works_after_its_run_suspended_and_a_restart(
    suspend_soon: None,
    served: Any,
    lovia_web: Callable[..., Any],
    fake: FakeBot,
    script: list[Any],
    until: Any,
) -> None:
    script += [call("shell", {"command": "rm -rf build"}), text("removed")]
    (served.workspace / "build").mkdir()
    fake.says("清一下 build")
    card = await _card(fake, until)

    async def waiting() -> bool:
        runs = (await served.client.get("/api/runs")).json()
        return bool(runs) and runs[0]["status"] == "waiting"

    await until(waiting)  # nobody answered in time: no auto-deny, it waits
    await lovia_web()
    message_id = next(i for i, m in fake.messages.items() if m is card)
    fake.taps(message_id, fake.buttons(card)[0][1])
    await until(lambda: fake.texts()[-1] == "removed")
    assert not (served.workspace / "build").exists()
    assert card["text"].startswith("已同意：shell")


# -------------------------------------------------------------- the chat -


def _taken(bridges: list[Bridge]) -> bool:
    """Whether the bridge has handled everything the owner sent so far."""
    chat = bridges[-1]._chats.get(OWNER)
    return chat is not None and chat.queue.empty() and not chat.busy and not chat.albums


async def test_a_message_during_a_run_steers_it(
    served: Any, fake: FakeBot, bridges: list[Bridge], script: list[Any], gated: Any, until: Any
) -> None:
    gate = gated(text("first answer"))
    script += [gate, text("answer to both")]
    fake.says("第一条")
    # Not just live: past reading its first turn's input, or the steer joins it.
    await until(lambda: gate.reached)
    fake.says("第二条")
    await until(lambda: fake.offsets[-1] == 3 and _taken(bridges))
    gate.open()

    async def seen() -> Any:
        session_id = await _chat(served)
        chat = (await served.client.get(f"/api/sessions/{session_id}")).json()
        runs = (await served.client.get("/api/runs")).json()
        entries = [(m["role"], m.get("content")) for m in chat.get("entries", [])]
        return {"telegram": fake.texts(), "entries": entries, "runs": runs}

    await until(lambda: fake.texts() == ["first answer", "answer to both"], describe=seen)
    session_id = await _chat(served)
    await _messages(served, session_id)
    history = await served.client.get("/api/runs/history", params={"session_id": session_id})
    assert len(history.json()) == 1  # one run took both


async def test_new_keeps_the_mode_set_on_the_page(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script += [text("one"), text("two")]
    fake.says("first chat")
    await until(lambda: fake.texts() == ["one"])
    first = await _chat(served)
    await _messages(served, first)
    res = await served.client.patch(f"/api/sessions/{first}", json={"workspace_mode": "readonly"})
    assert res.status_code == 200, res.text

    fake.says("/new")
    await until(lambda: fake.texts()[-1] == "已开新对话。")
    fake.says("second chat")
    await until(lambda: fake.texts()[-1] == "two")
    second = await _chat(served)
    assert second != first
    await _messages(served, second)
    made = (await served.client.get(f"/api/sessions/{second}")).json()
    was = (await served.client.get(f"/api/sessions/{first}")).json()
    assert made["workspace_mode"] == "readonly"
    assert made["workspace_root"] == was["workspace_root"]


async def test_new_and_stop(
    served: Any, fake: FakeBot, script: list[Any], gated: Any, until: Any
) -> None:
    script.append(text("one"))
    fake.says("first chat")
    await until(lambda: fake.texts() == ["one"])
    first = await _chat(served)

    fake.says("/new")
    await until(lambda: fake.texts()[-1] == "已开新对话。")
    second = await _chat(served)
    assert second != first

    gate = gated(text("never said"))
    script.append(gate)
    fake.says("second chat")
    await until(lambda: gate.reached)
    fake.says("/stop@lovia_test_bot")
    await until(lambda: fake.texts()[-1] == "已停止。")
    await until(lambda: _idle(served))
    gate.open()
    assert len(await _messages(served, first)) == 2
    assert (await _messages(served, second))[0]["content"] == "second chat"

    fake.says("/stop")
    await until(lambda: fake.texts()[-1] == "现在没有在进行的回答。")
    fake.says("/help")
    await until(lambda: "/new" in fake.texts()[-1])
    assert "never said" not in fake.texts()


# ----------------------------------------------------------------- media -


async def test_a_photo_arrives_as_an_attachment(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script.append(text("a tiny picture"))
    fake.says_photo(PNG, caption="这是什么")
    await until(lambda: fake.texts() == ["a tiny picture"])
    # The largest size was fetched, not the thumbnail.
    assert [c["file_id"] for c in fake.calls("getFile")] == ["file-1"]
    session_id = await _chat(served)
    stored = await served.client.get(f"/api/sessions/{session_id}/attachments/photo.jpg")
    assert stored.status_code == 200 and stored.content == PNG
    user = (await _messages(served, session_id))[0]
    said = json.dumps(user, ensure_ascii=False)
    assert "这是什么" in said and "photo.jpg" in said


async def test_an_album_is_one_message(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script.append(text("two pictures"))
    fake.says_photo(PNG, caption="比较一下", media_group_id="g1")
    fake.says_photo(PNG, media_group_id="g1")
    await until(lambda: fake.texts() == ["two pictures"])
    messages = await _messages(served, await _chat(served))
    assert len(messages) == 2  # one turn
    parts = messages[0]["content"]
    assert parts[0] == {"type": "text", "text": "比较一下"}
    assert [p["type"] for p in parts].count("image") == 2


async def test_a_document_arrives_under_its_name(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script.append(text("two columns"))
    fake.says_document(b"a,b\n1,2\n", "table.csv")
    await until(lambda: fake.texts() == ["two columns"])
    stored = await served.client.get(
        f"/api/sessions/{await _chat(served)}/attachments/table.csv", params={"download": 1}
    )
    assert stored.content == b"a,b\n1,2\n"


async def test_voice_without_transcription_is_a_file(
    monkeypatch: pytest.MonkeyPatch, served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    script.append(text("heard a file"))
    fake.says_voice(b"OggS fake voice")
    await until(lambda: fake.texts() == ["heard a file"])
    stored = await served.client.get(
        f"/api/sessions/{await _chat(served)}/attachments/voice.ogg", params={"download": 1}
    )
    assert stored.content == b"OggS fake voice"

    # An upload list without audio: the bridge says so.
    monkeypatch.setenv("LOVIA_UPLOAD_ALLOWED_EXT", "png")
    fake.says_voice(b"OggS fake voice")
    await until(lambda: fake.texts()[-1] == "这种文件收不了：voice.ogg")


async def _hearing(
    served: Any, monkeypatch: pytest.MonkeyPatch, engine: Callable[..., Any]
) -> None:
    """Voice input on in lovia web, with ``engine`` as its transcriber."""
    monkeypatch.setattr("lovia.web.config.runtime.openai_transcriber", lambda **kw: engine)
    res = await served.client.put(
        "/api/config/voice", json={"base_url": "https://stt.example/v1", "model": "m"}
    )
    assert res.status_code == 200, res.text
    assert (await served.client.get("/api/info")).json()["features"]["transcription"]


async def test_voice_is_transcribed_as_the_ogg_it_is(
    monkeypatch: pytest.MonkeyPatch, served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    # No ffmpeg needed: the OGG goes to lovia as it came from Telegram.
    monkeypatch.setenv("PATH", "")
    heard: list[Any] = []

    async def engine(request: Any) -> str:
        heard.append(request)
        return "remind me at noon"

    await _hearing(served, monkeypatch, engine)
    script.append(text("will do"))
    fake.says_voice(b"OggS fake voice")
    await until(lambda: fake.texts() == ["will do"])
    assert [(r.audio, r.media_type) for r in heard] == [(b"OggS fake voice", "audio/ogg")]
    messages = await _messages(served, await _chat(served))
    assert messages[0]["content"] == "remind me at noon"
    assert not messages[0].get("attachments")


async def test_voice_the_service_refuses_goes_as_a_file(
    monkeypatch: pytest.MonkeyPatch, served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    async def engine(request: Any) -> str:
        raise RuntimeError("cannot decode")

    await _hearing(served, monkeypatch, engine)
    script.append(text("got the file"))
    fake.says_voice(b"OggS fake voice")
    await until(lambda: fake.texts() == ["got the file"])
    stored = await served.client.get(
        f"/api/sessions/{await _chat(served)}/attachments/voice.ogg", params={"download": 1}
    )
    assert stored.content == b"OggS fake voice"


async def test_send_telegram_file_reaches_telegram(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    (served.workspace / "report.pdf").write_bytes(b"%PDF-1.4 report")
    (served.workspace / "chart.png").write_bytes(PNG)
    script += [
        call("send_telegram_file", {"path": "report.pdf", "caption": "给你"}, call_id="c1"),
        call("send_telegram_file", {"path": "chart.png"}, call_id="c2"),
        text("sent both"),
    ]
    fake.says("把报告发我")
    await until(lambda: fake.texts()[-1:] == ["sent both"])
    document, photo = fake.sent_files
    assert (document["kind"], document["filename"], document["caption"]) == (
        "document", "report.pdf", "给你",
    )  # fmt: skip
    assert document["data"] == b"%PDF-1.4 report"
    assert (photo["kind"], photo["data"], photo["mime"]) == ("photo", PNG, "image/png")


def _system(turn: list[Any]) -> str:
    return next(str(e.content) for e in turn if getattr(e, "role", None) == "system")


async def test_a_telegram_chat_is_told_so(
    served: Any, fake: FakeBot, script: Any, until: Any
) -> None:
    script.append(text("hi"))
    fake.says("hello")
    await until(lambda: fake.texts() == ["hi"])
    assert "## This chat is on Telegram" in _system(script.seen[0])


async def test_a_page_chat_has_no_telegram_note_or_file_tool(
    served: Any, fake: FakeBot, script: Any
) -> None:
    (served.workspace / "report.pdf").write_bytes(b"%PDF-1.4 report")
    script += [call("send_telegram_file", {"path": "report.pdf"}), text("could not")]
    # A chat started from the page, not from Telegram.
    res = await served.client.post("/api/chat", json={"message": "send me the report"})
    assert res.status_code == 200, res.text
    assert "Telegram" not in _system(script.seen[0])
    messages = await _messages(served, res.json()["session_id"])
    result = next(m for m in messages if m["role"] == "tool")
    assert "send_telegram_file" in result["content"]  # no such tool here
    assert not fake.sent_files and not fake.messages


# ------------------------------------------------------------ robustness -


async def test_a_restart_replays_nothing(
    served: Any, lovia_web: Callable[..., Any], fake: FakeBot, script: list[Any], until: Any
) -> None:
    script.append(text("one"))
    fake.says("before the restart")
    await until(lambda: fake.texts() == ["one"])
    first = await _chat(served)

    fake.offsets.clear()
    again = await lovia_web()
    await until(lambda: fake.offsets)
    assert fake.offsets[0] == 2

    script.append(text("two"))
    fake.says("after the restart")
    await until(lambda: fake.texts() == ["one", "two"])
    assert await _chat(again) == first
    assert len(await _messages(again, first)) == 4


async def test_a_bad_update_does_not_stop_the_loop(
    served: Any, fake: FakeBot, script: list[Any], until: Any
) -> None:
    fake.says(None, chat_id="not-a-number")  # type: ignore[arg-type]
    fake.updates.append({"update_id": fake.next_update, "message": "garbage"})
    fake.next_update += 1
    script.append(text("still here"))
    fake.says("hi")
    await until(lambda: fake.texts() == ["still here"])


async def test_a_webhook_is_cleared(
    lovia_web: Callable[..., Any], fake: FakeBot, tmp_path: Path, script: list[Any], until: Any
) -> None:
    data = tmp_path / "home" / "extensions" / "telegram" / "data"
    data.mkdir(parents=True)
    Store(data).save_account(Account(TOKEN, fake.bot_id, fake.username, owner=OWNER))
    fake.webhook = True
    await lovia_web()
    script.append(text("polled"))
    fake.says("hi")
    await until(lambda: fake.texts() == ["polled"])
    assert fake.calls("deleteWebhook") == [{"drop_pending_updates": False}]
