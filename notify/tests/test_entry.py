from __future__ import annotations

from pathlib import Path

import lovia
import pytest
from lovia.exceptions import UserError

import lovia_notify
from lovia_notify.store import mask
from lovia_notify.watch import answer, first_line

_NEEDED = ".".join(map(str, lovia_notify.REQUIRES_LOVIA))


def test_an_older_lovia_is_refused_with_the_version_it_needs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lovia, "__version__", "0.9.451")
    with pytest.raises(UserError) as refused:
        lovia_notify.extension(None)  # type: ignore[arg-type]
    assert "0.9.451" in str(refused.value)
    assert _NEEDED in (refused.value.hint or "")


@pytest.mark.parametrize("version", [_NEEDED, "0.9.500", "0.10.0", "1.0.0rc1"])
def test_this_lovia_and_newer_pass(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    monkeypatch.setattr(lovia, "__version__", version)
    lovia_notify._check_lovia()


def test_the_package_lists_no_lovia() -> None:
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["dependencies"] == []
    assert project["name"] == "lovia-notify"
    assert project["version"] == lovia_notify.__version__
    assert project["entry-points"]["lovia.web.extensions"] == {"notify": "lovia_notify:extension"}


def test_the_body_is_the_answers_first_line_of_prose() -> None:
    assert first_line("\n\n> **Done**: all `3` files\nmore") == "Done: all 3 files"
    assert first_line("```py\nprint(1)\n```") == "print(1)"
    assert first_line("x" * 300).endswith("…") and len(first_line("x" * 300)) == 180
    entries = [
        {"role": "user", "content": "old"},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "new"},
        {"role": "assistant", "content": [{"type": "text", "text": "- New answer"}]},
        {"role": "tool", "content": "result"},
    ]
    assert answer(entries) == "New answer"
    assert answer(entries[:3]) == ""


def test_a_secret_is_masked_to_a_hint() -> None:
    assert mask("") == ""
    assert mask("short") == "••••"
    assert mask("abcdefghijkl") == "••••ijkl"
    assert mask("https://open.feishu.cn/open-apis/bot/v2/hook/abc") == "https://open.feishu.cn/…"
