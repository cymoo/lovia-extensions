# Pet

[中文](README-zh.md)

A cat on **lovia web**'s page that shows how your chats are doing: one look
says whether any of them needs you, a click takes you there.

| The cat | What it means | A click |
| --- | --- | --- |
| raises a paw, with an `!` | a chat waits for your approval or answer | opens it at the card |
| ears down, with an `×` | a run failed; until you look at that chat | opens it |
| smiles, tail up | a run finished, for 4 seconds | strokes the cat |
| types on a laptop | a run is going | strokes the cat |
| sits, or sleeps after 10 minutes | nothing is going on | strokes the cat |

The first that applies, from the top. About a chat that isn't on screen, a
bubble says which.

- **Where it sits:** beside the composer. Drag it anywhere; it stays there.
  On a phone, or with no room beside the composer, it sits in the top bar.
- **Hide it:** right-click it (or press and hold) → Hide. `/pet` brings it
  back.
- It stands still when your system asks for reduced motion.
- It is only a script in the page: it takes no part in a run, and keeps
  nothing but its place and whether it is hidden, in this browser.
- Where the page can't keep its event stream open and polls instead, the cat
  knows only about the chat on screen.

## Install

In lovia web, **Settings → Extensions**, install it from the list or by its
PyPI name `lovia-pet`, then restart `lovia web`. It needs
lovia 1.3.2 or newer.

## Development

From the repository root, with lovia's web extra and pytest installed
(Playwright and Chromium for the browser tests, Node for `test_mood.py`; each
is skipped without them):

```
pytest pet
PET_SHOTS=/tmp/shots pytest pet/tests/test_page.py   # with screenshots
```
