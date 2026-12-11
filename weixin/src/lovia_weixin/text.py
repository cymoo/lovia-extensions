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
#: Fenced by ASCII letters only (``a*b*c`` stays), not by Chinese: "存*已完成*的".
_EM_STAR = re.compile(r"(?<![A-Za-z0-9*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![A-Za-z0-9*])")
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


def _row(line: str) -> list[str] | None:
    stripped = line.strip()
    if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
        return [_inline(c.strip()) for c in stripped[1:-1].split("|")]
    return None


def _table(header: list[str] | None, rows: list[list[str]]) -> list[str]:
    """A table as a phone reads it: "key：value" for two columns, else a
    block per row, its first cell then "header：cell" lines."""
    if header is None:
        return [" | ".join(row) for row in rows]
    if not rows:
        return [" | ".join(header)]
    if len(header) == 2:
        return [f"{r[0]}：{r[1]}" if len(r) == 2 else " | ".join(r) for r in rows]
    out: list[str] = []
    for row in rows:
        out.append(row[0])
        # A ragged row keeps what both have.
        cells = zip(header[1:], row[1:], strict=False)
        out += [f"{h}：{c}" if h else c for h, c in cells if c]
        out.append("")
    return out[:-1]


def to_plain(markdown: str) -> str:
    """Markdown as readable plain text: WeChat renders none of it."""
    out: list[str] = []
    fenced = False
    header: list[str] | None = None
    rows: list[list[str]] = []
    for line in markdown.replace("\r\n", "\n").split("\n"):
        if not fenced:
            if _TABLE_RULE.match(line) and "|" in line:
                if rows and header is None:
                    header = rows.pop()
                continue
            if (row := _row(line)) is not None:
                rows.append(row)
                continue
        if header is not None or rows:
            out += _table(header, rows)
            header, rows = None, []
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            out.append(line)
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
        out.append(_inline(line))
    if header is not None or rows:
        out += _table(header, rows)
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
