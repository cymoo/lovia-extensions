# lovia-notify

给 [lovia web](https://github.com/cymoo/lovia) 用的手机通知：回答好了、运行出错、
助手等你同意或回答时，推送到手机。不用配聊天机器人。[English](README.md)

## 安装

在 lovia web 的**设置 → 扩展**里，从这里安装：

```
https://github.com/cymoo/lovia-extensions/tree/main/notify
```

然后重启 `lovia web`。需要 lovia 0.9.468 或更新。设置在**设置 → 扩展 → 打开**。

## 选一个渠道

打开一个或几个，填好，点**发条测试**，再点**保存**。

| 渠道 | 手机上装什么 | 要填什么 |
| --- | --- | --- |
| **ntfy** | [ntfy](https://ntfy.sh)：Android（Google Play、F-Droid）或 iOS（App Store） | 主题：页面会生成一个难猜的，在 App 里订阅它。服务器默认 `https://ntfy.sh`，自建的填自己的；访问令牌只有服务器要求时才填 |
| **Bark** | [Bark](https://github.com/Finb/Bark)：iPhone（App Store） | 设备 Key：App 里示例地址中 `api.day.app/` 后面那段。服务器默认 `https://api.day.app`，自建的填自己的 |
| **Webhook** | 不用装：你自己的服务来收 | 一个地址。它收到 JSON POST：`{"event", "title", "body", "chat_id", "url"}` |

在 ntfy.sh 上，知道主题的人都能收到它的消息：用页面生成的主题，或者自建服务器
加访问令牌。

Webhook 管其余所有渠道（Server酱、PushPlus、飞书 / 钉钉 / 企业微信群机器人、
Home Assistant）：在前面放一个你自己的小转发，把 JSON 转成那边要的格式。`event`
是 `finished`、`failed`、`waiting` 或 `test`；没填 lovia 地址时 `url` 是 `null`。

## 会收到什么

- **回答好了**：对话标题，加回答的第一行。
- **运行出错**：对话标题，加出错原因。
- **助手在等你**：对话标题，加等你同意的工具（`等你同意：shell · git push`），
  或者它问的问题。后台任务要你同意时，记在发起它的那个对话名下。

每一种都能单独关掉。**跳过很快结束的**（默认 30 秒）让很快就答完的不响：那时
你多半就在屏幕前。要你同意时，从这次运行开始算等满这么久，还没人回应才推送。

后台任务（子代理）做完不推送：它的结果会交回发起它的对话，你收到的是那个对话的
回答。你自己停掉的运行也不推送。

**lovia 地址**（可不填）：手机能访问 lovia 的地址，比如局域网里的
`http://192.168.1.5:5683`，或内网穿透的地址。填了，点通知就打开那个对话；不填，
通知不带链接。lovia 自己加的字（「已完成」「等你同意：…」）用你上次保存时页面的
语言。

## 你的数据

设置是 `lovia web` 所在机器上的一个文件：
`~/.lovia/extensions/notify/data/settings.json`，只有你的用户能读。页面上，已保存
的令牌、Key 和 webhook 地址只显示提示（`••••3f9a`、`https://example.com/…`），
输入新的即可替换。更新扩展会保留它，删除扩展会一并删除。

一条通知会把对话标题和一行内容发给你选的服务，除此之外什么都不出这台机器。

## 局限

- 通知由 lovia 自己的服务器发出：`lovia web` 没在运行时不会发，期间结束的运行
  之后也不会补发。
- 你正看着那个对话时也会推送：lovia 不告诉扩展页面是否开着。靠**跳过很快结束的**
  挡住。
- 发送失败不重试。页面上那个渠道的卡片会显示最近一次失败和原因。

## 开发

```bash
pip install -e notify pytest pytest-asyncio playwright   # 配 lovia[web] 0.9.468+
pytest notify                                             # NOTIFY_SHOTS=<dir> 保留截图
```

测试跑一个真的 `lovia web`，模型是脚本，ntfy、Bark 和 webhook 是本机回环上的假
服务器，不连外网。浏览器测试需要 Playwright 的 Chromium，没有时跳过。
