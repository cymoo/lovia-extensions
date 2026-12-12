# lovia-telegram

在 Telegram 里和 [lovia web](https://github.com/cymoo/lovia) 的助手聊天。

[English](README.md)

- 回答边写边出现在同一条消息里。
- 需要你同意的操作以卡片出现，带「同意」「拒绝」按钮。没人点的卡片一直等着，重启后仍然有效。
- 图片、文件、相册、语音都能发给助手。
- 助手知道这是 Telegram 对话：回答尽量短、用列表不用表格，要给你文件时直接发文件（`send_telegram_file`），不把内容贴出来。在页面上开的对话没有这段说明，也没有这个工具。

桥接用长轮询收 Telegram 消息，不需要公网地址，也不需要 webhook。

## 安装

1. 在 Telegram 里找 [@BotFather](https://t.me/BotFather)，发 `/newbot`，起名字和用户名。它会给你一个 token，形如 `123456789:AA…`。
2. 在 lovia web 里打开「设置 → 扩展」，安装下面任一个：
   - `https://github.com/cymoo/lovia-extensions/tree/main/telegram`
   - `lovia-telegram`

   按提示重启 `lovia web`。
3. 在侧栏打开「Telegram」，粘贴 token，点「连接」。
4. 页面上会出现一条消息，形如 `/pair 482913`。把它发给你的机器人。第一个发来的 Telegram 用户成为主人，页面随之变成「已连接」。

想换机器人或停用，在同一页点「断开」。改动立即生效，不用重启。

## 在 Telegram 里

| 发送 | 结果 |
| --- | --- |
| 文字 | 交给助手。回答还没结束时，文字会插进正在进行的回答里。 |
| `/new` | 在 lovia 里开新对话，沿用上一个对话的权限模式和目录。 |
| `/stop` | 停止当前回答。 |
| `/help` | 列出这些指令。 |
| 图片、文件、相册 | 连同说明文字作为一条消息发出，文件作为附件。 |
| 语音 | lovia 能转文字时转成文字（见「限制」），否则作为文件附上。 |

助手提问（`ask_human`）时，点一个选项，或直接回复。你的下一条消息就是回答。

每个 Telegram 对话对应一个 lovia 对话，页面上的「在 lovia 里打开对话」可以直接打开它。第一个对话使用服务器的默认权限模式；在页面上改过之后，`/new` 会沿用。

## 隐私

- 只服务配对的主人。其他人的消息、群里的消息一律忽略，不回复。
- 有人连续发错五次配对码，配对码会换掉。
- token 存在 `~/.lovia/extensions/telegram/data/account.json`，只有你能读（权限 0600），不会写进日志。请求走 lovia 其他请求同样的代理和证书设置。

## 限制

- 只支持私聊，一个机器人只有一个主人。
- 收文件最大 20 MB，这是 Telegram 给机器人的上限。发文件最大 50 MB，图片最大 10 MB（更大的作为文件发）。
- 语音转文字需要同时满足两点：lovia web 开了语音输入（`/api/info` 的 `features.transcription`），并且 PATH 里有 `ffmpeg`。缺一项时，语音作为 `voice.ogg` 附上。lovia 默认的上传类型里没有音频，要收语音文件，需在 `LOVIA_UPLOAD_ALLOWED_EXT` 里加上 `ogg`。
- 不支持贴纸、位置、投票等消息。
- 同一个机器人同时只能有一个程序收消息。另有程序在收时，页面会提示。机器人设过 webhook 的，会被删掉。
- 为了不超出 Telegram 的频率限制，流式回答大约每秒编辑一次。
- 需要 lovia 0.9.445 或更新。lovia web 的扩展仍是 beta。

## 开发

```bash
pytest telegram            # 在仓库根目录运行
uvx ruff check telegram && uvx ruff format telegram
TELEGRAM_SHOTS=/tmp/shots pytest telegram/tests/test_page.py   # 页面截图
```

测试跑的是真实的 `lovia web`，模型是脚本化的，Bot API 是假的，不需要网络。页面测试需要 Playwright 和 Chromium，没有就跳过。
