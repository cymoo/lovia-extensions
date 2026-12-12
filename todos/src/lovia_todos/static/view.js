// The Todos page: what the user said they would do, from every chat, in one
// place; and the cards the assistant's note_todo / complete_todo calls show.
import { html, render, useCallback, useEffect, useMemo, useRef, useState } from './ui.js';

const { lovia } = window;
const API = '/ext/todos/items';

lovia.addMessages('en', {
  'todos.title': 'Todos',
  'todos.sub': "{n} open · things you said you'd do",
  'todos.allDone': 'All done',
  'todos.add': 'Add something to do',
  'todos.date': 'Date',
  'todos.clearDate': 'No date',
  'todos.group.today': 'Today',
  'todos.group.week': 'Next 7 days',
  'todos.group.later': 'Later',
  'todos.group.someday': 'No date',
  'todos.group.done': 'Done',
  'todos.doneMore': '{n} older not shown',
  'todos.due.today': 'Today',
  'todos.due.tomorrow': 'Tomorrow',
  'todos.due.overdue': '{n}d overdue',
  'todos.byYou': 'Added by you',
  'todos.chatGone': 'Chat deleted',
  'todos.untitled': 'Untitled chat',
  'todos.byAssistant': 'ticked by the assistant',
  'todos.quote': '“{text}”',
  'todos.markDone': 'Mark done',
  'todos.markOpen': 'Mark not done',
  'todos.edit': 'Edit',
  'todos.delete': 'Delete',
  'todos.save': 'Save',
  'todos.cancel': 'Cancel',
  'todos.deleted': 'Deleted “{text}”',
  'todos.undo': 'Undo',
  'todos.failed': 'Could not save the change',
  'todos.empty.title': 'Things to do show up here',
  'todos.empty.body': 'Mention one in any chat and the assistant notes it.',
  'todos.empty.say1': 'Remind me to call Wang tomorrow',
  'todos.empty.say2': 'The report is due next week, help me outline it',
  'todos.card.note': 'Noted to-do: {text}',
  'todos.card.noteDue': 'Noted to-do: {text} · {due}',
  'todos.card.done': 'Ticked off: {text}',
  'todos.card.open': 'Open Todos',
});
lovia.addMessages('zh', {
  'todos.title': '待办',
  'todos.sub': '{n} 件没做完 · 助手从对话里记下的，和你自己加的',
  'todos.allDone': '都做完了',
  'todos.add': '加一件要做的事',
  'todos.date': '日期',
  'todos.clearDate': '不定日期',
  'todos.group.today': '今天',
  'todos.group.week': '7 天内',
  'todos.group.later': '以后',
  'todos.group.someday': '未定日期',
  'todos.group.done': '已完成',
  'todos.doneMore': '更早的 {n} 件没列出',
  'todos.due.today': '今天',
  'todos.due.tomorrow': '明天',
  'todos.due.overdue': '逾期 {n} 天',
  'todos.byYou': '自己加的',
  'todos.chatGone': '对话已删除',
  'todos.untitled': '未命名对话',
  'todos.byAssistant': '助手标记',
  'todos.quote': '「{text}」',
  'todos.markDone': '标为完成',
  'todos.markOpen': '标为未完成',
  'todos.edit': '编辑',
  'todos.delete': '删除',
  'todos.save': '保存',
  'todos.cancel': '取消',
  'todos.deleted': '已删除「{text}」',
  'todos.undo': '撤销',
  'todos.failed': '没能保存这次修改',
  'todos.empty.title': '要做的事会出现在这里',
  'todos.empty.body': '在任何对话里随口一提，助手就会记下。',
  'todos.empty.say1': '提醒我明天给王总回电话',
  'todos.empty.say2': '下周要交报告，帮我先列个提纲',
  'todos.card.note': '记下待办：{text}',
  'todos.card.noteDue': '记下待办：{text} · {due}',
  'todos.card.done': '完成待办：{text}',
  'todos.card.open': '在待办里查看',
});
const t = (key, params) => lovia.t(`todos.${key}`, params);

// ------------------------------------------------------------------ icons -

const NAV_ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/></svg>';

const svg = (width, body) => html`<svg
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width=${width}
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
>${body}</svg>`;
const icon = {
  todo: () => svg(1.75, html`<circle cx="12" cy="12" r="9" /><path d="m8.5 12 2.5 2.5 4.5-5" />`),
  check: () => svg(3, html`<path d="M20 6 9 17l-5-5" />`),
  plus: () => svg(2, html`<path d="M12 5v14M5 12h14" />`),
  chev: () => svg(2, html`<path d="m9 18 6-6-6-6" />`),
  chat: () => svg(1.75, html`<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />`),
  pen: () => svg(1.75, html`<path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />`),
  trash: () => svg(1.75, html`<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" />`),
  cal: () =>
    svg(1.75, html`<rect x="3" y="4" width="18" height="18" rx="2" /><path d="M16 2v4M8 2v4M3 10h18" />`),
};

// ------------------------------------------------------------------ dates -

const DAY = 86_400_000;
const locale = () => (lovia.state.lang === 'zh' ? 'zh-CN' : lovia.state.lang || 'en');
const midnight = (d = new Date()) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const parseDay = (iso) => {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d);
};
/** Whole days from `a` to `b`, both midnights (rounded: a DST day is 23 or 25 hours). */
const daysBetween = (a, b) => Math.round((b - a) / DAY);
const daysAway = (iso) => daysBetween(midnight(), parseDay(iso));

function calendarDate(iso) {
  const day = parseDay(iso);
  const year = day.getFullYear() === new Date().getFullYear() ? undefined : 'numeric';
  return new Intl.DateTimeFormat(locale(), { year, month: 'short', day: 'numeric' }).format(day);
}

/** How a day reads next to now: today, tomorrow, a weekday this week, a date. */
function dayText(iso) {
  const n = daysAway(iso);
  if (n < 0) return t('due.overdue', { n: -n });
  if (n === 0) return t('due.today');
  if (n === 1) return t('due.tomorrow');
  if (n <= 6) return new Intl.DateTimeFormat(locale(), { weekday: 'short' }).format(parseDay(iso));
  return calendarDate(iso);
}

function groupOf(todo) {
  if (!todo.due) return 'someday';
  const n = daysAway(todo.due);
  return n <= 0 ? 'today' : n <= 7 ? 'week' : 'later';
}

/** A row's date tag; none in Today unless overdue, which always shows. */
function dueTag(todo) {
  if (!todo.due || todo.done_at) return null;
  const n = daysAway(todo.due);
  if (n < 0) return { text: dayText(todo.due), late: true };
  return n === 0 ? null : { text: dayText(todo.due), late: false };
}

function ago(seconds) {
  const rtf = new Intl.RelativeTimeFormat(locale(), { numeric: 'auto' });
  const passed = Date.now() / 1000 - seconds;
  if (passed < 60) return rtf.format(0, 'second');
  if (passed < 3600) return rtf.format(-Math.round(passed / 60), 'minute');
  const days = daysBetween(midnight(new Date(seconds * 1000)), midnight());
  if (days === 0) return rtf.format(-Math.round(passed / 3600), 'hour');
  if (days < 7) return rtf.format(-days, 'day');
  if (days < 30) return rtf.format(-Math.round(days / 7), 'week');
  if (days < 365) return rtf.format(-Math.round(days / 30), 'month');
  return rtf.format(-Math.round(days / 365), 'year');
}

// -------------------------------------------------------------------- api -

async function call(path, method = 'GET', body = undefined) {
  const init = { method };
  if (body !== undefined) {
    init.headers = { 'content-type': 'application/json' };
    init.body = JSON.stringify(body);
  }
  const res = await lovia.fetch(path, init);
  if (!res.ok) throw new Error(t('failed'));
  return res.status === 204 ? null : res.json();
}
const load = () => call(API);

// ------------------------------------------------------ back to the chat -

const squash = (s) => (s || '').replace(/\s+/g, ' ').trim();

/** Open the chat a to-do came from at the message it was said in: lovia
 * brings it into view and flashes it. A to-do kept before it knew that place
 * looks for its words on screen instead and rings them; best effort, a
 * message not found (paraphrased, or not loaded yet) just leaves the chat open. */
async function openSource(todo) {
  if (todo.run_id && Number.isInteger(todo.index)) {
    await lovia.openChat(todo.chat.id, { entry: { run: todo.run_id, index: todo.index } });
    return;
  }
  await lovia.openChat(todo.chat.id);
  const words = squash(todo.quote).replace(/…$/, '');
  if (!words) return;
  await new Promise((done) => setTimeout(done, 150)); // the chat settles its scroll first
  const turns = [...document.querySelectorAll('[data-part="turn"][data-role="user"]')];
  const turn = turns.reverse().find((el) => squash(el.textContent).includes(words));
  if (!turn) return;
  const target = turn.querySelector('.lv-bubble') || turn;
  target.scrollIntoView({ block: 'center', behavior: 'smooth' });
  const accent = getComputedStyle(target).getPropertyValue('--lv-accent').trim() || 'currentColor';
  const ring = (alpha) => `0 0 0 2px color-mix(in srgb, ${accent} ${alpha}%, transparent)`;
  target.animate([{ boxShadow: ring(100) }, { boxShadow: ring(100), offset: 0.5 }, { boxShadow: ring(0) }], {
    duration: 2200,
    easing: 'ease-out',
  });
}

// ------------------------------------------------------------------- page -

function DatePick({ value, onChange }) {
  const input = useRef(null);
  const pick = () => {
    try {
      input.current.showPicker();
    } catch {
      input.current.focus();
    }
  };
  return html`<span class="todos-date">
    <button type="button" class=${`todos-date-btn${value ? ' set' : ''}`} onClick=${pick}>
      ${icon.cal()}${value ? dayText(value) : t('date')}
    </button>
    ${value &&
    html`<button
      type="button"
      class="todos-date-btn"
      aria-label=${t('clearDate')}
      title=${t('clearDate')}
      onClick=${() => onChange('')}
    >×</button>`}
    <input
      type="date"
      ref=${input}
      tabindex="-1"
      aria-hidden="true"
      value=${value}
      onChange=${(e) => onChange(e.currentTarget.value)}
    />
  </span>`;
}

function Add({ onAdd }) {
  const [text, setText] = useState('');
  const [due, setDue] = useState('');
  const input = useRef(null);
  useEffect(() => input.current?.focus(), []);
  const submit = async (e) => {
    e.preventDefault();
    const words = text.trim();
    if (!words) return;
    if (await onAdd(words, due || null)) {
      setText('');
      setDue('');
    }
    input.current?.focus();
  };
  return html`<form class="todos-add" onSubmit=${submit}>
    ${icon.plus()}
    <input
      type="text"
      ref=${input}
      value=${text}
      maxlength="500"
      placeholder=${t('add')}
      aria-label=${t('add')}
      onInput=${(e) => setText(e.currentTarget.value)}
    />
    <${DatePick} value=${due} onChange=${setDue} />
  </form>`;
}

function Source({ todo }) {
  const by = todo.done_at && todo.done_by === 'assistant' ? `${t('byAssistant')} · ` : '';
  const age = html`<span class="todos-src-age">· ${by}${ago(todo.done_at || todo.created_at)}</span>`;
  if (!todo.chat) {
    return html`<div class="todos-src"><span class="todos-src-none">${t('byYou')}</span>${age}</div>`;
  }
  const chat = todo.chat.gone
    ? html`<span class="todos-src-none">${t('chatGone')}</span>`
    : html`<span class="todos-src-chat">${todo.chat.title || t('untitled')}</span>`;
  const quote =
    todo.quote && !todo.done_at
      ? html`<span class="todos-src-quote">${t('quote', { text: todo.quote })}</span>`
      : null;
  return html`<div class="todos-src">${icon.chat()}${chat}${quote}${age}</div>`;
}

function Row({ todo, onToggle, onOpen, onEdit, onRemove }) {
  const done = Boolean(todo.done_at);
  const tag = dueTag(todo);
  const keys = (e) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === ' ') {
      e.preventDefault();
      onToggle(todo);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      onOpen(todo);
    }
  };
  const only = (fn) => (e) => {
    e.stopPropagation();
    fn(todo);
  };
  return html`<li
    class=${`todos-row${done ? ' done' : ''}`}
    tabindex="0"
    data-id=${todo.id}
    onClick=${() => onOpen(todo)}
    onKeyDown=${keys}
  >
    <button
      type="button"
      class="todos-check"
      tabindex="-1"
      aria-pressed=${done ? 'true' : 'false'}
      aria-label=${done ? t('markOpen') : t('markDone')}
      title=${done ? t('markOpen') : t('markDone')}
      onClick=${only(onToggle)}
    >${done ? icon.check() : null}</button>
    <div class="todos-main">
      <div class="todos-text">
        ${todo.text}${tag && html`<span class=${`todos-due${tag.late ? ' late' : ''}`}>${tag.text}</span>`}
      </div>
      <${Source} todo=${todo} />
    </div>
    <div class="todos-actions">
      <button type="button" class="todos-icon" aria-label=${t('edit')} title=${t('edit')} onClick=${only(onEdit)}>
        ${icon.pen()}
      </button>
      <button
        type="button"
        class="todos-icon"
        aria-label=${t('delete')}
        title=${t('delete')}
        onClick=${only(onRemove)}
      >${icon.trash()}</button>
    </div>
  </li>`;
}

function EditRow({ todo, onSave, onCancel, onRemove }) {
  const [text, setText] = useState(todo.text);
  const [due, setDue] = useState(todo.due || '');
  const input = useRef(null);
  useEffect(() => {
    input.current?.focus();
    input.current?.select();
  }, []);
  const submit = (e) => {
    e.preventDefault();
    const words = text.trim();
    if (words) onSave(todo, words, due || null);
  };
  const keys = (e) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      onCancel(todo);
    }
  };
  return html`<li class="todos-row editing" data-id=${todo.id} onKeyDown=${keys}>
    <span class="todos-check" aria-hidden="true"></span>
    <form class="todos-edit" onSubmit=${submit}>
      <input
        type="text"
        ref=${input}
        value=${text}
        maxlength="500"
        aria-label=${t('edit')}
        onInput=${(e) => setText(e.currentTarget.value)}
      />
      <div class="todos-edit-bar">
        <${DatePick} value=${due} onChange=${setDue} />
        <span class="sp"></span>
        <button type="button" class="todos-btn danger" onClick=${() => onRemove(todo)}>${t('delete')}</button>
        <button type="button" class="todos-btn" onClick=${() => onCancel(todo)}>${t('cancel')}</button>
        <button type="submit" class="todos-btn primary">${t('save')}</button>
      </div>
    </form>
    <span></span>
  </li>`;
}

const GROUPS = ['today', 'week', 'later', 'someday'];

function sortGroup(name, todos) {
  if (name === 'someday') return todos.sort((a, b) => b.created_at - a.created_at);
  return todos.sort((a, b) => a.due.localeCompare(b.due) || a.created_at - b.created_at);
}

function Empty() {
  return html`<div class="todos-empty">
    <div class="todos-empty-ring">${icon.todo()}</div>
    <h2>${t('empty.title')}</h2>
    <p>${t('empty.body')}</p>
    <div class="todos-empty-say"><span>${t('empty.say1')}</span><span>${t('empty.say2')}</span></div>
  </div>`;
}

function Page({ first }) {
  const [data, setData] = useState(first);
  const [editing, setEditing] = useState(null);
  const [showDone, setShowDone] = useState(false);
  const root = useRef(null);
  const refocus = useRef(null);

  const reload = useCallback(async () => setData(await load()), []);
  // A run may have noted or ticked one; `open`: the stream is back, and
  // what happened while it was down was not sent.
  useEffect(
    () =>
      lovia.on('lifecycle', ({ event }) => {
        if (event === 'run_finished' || event === 'open') reload().catch(() => {});
      }),
    [reload],
  );
  useEffect(() => {
    if (refocus.current === null) return;
    root.current?.querySelector(`[data-id="${refocus.current}"]`)?.focus();
    refocus.current = null;
  });

  /** Run a change, say when it failed, and show the list as it now is. */
  const change = useCallback(
    async (fn) => {
      let ok = true;
      try {
        await fn();
      } catch (err) {
        ok = false;
        lovia.toast(err.message, { type: 'error' });
      }
      await reload().catch(() => {});
      return ok;
    },
    [reload],
  );

  const item = (todo) => `${API}/${encodeURIComponent(todo.id)}`;
  const actions = {
    onToggle: (todo) => {
      refocus.current = todo.id;
      change(() => call(item(todo), 'PATCH', { done: !todo.done_at }));
    },
    onOpen: (todo) => {
      if (todo.chat && !todo.chat.gone) openSource(todo);
      else setEditing(todo.id);
    },
    onEdit: (todo) => setEditing(todo.id),
    onCancel: (todo) => {
      refocus.current = todo.id;
      setEditing(null);
    },
    onSave: async (todo, text, due) => {
      refocus.current = todo.id;
      if (await change(() => call(item(todo), 'PATCH', { text, due }))) setEditing(null);
    },
    onRemove: (todo) => {
      setEditing(null);
      change(async () => {
        await call(item(todo), 'DELETE');
        lovia.toast(t('deleted', { text: todo.text }), {
          action: { label: t('undo'), run: () => change(() => call(`${API}/restore`, 'POST', todo)) },
        });
      });
    },
  };
  const add = (text, due) => change(() => call(API, 'POST', { text, due }));

  const groups = useMemo(() => {
    const out = Object.fromEntries(GROUPS.map((name) => [name, []]));
    for (const todo of data.open) out[groupOf(todo)].push(todo);
    for (const name of GROUPS) sortGroup(name, out[name]);
    return out;
  }, [data]);

  const rows = (todos) =>
    todos.map((todo) =>
      todo.id === editing
        ? html`<${EditRow} key=${todo.id} todo=${todo} ...${actions} />`
        : html`<${Row} key=${todo.id} todo=${todo} ...${actions} />`,
    );

  const open = data.open.length;
  const nothing = open === 0 && data.done_total === 0;
  return html`<div class="todos" ref=${root}>
    <div class="todos-head">
      <h1>${t('title')}</h1>
      ${!nothing && html`<p>${open ? t('sub', { n: open }) : t('allDone')}</p>`}
    </div>
    <${Add} onAdd=${add} />
    ${nothing && html`<${Empty} />`}
    ${GROUPS.map(
      (name) =>
        groups[name].length > 0 &&
        html`<section class="todos-group" key=${name}>
          <h2 class="todos-group-head">${t(`group.${name}`)} <span class="n">${groups[name].length}</span></h2>
          <ul class="todos-list">${rows(groups[name])}</ul>
        </section>`,
    )}
    ${data.done_total > 0 &&
    html`<details class="todos-group" open=${showDone} onToggle=${(e) => setShowDone(e.currentTarget.open)}>
      <summary class="todos-group-head">
        ${icon.chev()}${t('group.done')} <span class="n">${data.done_total}</span>
      </summary>
      <ul class="todos-list">${rows(data.done)}</ul>
      ${data.done_total > data.done.length &&
      html`<div class="todos-more">${t('doneMore', { n: data.done_total - data.done.length })}</div>`}
    </details>`}
  </div>`;
}

lovia.registerView('todos', {
  title: t('title'),
  nav: { icon: NAV_ICON },
  async render(el) {
    // Loaded here, so a failure shows the view's own notice.
    const first = await load();
    render(html`<${Page} first=${first} />`, el);
    return () => render(null, el);
  },
});

// ------------------------------------------------------------ tool cards -

function cardLink(el) {
  const link = Object.assign(document.createElement('a'), {
    href: '?view=todos',
    className: 'todos-card-link',
    textContent: t('card.open'),
  });
  el.replaceChildren(link);
}

lovia.registerToolCard('note_todo', {
  summary(tool) {
    const { text, due } = tool.args || {};
    if (!text || tool.isError) return null;
    let when = null;
    if (typeof due === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(due)) when = calendarDate(due);
    return when ? t('card.noteDue', { text, due: when }) : t('card.note', { text });
  },
  render: cardLink,
});

lovia.registerToolCard('complete_todo', {
  summary(tool) {
    if (tool.isError) return null;
    const ticked = /^Ticked off: (.*)\.$/s.exec(tool.result || '');
    const text = ticked ? ticked[1] : tool.status === 'done' ? null : tool.args?.match;
    return text ? t('card.done', { text }) : null;
  },
  render: cardLink,
});
