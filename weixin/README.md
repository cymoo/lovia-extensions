# lovia-weixin

[中文](README-zh.md)

WeChat for [lovia web](https://github.com/cymoo/lovia): talk to your assistant
from a WeChat chat. It uses WeChat's own ClawBot plugin (the iLink bot API):
no public address, no third-party relay. That API is WeChat's and may change
without notice; see [Not verified](#not-verified).

## Install

Needs lovia 0.9.478 or newer. In `lovia web`: Settings → Extensions → install

```
lovia-weixin
```

(or `https://github.com/cymoo/lovia-extensions/tree/main/weixin` before the
first release), then restart `lovia web`.

## Connect

1. In WeChat: Me → Settings → Plugins, turn on ClawBot.
2. In lovia: open **More → WeChat** in the sidebar,
   press **Scan to connect**, and scan the code with WeChat. If the phone shows a number, type it in.

Only the WeChat account that scanned can talk to the assistant; messages from
anyone else are ignored. Private chats only.

## Use

Send text, voice (WeChat's own transcript is used), images, files or video.
The assistant's answer comes back as plain text.

| Send | Does |
| --- | --- |
| `/new` | Starts a new chat, in the same permission mode as the last one |
| `/stop` | Stops the answer |
| `/help` | Lists these |

New chats work in the folder picked under **Folder** on the page (lovia's
default until you pick one); a chat keeps the folder it started in.

- When the assistant needs your approval it says what for: reply `1` to
  allow, `2` to refuse. Anything else is an ordinary message.
- When it asks you a question, reply with your answer, or with the number of
  one of the choices it lists.
- A request still waiting for your reply survives a restart of lovia web.
- A message sent while the assistant is working reaches it at once.
- The assistant knows the chat is on WeChat: it keeps answers short, without
  tables, and sends you a file from its workspace (`send_weixin_file`) rather
  than pasting it. Chats started on the page get neither the note nor the tool.
- The chat is an ordinary lovia chat: open it on the page to read it in full.
- Runs lovia starts in that chat by itself (a schedule, say) answer in WeChat
  too.

## What it keeps

Everything is in the extension's own directory,
`~/.lovia/extensions/weixin/data/`: `account.json` (the bot's token; mode
0600), `state.json` (the polling cursor) and `bridge.json` (which lovia chat
is yours, and the requests still waiting for your reply). **Disconnect**
deletes the first two and empties the third. Tokens are never logged.

## Not verified

The protocol is ported from Tencent's
[openclaw-weixin](https://github.com/Tencent/openclaw-weixin) (MIT); the
maintainers have used it against WeChat's servers. Still guessed rather than
confirmed: the client version sent (`3.0.0`), the 4000-character message
limit, how the server treats Markdown, and group messages (ignored).

## Develop

```bash
# from the repository root
pytest weixin
WEIXIN_SHOTS=/tmp/shots pytest weixin/tests/test_page.py   # needs Playwright + Chromium
```
