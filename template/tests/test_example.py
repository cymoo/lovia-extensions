from __future__ import annotations

from typing import Any

from lovia.testing import call, text


async def test_the_assistant_takes_a_note_and_the_page_lists_it(
    lovia_web: Any, script: list[Any]
) -> None:
    # A real `lovia web` with this one extension; the model is scripted.
    served = await lovia_web("example", "lovia_example:extension")
    rows = {row["id"]: row for row in (await served.client.get("/api/extensions")).json()}
    assert rows["example"]["status"] == "running", rows

    script += [call("take_note", {"text": "buy milk"}), text("Noted.")]
    async with served.client.stream(
        "POST", "/api/chat/stream", json={"message": "note: buy milk"}
    ) as run:
        async for _ in run.aiter_lines():
            pass

    assert (await served.client.get("/ext/example/notes")).json() == ["buy milk"]
    page = await served.client.get("/ext/example/static/view.js")
    assert "registerView('example'" in page.text
