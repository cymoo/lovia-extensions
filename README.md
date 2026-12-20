# lovia-extensions

[中文](README-zh.md)

The official extensions for [lovia web](https://github.com/cymoo/lovia).
An extension is a Python package that adds pages, gives the assistant tools,
or connects a chat app.

An extension runs as lovia itself, with everything lovia can reach: install
only ones you trust.

## Catalog

| Extension | What it does | Install |
| --- | --- | --- |
| [weixin](weixin/) | Talk to the assistant from WeChat (ClawBot / iLink): text, voice, images and files in; answers, approvals and files out | `lovia-weixin` |
| [snake](snake/) | Snake to play while the assistant works; pauses and tells you when a run finishes. Ported from Pi's example | `lovia-snake` |
| [todos](todos/) | One page for the things you said you'd do, in any chat: the assistant notes them as you talk; tick, edit, add, and jump back to where you said it | `lovia-todos` |
| [telegram](telegram/) | Talk to the assistant from Telegram through your own bot: streamed answers, approval buttons, images, files and voice both ways | `lovia-telegram` |
| [bookmarks](bookmarks/) | Bookmark any message, yours or the assistant's; one page lists them, and a click lands back on the message | `lovia-bookmarks` |
| [themes](themes/) | Three whole colour themes, light and dark: Folio (warm paper), Tide (deep sea-blue), Contrast (AAA text); pick one in Settings → Appearance | `lovia-themes` |
| [usage](usage/) | How many tokens the assistant used: by day, model and chat, with costs from prices you enter | `lovia-usage` |
| [notify](notify/) | A phone notification when a reply is ready, a run failed or the assistant waits for you, through ntfy, Bark or a webhook | `lovia-notify` |
| [inspector](inspector/) | What each model call was sent, what changed since the call before, and why the cache missed; kept on your machine for 7 days. Needs lovia 1.3.0 | `lovia-inspector` |
| [pet](pet/) | A cat on the page that shows how your chats are doing: it raises a paw when one waits for you, and a click takes you to the card. Needs lovia 1.3.2 | `lovia-pet` |

**To install one:** in `lovia web` (0.9.475 or later), open Settings →
Extensions: the ones not installed yet are listed under **Official
extensions**, each with **Install**, which installs it from PyPI. Restart
`lovia web` afterwards. On an older lovia, enter its package's name instead,
e.g. `lovia-weixin`.

An app of your own that serves lovia's `default_app()` loads them too, in
three lines, from the same home (lovia 0.9.486 or later): see
[In an app of your own](https://cymoo.github.io/lovia/web-writing-extensions/#in-an-app-of-your-own).
There, restart the server yourself after an install.

That list is [`catalog.json`](catalog.json), which lovia reads from this
repository's `main`: an extension appears there once it is in the file, with
no new lovia release.

## Layout

```
<id>/                  one directory per extension; the id is its entry point's name
  pyproject.toml       dist `lovia-<id>`, entry point in `lovia.web.extensions`
  src/lovia_<id>/      the package (and its static/ page scripts)
  tests/
template/              how to start one: `lovia web init-extension`
catalog.json           what Settings → Extensions offers: id, source, en/zh name, description and README
conftest.py            shared test fixtures: a real `lovia web` with a scripted model
pyproject.toml         pytest and ruff settings for the whole repository
```

## Writing one

lovia's [Writing an extension](https://cymoo.github.io/lovia/web-writing-extensions/)
is the guide. Start it with `lovia web init-extension <id>`, then, here:
delete its `[tool.pytest.ini_options]` and `[tool.ruff…]` tables (the
repository's `pyproject.toml` has them), add its package to `known-first-party` there, and add `license = "MIT"`. The rules that matter:

- **Never list `lovia`, `httpx`, `pydantic` or `fastapi` as a dependency.**
  lovia installs an extension with `pip install --target`, which would put a
  second copy beside it. List only what lovia lacks.
- **Name the lovia it needs in its `host` extra**, one entry:
  `host = ["lovia[web]>=X.Y.Z"]`, and the same version in both READMEs'
  "needs lovia X.Y.Z or newer"; each extension has a test, on the `host`
  fixture, that the three agree: copy one. No install asks for the extra;
  lovia 0.9.495 and later check it before installing or importing the
  extension, an older lovia ignores it.
- Keep everything in `ctx.data`. Reach lovia through `ctx.api` (its HTTP API)
  and `window.lovia` (the page), not its internals. On the page, call the
  API with `lovia.fetch`: it adds the path prefix lovia is served under and
  hands a `401` to the page's sign-in; a bare `fetch` does neither.
- On the page, use lovia's `--lv-…` tokens, so it follows light and dark,
  and its [form controls](https://github.com/cymoo/lovia/blob/main/docs/en/web-extensions.md#form-controls)
  (`lv-btn`, `lv-input`, `lv-switch`) for buttons, fields and switches.
- If it does nothing until someone sets it up, say so with
  [`Extension(needs_setup=)`](https://cymoo.github.io/lovia/web-writing-extensions/#extension):
  Settings → Extensions then shows **Needs setup** and leads to its page. Only
  for what a person has to do, not for an outage that ends by itself.
- Add it to [`catalog.json`](catalog.json), with a name, a one-line
  description and a link to its README, each in English and Chinese; CI checks
  the file against the directories. The description must make sense without the
  name: a lovia that doesn't read `name` yet shows the id above it.

lovia's side is documented in
[Extending the page](https://github.com/cymoo/lovia/blob/main/docs/en/web-extensions.md).

## Developing

```bash
python -m venv .venv
.venv/bin/pip install "lovia[web] @ git+https://github.com/cymoo/lovia@main" pytest pytest-asyncio
.venv/bin/pip install -e weixin        # the one you work on: adds its own dependencies
.venv/bin/python -m pytest weixin      # from the repository root, one extension at a time
uvx ruff check . && uvx ruff format --check .
```

Tests are deterministic and need no network: `conftest.py` serves a real
`lovia web` with the extension and a scripted model. Browser tests are skipped
without Playwright and Chromium.

CI runs the tests of the extensions a change touches (all of them when a
shared file changes), against lovia's `main`.

## Releasing

Bump `version` in the extension's `pyproject.toml` (and its `__version__`),
merge, then tag the merge commit `<id>-v<version>`:

```bash
git tag weixin-v0.1.0 && git push origin weixin-v0.1.0
```

`.github/workflows/release.yml` checks the tag against the version, builds
that directory and publishes it to PyPI with
[trusted publishing](https://docs.pypi.org/trusted-publishers/).

**A new extension's first release needs a maintainer on PyPI:** add a pending
trusted publisher for the project `lovia-<id>` with owner `cymoo`, repository
`lovia-extensions`, workflow `release.yml` and environment `pypi` (the `pypi`
environment exists in this repository already), then push its tag. Until that
is done the release job fails at the publish step and nothing is uploaded.
PyPI holds one pending publisher per configuration, and every extension's is
the same, so add the next one only once the last has published. Later
releases need nothing on PyPI.

## License

MIT
