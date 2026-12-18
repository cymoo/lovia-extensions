# lovia-inspector

A run inspector for [lovia web](https://github.com/cymoo/lovia): what each
model call was sent, what changed since the call before, and what it cost.
For when an answer went wrong, a run got expensive, or the cache stopped
hitting, and you want to see why. [中文](README-zh.md)

Hover a message in a chat and click the inspect icon next to copy, or open
**Run inspector** under **More** in the sidebar for the chat on screen.

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/inspector
```

then restart `lovia web`. It needs lovia 1.2.0 or newer. Runs from before it
was installed are not in the record.

## The page

On the left, the chat's model calls under the message that started them. Each
has a bar: how full the model's window was, the darker part read from the
provider's cache. A dot marks a call worth a look: a cache miss, an answer cut
at the token limit, a retry, a request over the window, a failure. Between the
calls are the things lovia decided: a compaction, a tool call you approved or
denied, a message it turned away. The arrow keys move between calls.

On the right, the call you picked:

- **Its numbers**: input tokens and how much of them came from the cache,
  output tokens, how full the window was, how long it took, and any retries.
- **What it sent, against the call before**: the system prompt and the tools
  (changed or not, and which tools came or went), then the entries. Those the
  last call also sent fold into one line; new ones are marked `+`, a summary
  that took the place of older entries `~`, and what was added for this one
  request only (a reminder, say) `*`. Click any entry to read it in full.
- **Why the cache missed**, when it did: where the request first differs from
  the last one, and what changed there (a compaction, the tools, the system
  prompt, the model, or a long pause).
- **What the model returned**: how much text, how many tool calls, and how the
  answer ended. **Show in chat** goes to it.

A background task is a chat of its own, with its own record: open it from the
task's chat.

The page shows a run in progress as of when you opened it, and refreshes when
a run starts or ends.

## What it keeps

Every model call's request is recorded as lovia sent it: the entries, the tool
list, the token counts. That is everything your chats contain, tool results
included, so treat the file like the chats themselves.

- **Where**: one file on the machine `lovia web` runs on,
  `~/.lovia/extensions/inspector/data/inspector.db`. Nothing is sent anywhere.
- **How much**: an entry is stored once however many calls sent it, so a long
  run adds little beyond what is new in it. Images and files are kept as
  their size, not their content, and an entry over 256 KB keeps its beginning
  and end.
- **How long**: 7 days, and never more than 200 MB: past that, the oldest runs
  go first. An entry no longer kept reads "No longer kept".
- **With the chat**: deleting a chat deletes its record, and editing an
  earlier message drops the calls that were cut.

The **⋯** menu on the page shows how much is in use, **pauses recording**
(runs while paused leave nothing) and **clears this chat's record**. Updating
the extension keeps the file; removing the extension deletes it.

Recording does not slow a run: a call's request is handed to a background
thread, which writes it.

## Development

```bash
pytest inspector          # from the repository root; INSPECTOR_SHOTS=<dir> keeps screenshots
```

The browser tests need Playwright's Chromium and are skipped without it.
