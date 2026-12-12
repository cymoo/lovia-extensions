// Bookmarks: a message action that saves a message, and a page that lists
// what was saved and opens each chat at its message.
const { lovia } = window;
const { html, render, useState, useEffect, useRef, useCallback } = lovia.preact;
const API = '/ext/bookmarks/items';

lovia.addMessages('en', {
  'bookmarks.title': 'Bookmarks',
  'bookmarks.action': 'Bookmark',
  'bookmarks.sub': '{n} saved',
  'bookmarks.you': 'You',
  'bookmarks.assistant': 'Assistant',
  'bookmarks.untitled': 'Untitled chat',
  'bookmarks.gone.chat': 'Chat deleted',
  'bookmarks.gone.message': 'No longer in the chat',
  'bookmarks.note': 'Note',
  'bookmarks.addNote': 'Add a note',
  'bookmarks.remove': 'Remove',
  'bookmarks.removed': 'Bookmark removed',
  'bookmarks.undo': 'Undo',
  'bookmarks.failed': 'Could not save the change',
  'bookmarks.empty.title': 'Saved messages show up here',
  'bookmarks.empty.body': 'Hover a message in any chat and click the bookmark to keep it.',
});
lovia.addMessages('zh', {
  'bookmarks.title': '收藏',
  'bookmarks.action': '收藏',
  'bookmarks.sub': '{n} 条',
  'bookmarks.you': '你',
  'bookmarks.assistant': '助手',
  'bookmarks.untitled': '未命名对话',
  'bookmarks.gone.chat': '对话已删除',
  'bookmarks.gone.message': '消息已不在对话里',
  'bookmarks.note': '备注',
  'bookmarks.addNote': '加备注',
  'bookmarks.remove': '移除',
  'bookmarks.removed': '已移除收藏',
  'bookmarks.undo': '撤销',
  'bookmarks.failed': '没能保存这次修改',
  'bookmarks.empty.title': '收藏的消息会出现在这里',
  'bookmarks.empty.body': '在任何对话里，把鼠标移到消息上，点书签图标即可收藏。',
});
const t = (key, params) => lovia.t(`bookmarks.${key}`, params);

const BOOKMARK =
  '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 21l-6-4-6 4V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2z"/></svg>';

const svg = (body) => html`<svg
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width="1.75"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
>${body}</svg>`;
const icon = {
  bookmark: () => svg(html`<path d="M18 21l-6-4-6 4V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2z" />`),
  chat: () => svg(html`<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />`),
  pen: () => svg(html`<path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />`),
  trash: () => svg(html`<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" />`),
};

// -------------------------------------------------------------------- api -

async function call(path, method = 'GET', body = undefined) {
  const init = { method };
  if (body !== undefined) {
    init.headers = { 'content-type': 'application/json' };
    init.body = JSON.stringify(body);
  }
  const res = await lovia.fetch(path, init);
  // Removing one already gone (another tab) is what was asked.
  if (!res.ok && !(method === 'DELETE' && res.status === 404)) throw new Error(t('failed'));
  return res.status === 204 || !res.ok ? null : res.json();
}

/** What is bookmarked, by message: what the action draws pressed. */
const marks = new Map();
const keyOf = (sessionId, ref, role) => `${sessionId}\n${ref}\n${role}`;
const mark = (b) => marks.set(keyOf(b.session_id, b.ref, b.role), b.id);
const unmark = (b) => marks.delete(keyOf(b.session_id, b.ref, b.role));

async function loadMarks() {
  const all = await call(API);
  marks.clear();
  all.forEach(mark);
  lovia.refreshMessageActions();
}
/** Redraws the Bookmarks page, while it is on screen. */
let changed = () => {};

// After the start, never at the top level: the page waits for this script.
lovia.ready.then(() => loadMarks().catch(() => {}));
lovia.on('lifecycle', ({ event, data }) => {
  if (event === 'open') loadMarks().catch(() => {});
  // Messages were cut from a chat's end: mark the bookmarks that went with them.
  const id = event === 'session_rewound' && data.session_id;
  if (id && [...marks.keys()].some((k) => k.startsWith(`${id}\n`))) {
    call(`/ext/bookmarks/rewound/${encodeURIComponent(id)}`, 'POST')
      .then(() => changed())
      .catch(() => {});
  }
});

// ----------------------------------------------------------------- action -

lovia.registerMessageAction('bookmark', {
  label: t('action'),
  icon: BOOKMARK,
  // A message is named once its run has finished.
  when: (msg) => msg.sessionId !== null && msg.entry !== null,
  pressed: (msg) => marks.has(keyOf(msg.sessionId, msg.ref, msg.role)),
  async run(msg) {
    const id = marks.get(keyOf(msg.sessionId, msg.ref, msg.role));
    const which = { session_id: msg.sessionId, ref: msg.ref, role: msg.role };
    if (id) {
      await call(`${API}/${encodeURIComponent(id)}`, 'DELETE');
      unmark(which);
      return;
    }
    mark(await call(API, 'POST', { ...which, ...msg.entry, text: msg.text }));
  },
});

// ------------------------------------------------------------------- page -

const locale = () => (lovia.state.lang === 'zh' ? 'zh-CN' : lovia.state.lang || 'en');

function ago(seconds) {
  const rtf = new Intl.RelativeTimeFormat(locale(), { numeric: 'auto' });
  const passed = Date.now() / 1000 - seconds;
  const steps = [
    [3600, 60, 'minute'],
    [86400, 3600, 'hour'],
    [7 * 86400, 86400, 'day'],
    [30 * 86400, 7 * 86400, 'week'],
    [365 * 86400, 30 * 86400, 'month'],
  ];
  if (passed < 60) return rtf.format(0, 'second');
  for (const [below, unit, name] of steps) {
    if (passed < below) return rtf.format(-Math.round(passed / unit), name);
  }
  return rtf.format(-Math.round(passed / (365 * 86400)), 'year');
}

const listing = () => call('/ext/bookmarks/listing');

function open(b) {
  if (b.gone === 'chat') return;
  // An entry the chat no longer has just opens the chat.
  lovia.openChat(b.session_id, { entry: { run: b.run, index: b.index } });
}

function Note({ b, editing, onSave, onCancel }) {
  const input = useRef(null);
  const settled = useRef(false); // Enter or Escape, then the blur of leaving
  useEffect(() => {
    settled.current = false;
    if (editing) input.current?.focus();
  }, [editing]);
  if (!editing) return b.note ? html`<div class="bookmarks-note">${b.note}</div>` : null;
  const settle = (fn) => {
    if (settled.current) return;
    settled.current = true;
    fn();
  };
  const save = () => settle(() => onSave(b, input.current.value.trim()));
  const keys = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      save();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      settle(onCancel);
    }
  };
  return html`<input
    class="bookmarks-note-input"
    ref=${input}
    maxlength="500"
    value=${b.note}
    placeholder=${t('addNote')}
    aria-label=${t('note')}
    onClick=${(e) => e.stopPropagation()}
    onKeyDown=${keys}
    onBlur=${save}
  />`;
}

function Row({ b, editing, onNote, onSave, onCancel, onRemove }) {
  const title = b.title || t('untitled');
  const keys = (e) => {
    if (e.target === e.currentTarget && e.key === 'Enter') open(b);
  };
  const only = (fn) => (e) => {
    e.stopPropagation();
    fn(b);
  };
  return html`<li
    class=${`bookmarks-row${b.gone ? ` gone gone-${b.gone}` : ''}`}
    tabindex="0"
    data-id=${b.id}
    onClick=${() => open(b)}
    onKeyDown=${keys}
  >
    <div class="bookmarks-main">
      <div class="bookmarks-text">${b.excerpt || '…'}</div>
      <${Note} b=${b} editing=${editing} onSave=${onSave} onCancel=${onCancel} />
      <div class="bookmarks-src">
        ${icon.chat()}
        <span class="bookmarks-chat">${title}</span>
        <span>· ${b.role === 'user' ? t('you') : t('assistant')}</span>
        <span>· ${ago(b.created_at)}</span>
        ${b.gone && html`<span class="bookmarks-gone">${t(`gone.${b.gone}`)}</span>`}
      </div>
    </div>
    <div class="bookmarks-actions">
      <button type="button" class="bookmarks-icon" aria-label=${t('note')} title=${t('note')} onClick=${only(onNote)}>
        ${icon.pen()}
      </button>
      <button
        type="button"
        class="bookmarks-icon"
        aria-label=${t('remove')}
        title=${t('remove')}
        onClick=${only(onRemove)}
      >${icon.trash()}</button>
    </div>
  </li>`;
}

function Page({ first }) {
  const [items, setItems] = useState(first);
  const [editing, setEditing] = useState(null);
  const reload = useCallback(async () => setItems(await listing()), []);
  useEffect(() => {
    changed = () => reload().catch(() => {});
    const off = lovia.on('lifecycle', ({ event }) => {
      if (['open', 'session_deleted', 'session_retitled'].includes(event)) changed();
    });
    return () => {
      off();
      changed = () => {};
    };
  }, [reload]);

  const change = async (fn) => {
    try {
      await fn();
    } catch (err) {
      lovia.toast(err.message, { type: 'error' });
    }
    await reload().catch(() => {});
  };
  const item = (b) => `${API}/${encodeURIComponent(b.id)}`;
  const actions = {
    onNote: (b) => setEditing(b.id),
    onCancel: () => setEditing(null),
    onSave: (b, note) => {
      setEditing(null);
      if (note !== b.note) change(() => call(item(b), 'PATCH', { note }));
    },
    onRemove: (b) =>
      change(async () => {
        await call(item(b), 'DELETE');
        unmark(b);
        lovia.toast(t('removed'), {
          action: {
            label: t('undo'),
            run: () => change(async () => mark(await call(`${API}/restore`, 'POST', b))),
          },
        });
      }),
  };

  return html`<div class="bookmarks">
    <div class="bookmarks-head">
      <h1>${t('title')}</h1>
      ${items.length > 0 && html`<p>${t('sub', { n: items.length })}</p>`}
    </div>
    ${items.length === 0
      ? html`<div class="bookmarks-empty">
          <div class="bookmarks-empty-ring">${icon.bookmark()}</div>
          <h2>${t('empty.title')}</h2>
          <p>${t('empty.body')}</p>
        </div>`
      : html`<ul class="bookmarks-list">
          ${items.map(
            (b) => html`<${Row} key=${b.id} b=${b} editing=${editing === b.id} ...${actions} />`,
          )}
        </ul>`}
  </div>`;
}

lovia.registerView('bookmarks', {
  title: t('title'),
  nav: { icon: BOOKMARK },
  async render(el) {
    // Loaded here, so a failure shows the view's own notice.
    const first = await listing();
    render(html`<${Page} first=${first} />`, el);
    return () => render(null, el);
  },
});
