// The theme picker (/theme), and the theme put on the page as early as an
// extension script runs. The choice is kept per browser, as lovia's own
// Appearance looks are.
const { lovia } = window;
const { html, render, useEffect, useState } = lovia.preact;

const KEY = 'lovia-themes';
const THEMES = ['folio', 'tide', 'contrast'];
const root = document.documentElement;

lovia.addMessages('en', {
  'themes.title': 'Themes',
  'themes.sub': 'A whole palette, light and dark. It follows your light/dark setting.',
  'themes.pick': 'Theme',
  'themes.using': 'In use',
  'themes.note':
    'A theme sets every colour, Appearance’s accent and tone included. Text size, font and width still apply.',
  'themes.command': 'Pick a colour theme',
  'themes.lovia': 'lovia',
  'themes.lovia.line': 'lovia’s own: quiet neutrals, one green accent.',
  'themes.folio': 'Folio',
  'themes.folio.line': 'Warm paper and brown ink, for long reading.',
  'themes.tide': 'Tide',
  'themes.tide.line': 'Deep sea-blue, calm for late nights.',
  'themes.contrast': 'Contrast',
  'themes.contrast.line': 'Black on white, firm edges: the easiest to read.',
});
lovia.addMessages('zh', {
  'themes.title': '主题',
  'themes.sub': '整套配色，浅色深色各一版，跟随外观里的明暗设置。',
  'themes.pick': '主题',
  'themes.using': '使用中',
  'themes.note': '主题决定全部颜色，外观里的强调色和背景色调也在内；字号、字体和宽度照常。',
  'themes.command': '选择配色主题',
  'themes.lovia': 'lovia 默认',
  'themes.lovia.line': 'lovia 自带：安静的中性色，一抹绿。',
  'themes.folio': '书页',
  'themes.folio.line': '暖纸褐墨，适合长时间阅读。',
  'themes.tide': '潮汐',
  'themes.tide.line': '深海蓝，夜里安静不刺眼。',
  'themes.contrast': '高对比',
  'themes.contrast.line': '黑白分明、边界清楚，最易辨认。',
});
const t = (/** @type {string} */ key) => lovia.t(`themes.${key}`);

/** @returns {string | null} The saved theme; null is lovia's own. */
function saved() {
  try {
    const id = localStorage.getItem(KEY);
    return id && THEMES.includes(id) ? id : null;
  } catch {
    return null; // storage disabled: lovia's own
  }
}

/** @param {string | null} id */
function apply(id) {
  if (id) root.setAttribute('data-lv-pack', id);
  else root.removeAttribute('data-lv-pack');
  // The browser's toolbar follows the canvas, as it does on lovia's own switch.
  const meta = /** @type {HTMLMetaElement | null} */ (
    document.querySelector('meta[name="theme-color"]:not([media])')
  );
  if (meta) meta.content = getComputedStyle(root).getPropertyValue('--lv-bg').trim();
}

/** Keep and show `id`, cross-fading where the browser can. @param {string | null} id */
function choose(id) {
  try {
    if (id) localStorage.setItem(KEY, id);
    else localStorage.removeItem(KEY);
  } catch {
    /* storage disabled: the theme holds for this page only */
  }
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (document.startViewTransition && !still) document.startViewTransition(() => apply(id));
  else apply(id);
}

apply(saved());
// Another tab picked one.
addEventListener('storage', (e) => {
  if (e.key === KEY || e.key === null) apply(saved());
});

const CHECK = html`
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d="M5 12.5l4.5 4.5L19 7.5" />
  </svg>
`;

/** A tiny chat in one theme and mode. @param {{ id: string | null, mode: string }} props */
function Mini({ id, mode }) {
  // lovia's own preview wears this browser's Appearance accent and tone, as
  // the page would.
  const looks = id ? {} : { 'data-lv-accent': root.dataset.lvAccent, 'data-lv-tone': root.dataset.lvTone };
  return html`
    <span class="themes-mini" data-theme=${mode} data-lv-pack=${id ?? undefined} ...${looks}>
      <span class="themes-mini-side"><i></i><b></b><i></i><i></i></span>
      <span class="themes-mini-main">
        <span class="themes-mini-bubble"><i></i></span>
        <span class="themes-mini-text"><i></i><i></i><i style="width: 64%"></i></span>
        <span class="themes-mini-code"><i></i><i></i><i></i></span>
        <span class="themes-mini-composer"></span>
      </span>
    </span>
  `;
}

function Picker() {
  const [current, setCurrent] = useState(saved);
  useEffect(() => {
    const sync = (/** @type {StorageEvent} */ e) => {
      if (e.key === KEY || e.key === null) setCurrent(saved());
    };
    addEventListener('storage', sync);
    return () => removeEventListener('storage', sync);
  }, []);
  const pick = (/** @type {string | null} */ id) => {
    choose(id);
    setCurrent(id);
  };
  return html`
    <div class="themes">
      <header class="themes-head">
        <h1>${t('title')}</h1>
        <p>${t('sub')}</p>
      </header>
      <div class="themes-grid" role="radiogroup" aria-label=${t('pick')}>
        ${[null, ...THEMES].map((id) => {
          const name = id ?? 'lovia';
          const on = id === current;
          return html`
            <label key=${name} class="themes-card" data-theme-id=${name} data-current=${on ? '' : undefined}>
              <input type="radio" name="themes-pick" value=${name} checked=${on} onChange=${() => pick(id)} />
              <span class="themes-pair">
                <${Mini} id=${id} mode="light" />
                <${Mini} id=${id} mode="dark" />
              </span>
              <span class="themes-label">
                <span class="themes-name">${t(name)}</span>
                ${on && html`<span class="themes-using">${CHECK}${t('using')}</span>`}
              </span>
              <span class="themes-line">${t(`${name}.line`)}</span>
            </label>
          `;
        })}
      </div>
      <p class="themes-note">${t('note')}</p>
    </div>
  `;
}

lovia.registerView('themes', {
  title: t('title'),
  render(el) {
    render(html`<${Picker} />`, el);
    return () => render(null, el);
  },
});

lovia.registerCommand('theme', {
  description: t('command'),
  run() {
    lovia.openView('themes');
  },
});
