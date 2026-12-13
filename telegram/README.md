# lovia-telegram

Chat with your [lovia web](https://github.com/cymoo/lovia) assistant from Telegram.

[中文](README-zh.md)

- Answers stream into one message as they are written.
- Approvals come as a card with **Approve** / **Deny** buttons. A card nobody
  answers keeps waiting, and it still works after a restart.
- Photos, files, albums and voice messages reach the assistant.
- The assistant knows the chat is on Telegram: it keeps answers short, uses
  lists rather than tables, and sends you a file from its workspace
  (`send_telegram_file`) rather than pasting it. Chats started on the page get
  neither the note nor the tool.

The bridge long-polls Telegram, so you need no public URL and no webhook.

## Setup

1. In Telegram, message [@BotFather](https://t.me/BotFather) and send `/newbot`.
   Pick a name and a username. It answers with a token such as
   `123456789:AA…`.
2. In lovia web, open **Settings → Extensions** and install one of:
   - `https://github.com/cymoo/lovia-extensions/tree/main/telegram`
   - `lovia-telegram`

   Restart `lovia web` when it says so.
3. In **Settings → Extensions**, click **Open** beside Telegram, paste the
   token and click **Connect**.
4. The page shows a code such as `/pair 482913`. Send that message to your
   bot. The first Telegram user who sends it becomes the bot's owner, and the
   page turns to **Connected**.

To use another bot, or to stop, click **Disconnect** on the same page. A
change applies at once, with no restart.

## In Telegram

| Send | What happens |
| --- | --- |
| Any text | It goes to the assistant. If an answer is still running, the text steers it. |
| `/new` | Starts a new chat in lovia, in the same permission mode as the last one. |
| `/stop` | Stops the current answer. |
| `/help` | Lists the commands. |
| A photo, file or album | Sent with its caption as one message, with the files attached. |
| A voice message | Transcribed when lovia can transcribe it (see Limits). Otherwise it is attached as a file. |

When the assistant asks a question (`ask_human`), tap one of its options or
just reply. Your next message is the answer.

Each Telegram chat is one lovia chat, and the **Open the chat in lovia** link
on the page goes to it. The first chat runs in the server's default permission
mode; change it on the page, and `/new` keeps it. New chats work in the folder
picked under **Folder** on the extension's page (lovia's default until you pick
one); a chat keeps the folder it started in.

## Privacy

- Only the paired owner is served. Messages from anyone else, and from groups,
  are ignored without a reply.
- If someone sends five wrong pairing codes, the code is replaced.
- The token is kept in `~/.lovia/extensions/telegram/data/account.json`, a
  file only you can read (mode 0600). It is never logged. Requests go through
  the proxy and certificate settings lovia uses for everything else.

## Limits

- Private chats only, and one owner per bot.
- Files coming in can be up to 20 MB, Telegram's limit for bots. Files going
  out can be up to 50 MB, and a photo up to 10 MB (a larger one is sent as a
  file).
- Voice messages are transcribed only when lovia web's voice input is on
  (`/api/info` reports `features.transcription`). Otherwise, or when
  transcription fails, the voice message is attached as `voice.ogg`.
- Stickers, locations, polls and similar messages are not supported.
- A bot answers one poller at a time. If another program polls the same bot,
  the page says so. If the bot has a webhook, it is removed.
- Answers stream by editing about once a second, to stay within Telegram's
  rate limits.
- Needs lovia 0.9.474 or newer. Extensions are in beta in lovia web.

## Development

```bash
pytest telegram            # from the repository root
uvx ruff check telegram && uvx ruff format telegram
TELEGRAM_SHOTS=/tmp/shots pytest telegram/tests/test_page.py   # page screenshots
```

The tests run a real `lovia web` with a scripted model against a fake Bot API.
They need no network. The page test needs Playwright and Chromium, and is
skipped without them.
