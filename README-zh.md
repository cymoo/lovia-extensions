# lovia-extensions

[English](README.md)

[lovia web](https://github.com/cymoo/lovia) 的官方扩展。扩展是一个 Python 包，
可以加页面、给助手加工具，或者接入一个聊天应用。

扩展以 lovia 自身的身份运行，lovia 能碰到的它都能碰到：只装你信任的。

## 目录

| 扩展 | 做什么 | 安装 |
| --- | --- | --- |
| [weixin](weixin/README-zh.md) | 在微信里和助手聊天（ClawBot / iLink）：收文字、语音、图片、文件；发回答、审批、文件 | `lovia-weixin` |
| [snake](snake/README-zh.md) | 等助手干活时玩的贪吃蛇；一轮跑完会暂停并提醒你。移植自 Pi 的示例 | `lovia-snake` |
| [todos](todos/README-zh.md) | 一页看全你在各个对话里说过要做的事：助手边聊边记；可勾掉、改、手动加，点一下回到说这话的地方 | `lovia-todos` |
| [telegram](telegram/README-zh.md) | 用你自己的机器人在 Telegram 里和助手聊天：流式回答、审批按钮，图片、文件、语音双向收发 | `lovia-telegram` |
| [bookmarks](bookmarks/README-zh.md) | 收藏任意一条消息，你的或助手的；一页列出全部，点一下回到那条消息 | `lovia-bookmarks` |
| [themes](themes/README-zh.md) | 三套完整配色，浅色深色各一版：书页（暖纸）、潮汐（深海蓝）、高对比（AAA 级文字）；在设置 → 外观里挑选 | `lovia-themes` |
| [usage](usage/README-zh.md) | 助手用了多少 token：按天、按模型、按对话，按你填的价格算费用 | `lovia-usage` |
| [notify](notify/README-zh.md) | 回答好了、运行出错、助手在等你时推送到手机，经 ntfy、Bark 或 Webhook | `lovia-notify` |
| [inspector](inspector/README-zh.md) | 每次模型调用发出了什么、和上一次相比变了什么、缓存为什么没命中；只存在本机，保留 7 天。需要 lovia 1.3.0 | `lovia-inspector` |
| [pet](pet/README-zh.md) | 页面上的一只小猫，告诉你各个对话的情况：有对话在等你时举爪，点它就到要处理的卡片。需要 lovia 1.3.2 | `lovia-pet` |

**安装：** 在 `lovia web`（0.9.475 及以后）里打开 设置 → 扩展，还没装的都列在
**官方扩展**下面，点**安装**就从 PyPI 装好，然后重启 `lovia web`。更早的 lovia
改填它的包名，例如 `lovia-weixin`。

自己写代码、用 lovia 的 `default_app()` 提供服务的应用也能加载它们，三行代码，读同一个
home（lovia 0.9.486 及以后）：见[在自己的应用里](https://cymoo.github.io/lovia/zh/web-writing-extensions/#在自己的应用里)。
那里装好之后要自己重启服务。

这个列表就是 [`catalog.json`](catalog.json)，lovia 从本仓库的 `main` 读取：扩展写进
这个文件就会出现在列表里，lovia 不用为此发版。

## 结构

```
<id>/                  每个扩展一个目录；id 就是它 entry point 的名字
  pyproject.toml       发行名 `lovia-<id>`，entry point 在 `lovia.web.extensions` 组
  src/lovia_<id>/      包本身（以及 static/ 里的页面脚本）
  tests/
template/              怎样新建一个：`lovia web init-extension`
catalog.json           设置 → 扩展里列出的官方扩展：id、来源、中英文的名称、简介和 README 链接
conftest.py            共用的测试 fixture：一个真的 `lovia web` 加脚本化的模型
pyproject.toml         整个仓库的 pytest 和 ruff 配置
```

## 写一个

完整说明见 lovia 的[编写扩展](https://cymoo.github.io/lovia/zh/web-writing-extensions/)。
用 `lovia web init-extension <id>` 生成，然后在本仓库里：
删掉它的 `[tool.pytest.ini_options]` 和 `[tool.ruff…]` 表（仓库的 `pyproject.toml` 里已有），
把它的包加进那里的 `known-first-party`，再加上 `license = "MIT"`。要紧的几条：

- **不要把 `lovia`、`httpx`、`pydantic`、`fastapi` 列为依赖。** lovia 用
  `pip install --target` 装扩展，列了就会在旁边多装一份。只列 lovia 没有的。
- **在 `host` extra 里写明需要的 lovia**，只写一条：`host = ["lovia[web]>=X.Y.Z"]`，
  两份 README 里的「需要 lovia X.Y.Z 或更新」写同一个版本；每个扩展都有一个用 `host`
  fixture 核对三处一致的测试，照抄一个即可。
  安装时不会请求这个 extra；lovia 0.9.495 及以后在安装和导入扩展之前检查它，更早的
  lovia 不认识它。
- 数据都放在 `ctx.data`。通过 `ctx.api`（lovia 的 HTTP API）和 `window.lovia`
  （页面）使用 lovia，不要碰它的内部。页面里调接口用 `lovia.fetch`：它会加上
  lovia 所在的路径前缀，并把 `401` 交给页面的登录处理；直接用 `fetch` 两样都没有。
- 页面用 lovia 的 `--lv-…` 变量，这样明暗主题都跟得上；按钮、输入框和开关用它的
  [表单控件](https://github.com/cymoo/lovia/blob/main/docs/zh/web-extensions.md#表单控件)
  （`lv-btn`、`lv-input`、`lv-switch`）。
- 如果要有人设置过它才能用，就用
  [`Extension(needs_setup=)`](https://cymoo.github.io/lovia/zh/web-writing-extensions/#extension)
  说明：设置 → 扩展里会显示**需要设置**，并带人到它的页面。只用于需要人动手的情况，
  会自己恢复的中断不算。
- 把它加进 [`catalog.json`](catalog.json)，名称、一句话简介和 README 链接都要有中英文；
  CI 会拿这个文件和目录对照检查。简介要离开名称也能看懂：还不读 `name` 的 lovia 在它
  上面显示的是 id。

lovia 一侧的文档见
[扩展页面](https://github.com/cymoo/lovia/blob/main/docs/zh/web-extensions.md)。

## 开发

```bash
python -m venv .venv
.venv/bin/pip install "lovia[web] @ git+https://github.com/cymoo/lovia@main" pytest pytest-asyncio
.venv/bin/pip install -e weixin        # 你要改的那个：装上它自己的依赖
.venv/bin/python -m pytest weixin      # 在仓库根目录，一次跑一个扩展
uvx ruff check . && uvx ruff format --check .
```

测试是确定性的，不联网：`conftest.py` 起一个真的 `lovia web`，带上扩展和脚本化的模型。
没有 Playwright 和 Chromium 时浏览器测试会跳过。

CI 只跑改动涉及的扩展的测试（改了共用文件就全跑），对着 lovia 的 `main`。

## 发布

改扩展 `pyproject.toml` 里的 `version`（和它的 `__version__`），合并，
然后给合并提交打标签 `<id>-v<version>`：

```bash
git tag weixin-v0.1.0 && git push origin weixin-v0.1.0
```

`.github/workflows/release.yml` 会核对标签和版本号，构建那个目录，用
[trusted publishing](https://docs.pypi.org/trusted-publishers/) 发布到 PyPI。

**新扩展第一次发布前，要由维护者在 PyPI 上配置：** 为项目 `lovia-<id>` 添加
pending trusted publisher：owner `cymoo`，仓库 `lovia-extensions`，workflow
`release.yml`，environment `pypi`（本仓库已有 `pypi` 环境），再推它的标签。
配好之前，发布任务会在上传那一步失败，不会传上去任何东西。同一套配置 PyPI
只允许一个 pending publisher，而每个扩展的配置都一样，所以要等上一个发布成功
再加下一个。以后再发版，PyPI 上什么都不用做。

## 许可

MIT
