// The Usage page: how many tokens the assistant used over a period, by day,
// by model and by chat, and what that cost at the prices the user enters.
const { lovia } = window;
const { html, render, useCallback, useEffect, useRef, useState } = lovia.preact;
const API = '/ext/usage';

lovia.addMessages('en', {
  'usage.title': 'Usage',
  'usage.sub': 'Tokens the assistant used, counted when a run ends',
  'usage.period.today': 'Today',
  'usage.period.7d': '7 days',
  'usage.period.30d': '30 days',
  'usage.period.all': 'All',
  'usage.total': 'Tokens',
  'usage.input': 'Input',
  'usage.output': 'Output',
  'usage.cacheRead': 'Cache read',
  'usage.cacheWrite': 'Cache write',
  'usage.cost': 'Cost',
  'usage.runs': '{n} runs',
  'usage.oneRun': '1 run',
  'usage.inTasks': '{p} in background tasks',
  'usage.cached': '{p} from cache',
  'usage.noCache': 'No cache reported',
  'usage.unpriced': 'Leaves out {n} unpriced',
  'usage.fresh': 'Input, uncached',
  'usage.addPrices': 'Add prices',
  'usage.chart': 'Tokens by {unit}',
  'usage.unit.hour': 'hour',
  'usage.unit.day': 'day',
  'usage.unit.month': 'month',
  'usage.byModel': 'By model',
  'usage.model': 'Model',
  'usage.runsCol': 'Runs',
  'usage.prices': 'Prices',
  'usage.pricesHint': 'Per million tokens. A blank cache price is the input price.',
  'usage.currency': 'Currency',
  'usage.save': 'Save',
  'usage.cancel': 'Cancel',
  'usage.saved': 'Prices saved',
  'usage.failed': 'Could not save the prices',
  'usage.topChats': 'Top chats',
  'usage.moreChats': '{n} more chats',
  'usage.untitled': 'Untitled chat',
  'usage.gone': 'Deleted chats',
  'usage.unknownModel': 'Unknown model',
  'usage.unknownHint': 'Runs from before lovia 0.9.453 did not record their model.',
  'usage.nothing': 'Nothing in this period',
  'usage.empty.title': 'Usage shows up here',
  'usage.empty.body': 'Once a chat’s run ends, the tokens it used are counted.',
  'usage.foot': 'Background tasks count toward the chat that started them. Chat titles are not counted.',
});
lovia.addMessages('zh', {
  'usage.title': '用量',
  'usage.sub': '助手用掉的 token，每次运行结束时计入',
  'usage.period.today': '今天',
  'usage.period.7d': '7 天',
  'usage.period.30d': '30 天',
  'usage.period.all': '全部',
  'usage.total': 'Token',
  'usage.input': '输入',
  'usage.output': '输出',
  'usage.cacheRead': '缓存读取',
  'usage.cacheWrite': '缓存写入',
  'usage.cost': '费用',
  'usage.runs': '{n} 次运行',
  'usage.oneRun': '1 次运行',
  'usage.inTasks': '后台任务占 {p}',
  'usage.cached': '{p} 来自缓存',
  'usage.noCache': '未报告缓存',
  'usage.unpriced': '不含 {n} 未定价 token',
  'usage.fresh': '输入（未缓存）',
  'usage.addPrices': '填写价格',
  'usage.chart': '按{unit}的 token',
  'usage.unit.hour': '小时',
  'usage.unit.day': '天',
  'usage.unit.month': '月',
  'usage.byModel': '按模型',
  'usage.model': '模型',
  'usage.runsCol': '运行',
  'usage.prices': '价格',
  'usage.pricesHint': '每百万 token 的价格。缓存价格不填，按输入价格算。',
  'usage.currency': '货币',
  'usage.save': '保存',
  'usage.cancel': '取消',
  'usage.saved': '价格已保存',
  'usage.failed': '没能保存价格',
  'usage.topChats': '用得最多的对话',
  'usage.moreChats': '另有 {n} 个对话',
  'usage.untitled': '未命名对话',
  'usage.gone': '已删除的对话',
  'usage.unknownModel': '未知模型',
  'usage.unknownHint': 'lovia 0.9.453 之前的运行没有记下模型。',
  'usage.nothing': '这段时间没有用量',
  'usage.empty.title': '用量会出现在这里',
  'usage.empty.body': '对话的一次运行结束后，就会计入它用掉的 token。',
  'usage.foot': '后台任务计入发起它的对话。生成对话标题用的 token 不计入。',
});
const t = (key, params) => lovia.t(`usage.${key}`, params);

const NAV_ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>';
const PERIODS = ['today', '7d', '30d', 'all'];
const KEPT = 'lovia-usage.period';

// ---------------------------------------------------------------- numbers -

const locale = () => (lovia.state.lang === 'zh' ? 'zh-CN' : lovia.state.lang || 'en');
const compact = (n) =>
  new Intl.NumberFormat(locale(), { notation: 'compact', maximumFractionDigits: n < 1e4 ? 0 : 1 }).format(n);
const exact = (n) => new Intl.NumberFormat(locale()).format(n);
const percent = (part, whole) =>
  new Intl.NumberFormat(locale(), { style: 'percent', maximumFractionDigits: 0 }).format(whole ? part / whole : 0);
function money(value, currency) {
  if (value == null) return '—';
  if (value > 0 && value < 0.01) return `<${currency}0.01`;
  const digits = value < 100 ? 2 : 0;
  return currency + new Intl.NumberFormat(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}

/** A bucket's key (`2026-12-12T13`, `2026-12-12`, `2026-12`) as the axis reads it. */
function bucketLabel(key, unit) {
  if (unit === 'hour') return `${key.slice(11)}:00`;
  const [y, m, d] = key.split('-').map(Number);
  const day = new Date(y, m - 1, d || 1);
  const opts = unit === 'month' ? { year: 'numeric', month: 'short' } : { month: 'short', day: 'numeric' };
  return new Intl.DateTimeFormat(locale(), opts).format(day);
}

/** `color` (any CSS colour) at `alpha`, as `rgba()`: what ECharts can use
 * everywhere, its tooltip's markers included. */
function tint(color, alpha) {
  const ctx = document.createElement('canvas').getContext('2d');
  ctx.fillStyle = color;
  const hex = /^#([0-9a-f]{6})$/i.exec(ctx.fillStyle);
  if (!hex) return color;
  const n = parseInt(hex[1], 16);
  return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

// key null: runs that did not record their model.
const modelName = (m) => (m.key == null ? t('unknownModel') : m.label);

// -------------------------------------------------------------------- api -

async function load(period) {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  const res = await lovia.fetch(`${API}/summary?period=${period}&tz=${encodeURIComponent(tz)}`);
  if (!res.ok) throw new Error(`usage: ${res.status}`);
  return res.json();
}

async function savePrices(prices) {
  const res = await lovia.fetch(`${API}/prices`, {
    method: 'PUT',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(prices),
  });
  if (!res.ok) throw new Error(t('failed'));
  return res.json();
}

// ------------------------------------------------------------------ parts -

function Periods({ value, onPick }) {
  return html`<div class="usage-periods" role="radiogroup" aria-label=${t('title')}>
    ${PERIODS.map(
      (p) => html`<button
        type="button"
        role="radio"
        aria-checked=${p === value ? 'true' : 'false'}
        class=${p === value ? 'on' : ''}
        onClick=${() => onPick(p)}
      >${t(`period.${p}`)}</button>`,
    )}
  </div>`;
}

function Tile({ label, value, title, sub }) {
  return html`<div class="usage-tile">
    <div class="usage-tile-label">${label}</div>
    <div class="usage-tile-value" title=${title}>${value}</div>
    <div class="usage-tile-sub">${sub}</div>
  </div>`;
}

function Tiles({ data, onPrices }) {
  const { totals: s, prices } = data;
  const runs = s.runs === 1 ? t('oneRun') : t('runs', { n: exact(s.runs) });
  const cost =
    s.cost == null
      ? html`<button type="button" class="usage-link" onClick=${onPrices}>${t('addPrices')}</button>`
      : s.unpriced
        ? t('unpriced', { n: compact(s.unpriced) })
        : '';
  return html`<div class="usage-tiles">
    <${Tile}
      label=${t('total')}
      value=${compact(s.total)}
      title=${exact(s.total)}
      sub=${s.tasks
        ? html`<span>${runs} · </span><span>${t('inTasks', { p: percent(s.tasks, s.total) })}</span>`
        : runs}
    />
    <${Tile}
      label=${t('input')}
      value=${compact(s.input)}
      title=${exact(s.input)}
      sub=${s.cache_read ? t('cached', { p: percent(s.cache_read, s.input) }) : t('noCache')}
    />
    <${Tile} label=${t('output')} value=${compact(s.output)} title=${exact(s.output)} sub="" />
    <${Tile} label=${t('cost')} value=${money(s.cost, prices.currency || '$')} title="" sub=${cost} />
  </div>`;
}

/** Drawn by lovia's own chart component, so it looks like a chart in a chat. */
function Chart({ data, theme }) {
  const host = useRef(null);
  useEffect(() => {
    const chart = lovia.getRenderer('chart');
    if (!chart || !host.current) return undefined;
    const { series, unit } = data;
    const cached = series.some((b) => b.cache_read);
    const ink = (n) => getComputedStyle(host.current).getPropertyValue(`--lv-chart-${n}`).trim();
    const bar = (name, values, color) => ({
      name,
      type: 'bar',
      stack: 'tokens',
      barMaxWidth: 28,
      itemStyle: { color },
      data: values,
    });
    const option = {
      title: { text: t('chart', { unit: t(`unit.${unit}`) }) },
      tooltip: { trigger: 'axis', valueFormatter: (v) => exact(v ?? 0) },
      legend: { bottom: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10 },
      grid: { left: 4, right: 4, top: 12, bottom: 32, containLabel: true },
      xAxis: { type: 'category', data: series.map((b) => bucketLabel(b.at, unit)), axisTick: { show: false } },
      yAxis: { type: 'value', axisLabel: { formatter: (v) => compact(v) } },
      series: [
        bar(t(cached ? 'fresh' : 'input'), series.map((b) => b.input - b.cache_read), ink(1)),
        // Cached input is input too: the same colour, lighter.
        ...(cached ? [bar(t('cacheRead'), series.map((b) => b.cache_read), tint(ink(1), 0.4))] : []),
        bar(t('output'), series.map((b) => b.output), ink(2)),
      ],
    };
    let undo = null;
    let gone = false;
    Promise.resolve(chart.render(host.current, option)).then((fn) => {
      if (gone) fn?.();
      else undo = fn;
    });
    return () => {
      gone = true;
      undo?.();
      host.current?.replaceChildren();
    };
  }, [data, theme]); // drawn in the page's theme: again when it changes
  return html`<div class="usage-chart" ref=${host}></div>`;
}

function Prices({ data, onDone }) {
  const [currency, setCurrency] = useState(data.prices.currency || '$');
  const [rows, setRows] = useState(() =>
    Object.fromEntries(data.known_models.map((m) => [m.key, { ...(data.prices.models?.[m.key] || {}) }])),
  );
  const set = (key, field, value) =>
    setRows((r) => ({ ...r, [key]: { ...r[key], [field]: value === '' ? undefined : Number(value) } }));
  const submit = async (e) => {
    e.preventDefault();
    try {
      await savePrices({ currency, models: rows });
      lovia.toast(t('saved'));
      onDone(true);
    } catch (err) {
      lovia.toast(err.message, { type: 'error' });
    }
  };
  const FIELDS = ['input', 'output', 'cache_read', 'cache_write'];
  const head = { input: 'input', output: 'output', cache_read: 'cacheRead', cache_write: 'cacheWrite' };
  return html`<form class="usage-prices" onSubmit=${submit}>
    <p class="usage-hint">${t('pricesHint')}</p>
    <table class="usage-table">
      <thead>
        <tr>
          <th>${t('model')}</th>
          ${FIELDS.map((f) => html`<th class="num">${t(head[f])}</th>`)}
        </tr>
      </thead>
      <tbody>
        ${data.known_models.map(
          (m) => html`<tr key=${m.key}>
            <td class="usage-model" title=${m.key}>${modelName(m)}</td>
            ${FIELDS.map(
              (f) => html`<td class="num">
                <input
                  type="number"
                  min="0"
                  step="any"
                  inputmode="decimal"
                  aria-label=${`${modelName(m)} · ${t(head[f])}`}
                  placeholder=${f.startsWith('cache') ? rows[m.key].input ?? '' : ''}
                  value=${rows[m.key][f] ?? ''}
                  onInput=${(e) => set(m.key, f, e.currentTarget.value)}
                />
              </td>`,
            )}
          </tr>`,
        )}
      </tbody>
    </table>
    <div class="usage-prices-bar">
      <label>${t('currency')}
        <input class="usage-currency" type="text" maxlength="4" value=${currency} onInput=${(e) => setCurrency(e.currentTarget.value)} />
      </label>
      <span class="sp"></span>
      <button type="button" class="usage-btn" onClick=${() => onDone(false)}>${t('cancel')}</button>
      <button type="submit" class="usage-btn primary">${t('save')}</button>
    </div>
  </form>`;
}

function Models({ data, editing, setEditing, onSaved }) {
  const currency = data.prices.currency || '$';
  const priced = data.models.some((m) => m.cost != null);
  const cell = (n) => html`<td class="num" title=${exact(n)}>${compact(n)}</td>`;
  return html`<section class="usage-section" id="usage-models">
    <div class="usage-section-head">
      <h2>${t('byModel')}</h2>
      ${!editing &&
      data.known_models.length > 0 &&
      html`<button type="button" class="usage-btn" onClick=${() => setEditing(true)}>${t('prices')}</button>`}
    </div>
    ${editing
      ? html`<${Prices}
          data=${data}
          onDone=${(saved) => {
            setEditing(false);
            if (saved) onSaved();
          }}
        />`
      : data.models.length > 0 &&
        html`<table class="usage-table">
          <thead>
            <tr>
              <th>${t('model')}</th>
              <th class="num">${t('runsCol')}</th>
              <th class="num">${t('input')}</th>
              <th class="num">${t('cacheRead')}</th>
              <th class="num">${t('output')}</th>
              <th class="num">${t('total')}</th>
              ${priced && html`<th class="num">${t('cost')}</th>`}
            </tr>
          </thead>
          <tbody>
            ${data.models.map(
              (m) => html`<tr key=${m.key ?? ''}>
                <td class="usage-model" title=${m.key}>${modelName(m)}</td>
                <td class="num">${exact(m.runs)}</td>
                ${cell(m.input)}${cell(m.cache_read)}${cell(m.output)}
                <td class="num strong" title=${exact(m.total)}>${compact(m.total)}</td>
                ${priced && html`<td class="num">${money(m.cost, currency)}</td>`}
              </tr>`,
            )}
          </tbody>
        </table>`}
    ${!editing && data.models.some((m) => m.key == null) && html`<p class="usage-hint">${t('unknownHint')}</p>`}
  </section>`;
}

function Chats({ data }) {
  const currency = data.prices.currency || '$';
  const most = data.chats[0]?.total || 1;
  return html`<section class="usage-section">
    <div class="usage-section-head"><h2>${t('topChats')}</h2></div>
    <ul class="usage-chats">
      ${data.chats.map((c) => {
        const runs = c.runs === 1 ? t('oneRun') : t('runs', { n: exact(c.runs) });
        const meta = c.tasks ? `${runs} · ${t('inTasks', { p: percent(c.tasks, c.total) })}` : runs;
        const body = html`
          <span class="usage-chat-main">
            <span class=${`usage-chat-title${c.gone ? ' gone' : ''}`}>
              ${c.gone ? t('gone') : c.title || t('untitled')}
            </span>
            <span class="usage-chat-meta">${meta}</span>
          </span>
          <span class="usage-chat-num">
            <span title=${exact(c.total)}>${compact(c.total)}</span>
            ${c.cost != null && html`<span class="usage-chat-cost">${money(c.cost, currency)}</span>`}
          </span>
          <span class="usage-chat-bar" style=${`--share:${(c.total / most) * 100}%`}></span>`;
        return html`<li key=${c.id ?? ''}>
          ${c.gone
            ? html`<div class="usage-chat">${body}</div>`
            : html`<button type="button" class="usage-chat" onClick=${() => lovia.openChat(c.id)}>${body}</button>`}
        </li>`;
      })}
    </ul>
    ${data.chats_more > 0 && html`<div class="usage-more">${t('moreChats', { n: exact(data.chats_more) })}</div>`}
  </section>`;
}

function Empty() {
  return html`<div class="usage-empty">
    <div class="usage-empty-ring" dangerouslySetInnerHTML=${{ __html: NAV_ICON }}></div>
    <h2>${t('empty.title')}</h2>
    <p>${t('empty.body')}</p>
  </div>`;
}

function Page({ first, period: initial }) {
  const [period, setPeriod] = useState(initial);
  const [data, setData] = useState(first);
  const [editing, setEditing] = useState(false);
  const [theme, setTheme] = useState(lovia.state.theme);
  const asked = useRef(initial);

  const reload = useCallback(async (p = asked.current) => {
    asked.current = p;
    const next = await load(p);
    if (asked.current === p) setData(next); // a later pick wins
  }, []);
  useEffect(() => lovia.on('theme', ({ theme: next }) => setTheme(next)), []);
  // A run that ended counts now; `open`: the stream is back, refetch.
  useEffect(() => {
    let timer = 0;
    const off = lovia.on('lifecycle', ({ event }) => {
      if (event !== 'run_finished' && event !== 'open') return;
      clearTimeout(timer);
      timer = setTimeout(() => reload().catch(() => {}), 400);
    });
    return () => {
      clearTimeout(timer);
      off();
    };
  }, [reload]);

  const pick = (p) => {
    setPeriod(p);
    try {
      localStorage.setItem(KEPT, p);
    } catch {}
    reload(p).catch((err) => lovia.toast(err.message, { type: 'error' }));
  };
  const openPrices = () => {
    setEditing(true);
    requestAnimationFrame(() => document.getElementById('usage-models')?.scrollIntoView({ block: 'start', behavior: 'smooth' }));
  };

  const head = html`<div class="usage-head">
    <div>
      <h1>${t('title')}</h1>
      <p>${t('sub')}</p>
    </div>
    ${!data.empty && html`<${Periods} value=${period} onPick=${pick} />`}
  </div>`;
  if (data.empty) return html`<div class="usage">${head}<${Empty} /></div>`;
  const some = data.totals.runs > 0;
  return html`<div class="usage">
    ${head}
    <${Tiles} data=${data} onPrices=${openPrices} />
    ${some ? html`<${Chart} data=${data} theme=${theme} />` : html`<div class="usage-nothing">${t('nothing')}</div>`}
    ${(some || editing) &&
    html`<${Models} data=${data} editing=${editing} setEditing=${setEditing} onSaved=${() => reload().catch(() => {})} />`}
    ${data.chats.length > 0 && html`<${Chats} data=${data} />`}
    ${some && html`<p class="usage-foot">${t('foot')}</p>`}
  </div>`;
}

lovia.registerView('usage', {
  title: t('title'),
  nav: { icon: NAV_ICON },
  async render(el) {
    let period = '7d';
    try {
      period = PERIODS.includes(localStorage.getItem(KEPT)) ? localStorage.getItem(KEPT) : '7d';
    } catch {}
    // Loaded here, so a failure shows the view's own notice.
    const first = await load(period);
    render(html`<${Page} first=${first} period=${period} />`, el);
    return () => render(null, el);
  },
});
