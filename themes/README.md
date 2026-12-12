# lovia-themes

Colour themes for [lovia web](https://github.com/cymoo/lovia): three whole
palettes, each with a light and a dark version that follow lovia's own
light/dark setting. [中文](README-zh.md)

| Theme | For |
| --- | --- |
| **Folio** | Warm paper and brown ink, for long reading. Low glare by day and by lamp |
| **Tide** | Deep sea-blue, calm for late nights; a cool morning fog by day |
| **Contrast** | Black on white, firm edges: every text tier at WCAG AAA |

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/themes
```

then restart `lovia web`. It needs lovia 0.9.446 or newer.

## Use

Type `/theme` in the message box. The page shows each theme as a small chat in
its light and dark colours; click one and the whole page switches. **lovia**
goes back to lovia's own look.

- The choice is kept in this browser, as Settings → Appearance's are.
- A theme sets every colour, so Appearance's accent and background tone have
  no effect while one is on. Text size, message font and chat width still
  apply.
- Code in messages takes the theme's own syntax colours.

## Limits

- On a slow connection lovia's own colours can show for a moment before the
  theme loads: lovia applies its own looks before the page paints, an
  extension only once its script runs.
- Charts already on screen keep the colours they were drawn with until the
  chat is opened again.
- The lovia logo and the theme thumbnails in Settings → Appearance keep their
  own colours, and a chat exported as HTML has lovia's.

## Development

```bash
pytest themes            # THEMES_SHOTS=<dir> keeps a screenshot per theme
```

The browser tests need Playwright's Chromium and are skipped without it. They
check that every text tier on a real chat (answer, table, code, links, the
bubble, tool cards, the approval card, the sidebar) reads at WCAG AA, and at
AAA in Contrast.
