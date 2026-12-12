# lovia-bookmarks

Bookmarks for [lovia web](https://github.com/cymoo/lovia): save a message,
come back to it later from one page. [中文](README-zh.md)

Hover any message in a chat, yours or the assistant's, and click the bookmark
beside copy. The button stays filled while the message is saved; click it
again to unsave. The **Bookmarks** page in the sidebar lists everything saved,
newest first. Click a row to open its chat at that message, which flashes
briefly.

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/bookmarks
```

then restart `lovia web`. It needs lovia 0.9.450 or newer.

## The page

- Each row shows the start of the message, the chat it is in, whose message
  it is, and when you saved it.
- The pencil adds a short note (Enter saves, Esc cancels). The bin removes
  the bookmark; the notice that follows has an **Undo**.
- A bookmark whose chat was deleted stays, marked **Chat deleted**. One whose
  message is no longer in the chat (you edited an earlier message, or
  regenerated the answer) is marked **No longer in the chat** and opens the
  chat at its end.

A message can be saved once its reply has finished. Saving a reply lands you
at its start.

## Your data

Everything is kept in one file on the machine `lovia web` runs on:
`~/.lovia/extensions/bookmarks/data/bookmarks.json`. It holds each message's
place and a short excerpt, not the whole message. Updating the extension keeps
it, and removing the extension deletes it. Nothing is sent anywhere.

## Development

```bash
pytest bookmarks          # from the repository root; BOOKMARKS_SHOTS=<dir> keeps screenshots
```

The browser tests need Playwright's Chromium and are skipped without it.
