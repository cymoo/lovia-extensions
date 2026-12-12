# lovia-themes

Colour themes for [lovia web](https://github.com/cymoo/lovia): three whole
palettes, each with a light and a dark version that follow lovia's own
light/dark setting. [中文](README-zh.md)

| Palette | For |
| --- | --- |
| **Folio** | Warm paper and brown ink, for long reading. Low glare by day and by lamp |
| **Tide** | Deep sea-blue, calm for late nights; a cool morning fog by day |
| **Contrast** | Black on white, firm edges: every text tier at WCAG AAA |

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/themes
```

then restart `lovia web`. It needs lovia 0.9.456 or newer.

## Use

Open **Settings → Appearance**: the **Palette** row shows each palette as a
small window in its light and dark colours; click one and the whole page
switches. **Default** goes back to lovia's own look.

- The choice is kept in this browser, as Appearance's other looks are.
- A palette sets every colour, so Appearance's accent and background are off
  while one is picked. Text size, message font and chat width still apply.
- Code in messages takes the palette's own syntax colours.

## Limits

- The lovia logo keeps its own colours, and a chat exported as HTML has
  lovia's.

## Development

```bash
pytest themes            # THEMES_SHOTS=<dir> keeps a screenshot per palette
```

The browser tests need Playwright's Chromium and are skipped without it. They
check that every text tier on a real chat (answer, table, code, links, the
bubble, tool cards, the approval card, the sidebar) reads at WCAG AA, and at
AAA in Contrast.
