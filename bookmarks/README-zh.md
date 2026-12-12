# lovia-bookmarks

给 [lovia web](https://github.com/cymoo/lovia) 用的收藏：把一条消息存下来，
以后从一个页面回到它。[English](README.md)

在对话里把鼠标移到任意一条消息上（你的或助手的），点复制旁边的书签图标。收藏后
图标保持填充；再点一次取消。侧栏的**收藏**页按时间倒序列出所有收藏，点一行就打开
那个对话并定位到那条消息，消息会闪一下。

## 安装

在 lovia web 的**设置 → 扩展**里，从这里安装：

```
https://github.com/cymoo/lovia-extensions/tree/main/bookmarks
```

然后重启 `lovia web`。需要 lovia 0.9.454 或更新。

## 收藏页

- 每行显示消息开头、所在对话、是谁说的，以及收藏时间。
- 铅笔图标加一句备注（Enter 保存，Esc 取消）。垃圾桶移除收藏，随后的提示里可以
  **撤销**。
- 对话被删了，收藏还在，标为**对话已删除**。消息已经不在对话里（改了前面的消息，
  或者重新生成了回答），标为**消息已不在对话里**，点开会打开那个对话的末尾。

回复完成后才能收藏。收藏一条回复，打开时定位到回复的开头。

## 你的数据

都存在运行 `lovia web` 的那台机器上的一个文件里：
`~/.lovia/extensions/bookmarks/data/bookmarks.json`。只存每条消息的位置和一小段
摘录，不存整条消息。更新扩展会保留它，移除扩展会删掉它。不会发到任何地方。

## 开发

```bash
pytest bookmarks          # 在仓库根目录运行；BOOKMARKS_SHOTS=<dir> 会保存截图
```

浏览器测试需要 Playwright 的 Chromium，没有时会跳过。
