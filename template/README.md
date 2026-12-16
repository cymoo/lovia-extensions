# Starting an extension

[中文](README-zh.md)

lovia writes a new extension's project itself, in the environment
`lovia[web]` is installed in:

```bash
lovia web init-extension notes          # writes notes/; the id is its name
```

It is a project of its own: a tool, a route and a page, a test on a real
`lovia web` with a scripted model, and its `host` extra naming the lovia it
was made with. See
[Writing an extension](https://cymoo.github.io/lovia/web-writing-extensions/).

To add one to this repository, write it into `<id>/`, then follow
[Writing one](../README.md#writing-one).
