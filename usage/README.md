# lovia-usage

Token usage for [lovia web](https://github.com/cymoo/lovia): how many tokens
the assistant used, by day, by model and by chat, and what that cost at the
prices you enter. [中文](README-zh.md)

## Install

In lovia web, **Settings → Extensions**, install from

```
https://github.com/cymoo/lovia-extensions/tree/main/usage
```

then restart `lovia web`. It needs lovia 0.9.455 or newer.

## The page

**Usage** in the sidebar shows today, the last 7 or 30 days, or everything:

- **Totals**: tokens, input (and how much of it came from the provider's
  prompt cache, where the provider reports it), output, and cost.
- **A chart** by hour (today), by day, or by month (when "All" spans more
  than three months): uncached input, cache reads and output, stacked. It is
  lovia's own chart, so it downloads as PNG, SVG or CSV.
- **By model**: runs, input, cache reads, output and cost per model.
- **Top chats**: the ten chats that used the most. Click one to open it.

The page refreshes when a run ends.

## What is counted

lovia records each run's token usage and model when the run ends; the page
reads those records. So:

- **A run counts once it ends**, on the day it ended. One still going is not
  in yet.
- **Background tasks count toward the chat that started them** (a task of a
  task too), and the page says how much of a chat's use was in its tasks.
  Scheduled runs count toward their chat.
- **Deleted chats stay counted.** lovia keeps a deleted chat's token counts,
  without the chat; they show as one row, "Deleted chats". Deleting every
  chat at once deletes those counts too.
- **Not counted**: the chat titles lovia writes for itself, and anything
  else lovia does not record as a run.
- **The model** is the one the run ran on, as lovia recorded it. Runs from
  before lovia 0.9.453 did not record their model: they are counted under
  "Unknown model", and can't be priced.

## Costs

There is no built-in price table: prices change, and any table would go
stale. Click **Prices** (or **Add prices**) and enter, per million tokens,
what each model costs you: input, output, and optionally cache reads and
cache writes (blank means the input price). Pick the currency symbol too.
Without prices the page shows tokens only; a model left unpriced is left out
of the cost, and the page says how many tokens that leaves out.

## Your data

The extension keeps only your prices, in
`~/.lovia/extensions/usage/data/prices.json` on the machine `lovia web` runs
on. Updating the extension keeps them; removing it deletes them. The usage
itself is read from your own lovia server's run records each time the page
loads; nothing is sent anywhere. (0.1.0 kept a `ledger.json` beside the
prices: it is no longer read, and can be deleted.)

## Development

```bash
pip install -e usage pytest pytest-asyncio playwright   # beside lovia[web] 0.9.455+
pytest usage                                             # USAGE_SHOTS=<dir> keeps screenshots
```

The browser tests need Playwright's Chromium and are skipped without it.
