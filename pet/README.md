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
| sits, or sleeps after 10 minutes | nothing is going on | strokes the cat, or wakes it |

The first that applies, from the top. About a chat that isn't on screen, a
bubble says which.

## Playing with it

| You | The cat |
| --- | --- |
| come near with the mouse | follows it with its eyes |
| click it | nuzzles your hand |
| click it five times in a row | has had enough: turns its back for a few seconds |
| drag it | dangles from your hand, and lands where you let go |
| right-click → Throw a ball of yarn | bats it away twice, then catches it |
| click it while it sleeps | yawns |

Play never hides news: when a chat waits, or a run ends, the cat drops
everything and shows that. In the top bar, where it is small, there is no
dragging, no ball, and its eyes stay put.

## Which cat

A silver shaded one with its tongue out, to begin with. Right-click it →
**Another cat** goes on to a golden shaded, an orange tabby, a tuxedo, a
Siamese, and a grey and white one (0.1's cat, with a rounder face). It
remembers your choice.

## Good to know

- **Where it sits:** beside the composer. Drag it anywhere; it stays there.
  On a phone, or with no room beside the composer, it sits in the top bar.
- **Its menu:** right-click it, or press and hold.
- **Hide it:** Hide, in its menu. `/pet` brings it back.
- When your system asks for reduced motion it only changes its pose.
- It is only a script in the page: it takes no part in a run, and keeps
  nothing but its place, which cat it is and whether it is hidden, in this
  browser.
- Where the page can't keep its event stream open and polls instead, the cat
  knows only about the chat on screen.

## Install

In lovia web, **Settings → Extensions**, install it from the list or by its
PyPI name `lovia-pet`, then restart `lovia web`. It needs
lovia 1.3.2 or newer.

## Development

From the repository root, with lovia's web extra and pytest installed
(Playwright and Chromium for the browser tests, Node for `test_logic.py`; each
is skipped without them):

```
pytest pet
PET_SHOTS=/tmp/shots pytest pet/tests/test_page.py   # with screenshots
```
