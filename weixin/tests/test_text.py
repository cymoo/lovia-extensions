from __future__ import annotations

from lovia_weixin.text import split, to_plain


def test_markdown_becomes_plain_text() -> None:
    markdown = """# Title

Some **bold**, *italic*, ~~gone~~ and `code_with_under_scores`.

- one
- [x] done
- [ ] todo

1. first

| a | b |
|---|---|
| 1 | **2** |

```python
print("**kept**")
```

See [the docs](https://example.com/docs) and [report](out/report.md).
![chart](charts/q3.png)

---
"""
    assert (
        to_plain(markdown)
        == """Title

Some bold, italic, gone and code_with_under_scores.

• one
☑ done
☐ todo

1. first

1：2

print("**kept**")

See the docs (https://example.com/docs) and report.
chart

————"""
    )


def test_emphasis_between_chinese_characters_goes() -> None:
    assert to_plain("Session 存*已完成*的 run，**粗体**也是") == "Session 存已完成的 run，粗体也是"


def test_a_wide_table_reads_a_block_per_row() -> None:
    markdown = """| 用法 | 你得到什么 | 入口 |
| --- | --- | --- |
| 库 | agent 循环 | `pip install lovia` |
| 现成 harness | 本地助手 | |
```
code
```"""
    assert to_plain(markdown) == (
        "库\n你得到什么：agent 循环\n入口：pip install lovia\n\n"
        "现成 harness\n你得到什么：本地助手\ncode"
    )
    assert to_plain("| a | b |\n| 1 | 2 |") == "a | b\n1 | 2"  # no header rule


def test_what_is_not_markup_is_left_alone() -> None:
    text = "rm *.txt *.md, snake_case_name, 2 * 3 * 4, a_b, a*b*c"
    assert to_plain(text) == text


def test_long_text_is_cut_at_a_paragraph_then_a_line() -> None:
    first, second = "a" * 30, "b" * 30
    assert split(f"{first}\n\n{second}", limit=40) == [first, second]
    assert split(f"{first}\n{second}", limit=40) == [first, second]
    assert split("c" * 90, limit=40) == ["c" * 40, "c" * 40, "c" * 10]
    assert split("short") == ["short"]
    assert split("  ") == []
    assert all(len(part) <= 4000 for part in split("字" * 9001))
