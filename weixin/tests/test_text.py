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

a | b
1 | 2

print("**kept**")

See the docs (https://example.com/docs) and report.
chart

————"""
    )


def test_what_is_not_markup_is_left_alone() -> None:
    text = "rm *.txt *.md, snake_case_name, 2 * 3 * 4, a_b"
    assert to_plain(text) == text


def test_long_text_is_cut_at_a_paragraph_then_a_line() -> None:
    first, second = "a" * 30, "b" * 30
    assert split(f"{first}\n\n{second}", limit=40) == [first, second]
    assert split(f"{first}\n{second}", limit=40) == [first, second]
    assert split("c" * 90, limit=40) == ["c" * 40, "c" * 40, "c" * 10]
    assert split("short") == ["short"]
    assert split("  ") == []
    assert all(len(part) <= 4000 for part in split("字" * 9001))
