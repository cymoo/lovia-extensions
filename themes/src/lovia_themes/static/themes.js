// The three palettes, offered in Settings → Appearance; their colours are
// themes.css. lovia keeps the pick and applies it.
const { lovia } = window;

const zh = lovia.state.lang === 'zh';
for (const [id, en, cn] of [
  ['folio', 'Folio', '书页'],
  ['tide', 'Tide', '潮汐'],
  ['contrast', 'Contrast', '高对比'],
]) {
  lovia.registerPalette(id, { label: zh ? cn : en });
}
