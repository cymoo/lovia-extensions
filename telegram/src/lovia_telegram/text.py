"""An answer as Telegram shows it: Markdown as Telegram's HTML, long text in
parts.

Telegram's HTML knows a handful of tags (``b``, ``i``, ``s``, ``code``,
``pre``, ``a``, ``blockquote``) and wants ``&``, ``<`` and ``>`` escaped
everywhere else. Everything the model wrote is escaped; only the tags made
here are real. A line whose emphasis would cross (``**a *b** c*``) is sent
without its inline markup, and the caller sends plain text if Telegram still
refuses.
"""

from __future__ import annotations

import re

from .botapi import TEXT_LIMIT

#: What one message holds, with room for what a cut adds (a closing fence).
PART_LIMIT = TEXT_LIMIT - 96

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*([\w+#.-]*)")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_TASK = re.compile(r"^(\s*)[-*+]\s+\[([ xX])\]\s+")
_BULLET = re.compile(r"^(\s*)[-*+]\s+")
_QUOTE = re.compile(r"^\s{0,3}>\s?")
_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_LINK = re.compile(r"\[([^\]]+)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_CODE = re.compile(r"(`+)(.+?)\1")
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_EM_STAR = re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])")
_EM_UNDER = re.compile(r"(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_KEPT = re.compile(r"\x00(\d+)\x00")
_TAG = re.compile(r"<(/?)(b|i|s|code|a)\b[^>]*>")
_LINKABLE = ("http://", "https://", "mailto:", "tg://")


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _attr(text: str) -> str:
    return escape(text).replace('"', "&quot;")


def utf16_len(text: str) -> int:
    """Length as Telegram counts it: a character past U+FFFF is two."""
    return len(text) + sum(1 for c in text if ord(c) > 0xFFFF)


def _balanced(html: str) -> bool:
    stack: list[str] = []
    for match in _TAG.finditer(html):
        closing, name = match.group(1), match.group(2)
        if not closing:
            stack.append(name)
        elif not stack or stack.pop() != name:
            return False
    return not stack


def _inline(line: str) -> str:
    kept: list[str] = []

    def keep(html: str) -> str:
        kept.append(html)
        return f"\x00{len(kept) - 1}\x00"

    def link(match: re.Match[str]) -> str:
        label, url = match.group(1).strip(), match.group(2)
        if url.lower().startswith(_LINKABLE):
            return keep(f'<a href="{_attr(url)}">{escape(label or url)}</a>')
        # A workspace path or an anchor leads nowhere in Telegram: the label does.
        return keep(escape(label or url))

    # Code spans first, set aside: nothing inside one is markup.
    text = _CODE.sub(lambda m: keep(f"<code>{escape(m.group(2))}</code>"), line)
    text = _IMAGE.sub(link, text)
    text = _LINK.sub(link, text)
    plain = escape(text)
    html = _STRONG.sub(r"<b>\2</b>", plain)
    html = _STRIKE.sub(r"<s>\1</s>", html)
    html = _EM_STAR.sub(r"<i>\1</i>", html)
    html = _EM_UNDER.sub(r"<i>\1</i>", html)
    if not _balanced(html):
        html = plain
    for _ in range(3):  # a link's label may hold a code span
        html = _KEPT.sub(lambda m: kept[int(m.group(1))], html)
    return html


def to_html(markdown: str) -> str:
    """Markdown as Telegram's HTML; an unclosed code block is closed."""
    out: list[str] = []
    quote: list[str] = []
    fence: tuple[str, str, list[str]] | None = None

    def end_quote() -> None:
        if quote:
            out.append(f"<blockquote>{chr(10).join(quote)}</blockquote>")
            quote.clear()

    def end_fence(lang: str, lines: list[str]) -> None:
        code = escape("\n".join(lines))
        if lang:
            out.append(f'<pre><code class="language-{_attr(lang)}">{code}</code></pre>')
        else:
            out.append(f"<pre>{code}</pre>")

    for line in markdown.replace("\r\n", "\n").split("\n"):
        if fence is not None:
            marker, lang, lines = fence
            stripped = line.strip()
            if stripped.startswith(marker[0] * 3) and not stripped.strip(marker[0]):
                end_fence(lang, lines)
                fence = None
            else:
                lines.append(line)
            continue
        if opened := _FENCE.match(line):
            end_quote()
            fence = (opened.group(1), opened.group(2), [])
            continue
        if quoted := _QUOTE.match(line):
            quote.append(_inline(line[quoted.end() :]))
            continue
        end_quote()
        if _TABLE_RULE.match(line) and "|" in line:
            continue
        if _RULE.match(line):
            out.append("———")
        elif heading := _HEADING.match(line):
            out.append(f"<b>{_inline(heading.group(1))}</b>")
        elif task := _TASK.match(line):
            mark = "☐" if task.group(2) == " " else "☑"
            out.append(f"{escape(task.group(1))}{mark} {_inline(line[task.end() :])}")
        elif bullet := _BULLET.match(line):
            out.append(f"{escape(bullet.group(1))}• {_inline(line[bullet.end() :])}")
        else:
            stripped = line.strip()
            if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
                out.append(" | ".join(_inline(c.strip()) for c in stripped[1:-1].split("|")))
            else:
                out.append(_inline(line))
    if fence is not None:
        end_fence(fence[1], fence[2])
    end_quote()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _prefix(text: str, units: int) -> int:
    """How many characters of ``text`` fit in ``units`` UTF-16 code units."""
    used = 0
    for i, char in enumerate(text):
        used += 2 if ord(char) > 0xFFFF else 1
        if used > units:
            return i
    return len(text)


def _open_fence(text: str) -> tuple[str, str] | None:
    """The code block still open at the end of ``text``: ``(marker, lang)``."""
    fence: tuple[str, str] | None = None
    for line in text.split("\n"):
        if fence is not None:
            stripped = line.strip()
            if stripped.startswith(fence[0][0] * 3) and not stripped.strip(fence[0][0]):
                fence = None
        elif opened := _FENCE.match(line):
            fence = (opened.group(1), opened.group(2))
    return fence


def split(text: str, limit: int = PART_LIMIT) -> list[str]:
    """``text`` in parts of at most ``limit`` UTF-16 units, cut at a
    paragraph, else a line, else a space, else anywhere. A code block cut in
    two is closed at the end of one part and opened again in the next.

    A part, once followed by another, never changes as ``text`` grows: a
    streamed answer can finish one message and go on in the next.
    """
    parts: list[str] = []
    rest = text.strip()
    while utf16_len(rest) > limit:
        window = _prefix(rest, limit)
        cut, skip = window, 0
        for mark in ("\n\n", "\n", " "):
            found = rest.rfind(mark, 0, window)
            if found >= window // 2:
                cut, skip = found, len(mark)
                break
        head = rest[:cut].rstrip()
        rest = rest[cut + skip :]
        # Each part opens its own blocks: a cut one was opened again below.
        fence = _open_fence(head)
        if fence is not None:
            head += f"\n{fence[0]}"
            rest = f"{fence[0]}{fence[1]}\n{rest}"
        else:
            rest = rest.lstrip("\n")
        parts.append(head)
    if rest.strip():
        parts.append(rest)
    return parts
