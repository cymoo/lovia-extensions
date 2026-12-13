# lovia-example

A starting point for a [lovia web](https://github.com/cymoo/lovia) extension:
one tool for the assistant, one route, one page.

1. Copy this directory to `<id>/` (the id: `a-z`, `0-9`, `-`).
2. Rename `example`, `lovia_example` and `lovia-example` everywhere, and add
   the package to `known-first-party` in the repository's `pyproject.toml`.
3. Delete the `Extension` fields you do not need: each is optional.
4. Add it to the repository's `catalog.json`, with one line in English and
   one in Chinese.

```bash
pytest <id>          # from the repository root
```

To try it in a browser, install the directory in Settings → Extensions (a
local path works) and restart `lovia web`.
