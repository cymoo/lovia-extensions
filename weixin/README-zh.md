# lovia-weixin

[English](README.md)

把微信接到 [lovia web](https://github.com/cymoo/lovia)：在微信里和你的助手聊天。
用的是微信自带的 ClawBot 插件（iLink bot API），不需要公网地址，也不经过第三方中转。
**状态：beta，维护者尚未对着微信真实服务器跑过，见下文「未验证」。**

## 安装

需要 lovia 0.9.445 或更新。在 `lovia web` 里：设置 → 扩展 → 安装

```
lovia-weixin
```

（首次发布前可填 `https://github.com/cymoo/lovia-extensions/tree/main/weixin`），
然后重启 `lovia web`。

## 连接

1. 微信里：我 → 设置 → 插件，开启 ClawBot。
2. lovia 里：打开侧栏的**微信**，点**扫码连接**，用微信扫码。手机上显示数字就填进去。

只有扫码的那个微信能和助手对话，其他人的消息一律忽略。只支持私聊。

## 使用

可以发文字、语音（用微信自己的转写）、图片、文件、视频。助手的回答以纯文本发回。

| 发送 | 作用 |
| --- | --- |
| `/new` | 开新对话，沿用上一个对话的权限模式和目录 |
| `/stop` | 停止回答 |
| `/help` | 列出这些命令 |

- 助手需要你同意时会说明要做什么：回复 `1` 同意，`2` 拒绝。其他内容按普通消息处理。
- 助手工作时发来的消息会立刻送达。
- 助手知道这是微信对话：回答尽量短、不用表格，要给你文件时直接发文件
  （`send_weixin_file`），不把内容贴出来。在页面上开的对话没有这段说明，也没有这个工具。
- 这个对话就是一个普通的 lovia 对话，可以在页面上打开看全文。
- lovia 自己在这个对话里发起的运行（比如定时任务）也会回到微信。

## 保存了什么

都在扩展自己的目录 `~/.lovia/extensions/weixin/data/` 里：`account.json`
（bot 的 token，权限 0600）和 `state.json`（轮询游标、哪个 lovia 对话是你的）。
**断开**会把两个都删掉。token 不会写进日志。

## 未验证

协议移植自腾讯的 [openclaw-weixin](https://github.com/Tencent/openclaw-weixin)（MIT），
只对着假服务器测过。靠推测或未确认的：上报的客户端版本（`3.0.0`）、4000 字的消息上限、
服务器如何处理 Markdown、群消息（忽略）。

## 开发

```bash
# 在仓库根目录
pytest weixin
WEIXIN_SHOTS=/tmp/shots pytest weixin/tests/test_page.py   # 需要 Playwright 和 Chromium
```
