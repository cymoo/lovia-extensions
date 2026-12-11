# 贪吃蛇

[English](README.md)

给 **lovia web** 用的贪吃蛇，等助手干活时玩一局。它会在侧边栏加一个**贪吃蛇**页面。

- 方向键或 WASD 转向，空格暂停，Enter 或 R 再来一局。手机上滑动转向、轻点暂停。
- 一次运行结束时，游戏会暂停并提示；点**打开对话**就能过去看。
- 离开页面或切换标签页也会暂停，回来接着玩。
- 最高分保存在当前浏览器里。

## 安装

在 lovia web 的**设置 → 扩展**里，从下面的地址安装：

```
https://github.com/cymoo/lovia-extensions/tree/main/snake
```

或者填 PyPI 名 `lovia-snake`，然后重启 `lovia web`。需要 lovia 0.9.443 或更新的版本。

## 致谢

移植自 [Pi](https://github.com/earendil-works/pi) 的 [Snake 示例扩展](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/examples/extensions/snake.ts)，MIT 许可，见 [NOTICE](NOTICE)。

## 开发

在仓库根目录，装好 lovia 的 web 扩展依赖和 pytest（浏览器测试还要 Playwright 和 Chromium，没有就跳过）：

```
pytest snake
SNAKE_SHOTS=/tmp/shots pytest snake/tests/test_view.py   # 顺带截图
```
