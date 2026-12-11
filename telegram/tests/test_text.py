from __future__ import annotations

from fake_bot import _visible

from lovia_telegram.text import split, to_html, utf16_len


def test_markdown_becomes_telegram_html() -> None:
    md = (
        "# Title\n\n"
        "Some **bold**, *italic*, ~~gone~~ and `a < b`.\n"
        "- [link](https://example.com/?a=1&b=2)\n"
        "- [x] done\n"
        "> quoted *line*\n\n"
        "```python\nif a < b and c > d:\n    pass\n```\n"
        "see [the file](src/x.py) & 1 < 2"
    )
    out = to_html(md)
    assert out.startswith("<b>Title</b>\n\n")
    assert "Some <b>bold</b>, <i>italic</i>, <s>gone</s> and <code>a &lt; b</code>." in out
    assert '• <a href="https://example.com/?a=1&amp;b=2">link</a>' in out
    assert "☑ done" in out
    assert "<blockquote>quoted <i>line</i></blockquote>" in out
    assert (
        '<pre><code class="language-python">if a &lt; b and c &gt; d:\n    pass</code></pre>' in out
    )
    assert out.endswith("see the file &amp; 1 &lt; 2")
    assert _visible(out) is not None  # what Telegram takes


def test_the_model_cannot_write_tags() -> None:
    out = to_html('<b onclick="x">hi</b> <a href="javascript:alert(1)">x</a>')
    assert "<b" not in out.replace("&lt;b", "") and "&lt;a href" in out
    assert _visible(out) == '<b onclick="x">hi</b> <a href="javascript:alert(1)">x</a>'


def test_crossed_emphasis_drops_the_line_markup() -> None:
    out = to_html("**a *b** c*")
    assert _visible(out) == "**a *b** c*"


def test_an_unclosed_block_is_closed() -> None:
    assert to_html("```sh\nls -la") == '<pre><code class="language-sh">ls -la</code></pre>'
    assert to_html("partial **bol") == "partial **bol"


def test_split_cuts_at_paragraphs_and_reopens_code() -> None:
    text = "\n\n".join(["word " * 30] * 10)
    parts = split(text, limit=400)
    assert all(utf16_len(p) <= 400 for p in parts)
    assert " ".join(" ".join(parts).split()) == " ".join(text.split())

    code = "```py\n" + "\n".join(f"line_{n} = {n}" for n in range(80)) + "\n```"
    parts = split(code, limit=300)
    assert len(parts) > 1
    for part in parts:
        assert part.startswith("```py\n") and part.endswith("```")
        assert "<pre>" in to_html(part) or "<pre><code" in to_html(part)


def test_split_counts_utf16_and_keeps_earlier_parts_as_text_grows() -> None:
    emoji = "😀" * 300  # 600 UTF-16 units
    parts = split(emoji, limit=250)
    assert all(utf16_len(p) <= 250 for p in parts) and "".join(parts) == emoji

    text = ("段落内容 " * 100 + "\n\n") * 6
    first = split(text[:1500], limit=1000)
    later = split(text, limit=1000)
    assert first[0] == later[0]
