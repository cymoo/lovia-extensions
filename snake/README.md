# Snake

[中文](README-zh.md)

A game of Snake for **lovia web**, to play while the assistant works. It adds
a **Snake** page to the sidebar.

- Arrow keys or WASD to turn, Space to pause, Enter or R to play again. On a
  phone, swipe to turn and tap to pause.
- When a run finishes, the game pauses and says so; **Open the chat** takes
  you to it.
- It also pauses when you leave the page or switch tabs, and picks up where
  you left off.
- Your best score is kept in this browser.

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/snake
```

or the PyPI name `lovia-snake`, then restart `lovia web`. It needs lovia
0.9.446 or newer.

## Credits

A port of the [Snake example extension](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/examples/extensions/snake.ts)
of [Pi](https://github.com/earendil-works/pi), MIT-licensed: see [NOTICE](NOTICE).

## Development

From the repository root, with lovia's web extra and pytest installed
(Playwright and Chromium for the browser tests, which are skipped without
them):

```
pytest snake
SNAKE_SHOTS=/tmp/shots pytest snake/tests/test_view.py   # with screenshots
```
