# lovia-notify

Phone notifications for [lovia web](https://github.com/cymoo/lovia): a push
when a reply is ready, a run failed, or the assistant waits for your approval
or answer. No chat bot to set up. [中文](README-zh.md)

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/notify
```

then restart `lovia web`. It needs lovia 0.9.478 or newer. Its settings are
under **More → Notifications** in the sidebar.

## Pick a channel

Turn on one or more, fill them in, press **Send test**, then **Save**.

| Channel | Phone app to install | What to fill in |
| --- | --- | --- |
| **ntfy** | [ntfy](https://ntfy.sh) for Android (Google Play, F-Droid) or iOS (App Store) | A topic: the page makes up a hard-to-guess one; subscribe to it in the app. The server is `https://ntfy.sh` unless you run your own; an access token only if your server asks for one |
| **Bark** | [Bark](https://github.com/Finb/Bark) for iPhone (App Store) | The device key: the part after `api.day.app/` in the example URL the app shows. The server is `https://api.day.app` unless you run your own |
| **Webhook** | None: your own service receives it | A URL. It gets a JSON POST: `{"event", "title", "body", "chat_id", "url"}` |

On ntfy.sh anyone who knows the topic can read its messages: keep the one the
page makes up, or use your own server with an access token.

The webhook is for everything else (Server酱, PushPlus, a Feishu, DingTalk or
WeCom group bot, Home Assistant): put a small relay of your own in front that
turns the JSON into what that service takes. `event` is `finished`,
`failed`, `waiting` or `test`; `url` is `null` without a lovia address.

## What you get

- **A reply is ready**: the chat's title, and the first line of the answer.
- **A run failed**: the chat's title, and why.
- **The assistant waits for you**: the chat's title, and the tool waiting for
  approval (`Approve shell · git push?`) or the question it asks. A background
  task's approval comes under the chat that started it.

Each one can be turned off. **Skip quick runs** (30 seconds unless you change
it) keeps quick answers quiet: you were probably watching. An approval waits
that long from the start of its run, then buzzes if nobody answered.

A background task (a subagent) sends nothing when it finishes: its report
reaches the chat that started it, and that chat's answer is what you hear
about. A run you stopped sends nothing.

**lovia address** (optional): where your phone reaches lovia, such as
`http://192.168.1.5:5683` on your LAN or a tunnel address. With it, tapping a
notification opens the chat. Leave it empty for notifications without a link.
The words lovia adds ("Done", "Approve …?") are in the page's language when
you last saved.

## Your data

The settings are one file on the machine `lovia web` runs on:
`~/.lovia/extensions/notify/data/settings.json`, readable by your user only.
The page shows a saved token, key or webhook URL only as a hint (`••••3f9a`,
`https://example.com/…`); type a new one to replace it. Updating the
extension keeps the file; removing the extension deletes it.

A notification sends the chat's title and one line of it to the service you
picked. Nothing else leaves the machine.

## Limits

- Notices come from lovia's own server, so they stop while `lovia web` is
  down, and a run that ended meanwhile is not told about afterwards.
- A notice goes out even while you are looking at the chat: lovia does not
  tell an extension whether a page is open. **Skip quick runs** is the guard.
- A failed send is not retried. The card on the page shows the last one that
  failed, and why.

## Development

```bash
pip install -e notify pytest pytest-asyncio playwright   # beside lovia[web] 0.9.478+
pytest notify                                             # NOTIFY_SHOTS=<dir> keeps screenshots
```

The tests run a real `lovia web` with a scripted model and a fake ntfy, Bark
and webhook server on loopback; nothing reaches the network. The browser
tests need Playwright's Chromium and are skipped without it.
