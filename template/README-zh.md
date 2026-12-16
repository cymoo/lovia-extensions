# 新建一个扩展

[English](README.md)

新扩展的项目由 lovia 自己生成，在装着 `lovia[web]` 的环境里运行：

```bash
lovia web init-extension notes          # 写到 notes/，id 就是目录名
```

它是一个独立的项目：一个工具、一个路由和一个页面，一个在真实 `lovia web` 上用脚本模型运行的测试，
以及在 `host` extra 里写明的、生成它的那个 lovia 版本。见
[编写扩展](https://cymoo.github.io/lovia/zh/web-writing-extensions/)。

要加进本仓库，写到 `<id>/`，再照[写一个](../README-zh.md#写一个)做。
