# lovia-todos

To-dos for [lovia web](https://github.com/cymoo/lovia): the things you said
you would do, from every chat, on one page. [中文](README-zh.md)

Say "remind me to call Wang tomorrow", "I need to renew my passport before
March", or "the report is due next week, help me outline it" in any chat. The
assistant notes it without asking and says so in one line. The **Todos** page
in the sidebar gathers these notes, so you can tick them off, edit them, and
jump back to the message each one came from.

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/todos
```

then restart `lovia web`. It needs lovia 0.9.450 or newer.

## How to-dos are captured

The extension gives the assistant two tools and a short instruction on when to
use them:

- `note_todo(text, due?, quote?)` adds a to-do. It records the chat, the
  message it came from (your latest), and its words: the quote the model
  gives, or else that message. A to-do much like one still open is not added twice; a date it
  lacked is filled in. Either way the model is also shown the other open
  to-dos that share its words, so "the dentist is booked" both adds the visit and ticks off
  "book the dentist", even when that was said in another chat.
- `complete_todo(match)` ticks off an open one when you say it is done. It
  matches by the to-do's words or its id, and when several could be meant it
  asks the model which.

Two costs come with this:

- **Every chat's prompt carries a short fixed instruction** (a few lines,
  the same each time, so the provider's prompt cache still holds).
- **Recall depends on the model.** It notes what it recognises as something
  you intend to do. Strong models catch implied ones too; weaker ones miss
  some. Anything missed, you add on the page.

Only your own chats get the tools. A background task the assistant hands
off, a fresh one or a fork of the chat, takes its instructions from the
assistant, not from you, so it notes nothing.

## The page

- Open to-dos are grouped by date: **Today** (overdue ones included, marked),
  **Next 7 days**, **Later**, and **No date**. Done ones fold away under
  **Done**, which lists the newest 50 and counts the rest.
- Each row shows the to-do, its date, the chat it came from with your words,
  and how long ago. Click a row to open that chat at the message it came
  from, which flashes briefly.
- Add one in the box at the top: type, pick a date if you like, press Enter.
  Edit with the pencil (Enter saves, Esc cancels). Delete asks nothing; the
  notice that follows has an **Undo**.
- Keyboard: the add box has focus when the page opens. Tab moves through the
  rows, Space ticks one, and Enter opens its chat.
- The page refreshes when a run finishes, so a to-do just noted shows at
  once.

In a chat, the assistant's calls show as one line, such as "Noted to-do: Call
Wang · Dec 12". Open the line for a link to the page.

## Your data

Everything is kept in one file on the machine `lovia web` runs on:
`~/.lovia/extensions/todos/data/todos.json`. Updating the extension keeps it,
and removing the extension deletes it. Nothing is sent anywhere. The titles
of the chats are read from your own lovia server.

## Limits

- A to-do noted before version 0.1.6 does not know its message, so the page
  looks for your words among the messages on screen and rings them. A
  paraphrased quote, or a message too far back to be loaded, leaves you at
  the chat.
- A message that is gone (you edited and resent an earlier one) opens the
  chat at its end.
- A deleted chat leaves its to-dos behind, marked "Chat deleted".

## Development

```bash
pip install -e todos pytest pytest-asyncio playwright   # beside lovia[web] 0.9.450+
pytest todos                                             # TODOS_SHOTS=<dir> keeps screenshots
```

The browser tests need Playwright's Chromium and are skipped without it.
