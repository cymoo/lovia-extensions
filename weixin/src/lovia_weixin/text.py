"""An answer as WeChat shows it: Markdown made plain, long text in parts."""

from __future__ import annotations

import re

#: openclaw-weixin's ``textChunkLimit``.
TEXT_LIMIT = 4000

_FENCE = re.compile(r"^\s*(```|~~~)")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_TASK = re.compile(r"^(\s*)[-*+]\s+\[([ xX])\]\s+")
_BULLET = re.compile(r"^(\s*)[-*+]\s+")
_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_LINK = re.compile(r"\[([^\]]+)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_CODE = re.compile(r"(`+)(.+?)\1")
_STRONG = re.compile(r"(\*\*\*|\*\*|___|__)(?=\S)(.+?)(?<=\S)\1")
_EM_STAR = re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])")
_EM_UNDER = re.compile(r"(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")


def _link(match: re.Match[str]) -> str:
    label, url = match.group(1).strip(), match.group(2)
    if not label or label == url:
        return url
    # A workspace path or an anchor says nothing in WeChat: the label does.
    return f"{label} ({url})" if "://" in url or url.startswith("mailto:") else label


def _inline(line: str) -> str:
    kept: list[str] = []

    def keep(match: re.Match[str]) -> str:
        kept.append(match.group(2).strip() if match.group(2).strip() else match.group(2))
        return f"\x00{len(kept) - 1}\x00"

    # Code spans first, set aside: nothing inside one is markup.
    line = _CODE.sub(keep, line)
    line = _IMAGE.sub(_link, line)
    line = _LINK.sub(_link, line)
    line = _STRONG.sub(r"\2", line)
    line = _STRIKE.sub(r"\1", line)
    line = _EM_STAR.sub(r"\1", line)
    line = _EM_UNDER.sub(r"\1", line)
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], line)


def to_plain(markdown: str) -> str:
    """Markdown as readable plain text: WeChat renders none of it."""
    out: list[str] = []
    fenced = False
    for line in markdown.replace("\r\n", "\n").split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            out.append(line)
            continue
        if _TABLE_RULE.match(line) and "|" in line:
            continue
        if _RULE.match(line):
            out.append("————")
            continue
        if heading := _HEADING.match(line):
            out.append(_inline(heading.group(1)))
            continue
        if task := _TASK.match(line):
            mark = "☐" if task.group(2) == " " else "☑"
            out.append(f"{task.group(1)}{mark} {_inline(line[task.end() :])}")
            continue
        if bullet := _BULLET.match(line):
            out.append(f"{bullet.group(1)}• {_inline(line[bullet.end() :])}")
            continue
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            cells = [_inline(c.strip()) for c in stripped[1:-1].split("|")]
            out.append(" | ".join(cells))
            continue
        out.append(_inline(line))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def split(text: str, limit: int = TEXT_LIMIT) -> list[str]:
    """``text`` in parts of at most ``limit`` characters, cut at a paragraph,
    else a line, else a space, else anywhere."""
    parts: list[str] = []
    rest = text.strip()
    while len(rest) > limit:
        cut = -1
        for mark in ("\n\n", "\n", " "):
            cut = rest.rfind(mark, 0, limit + 1)
            if cut >= limit // 2:
                break
            cut = -1
        if cut < 0:
            cut = limit
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        parts.append(rest)
    return parts
