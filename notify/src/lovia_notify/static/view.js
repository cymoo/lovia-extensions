// The Notifications page: which events push to the phone, through which
// channels, and the address the push links back to.
import { html, render, useState } from './ui.js';

const { lovia } = window;
const API = '/ext/notify';
const SECRET = { ntfy: 'token', bark: 'key', webhook: 'url' };

lovia.addMessages('en', {
  'notify.title': 'Notifications',
  'notify.sub': 'A push to your phone when the assistant needs you.',
  'notify.when': 'Notify me when',
  'notify.finished': 'A reply is ready',
  'notify.failed': 'A run failed',
  'notify.waiting': 'The assistant waits for you',
  'notify.waitingHint': 'An approval or a question',
  'notify.min': 'Skip quick runs',
  'notify.minHint': 'Runs shorter than this stay quiet; an approval waits this long first. 0 sends every time.',
  'notify.seconds': 'seconds',
  'notify.to': 'Send to',
  'notify.ntfyHint': 'Android and iOS: the ntfy app',
  'notify.barkHint': 'iPhone: the Bark app',
  'notify.webhookHint': 'A JSON POST to your own URL',
  'notify.server': 'Server',
  'notify.topic': 'Topic',
  'notify.topicHint': 'Subscribe to it in the ntfy app. Anyone who knows it can read it: keep it hard to guess.',
  'notify.token': 'Access token',
  'notify.tokenHint': 'Only for a server that asks you to sign in.',
  'notify.optional': 'Optional',
  'notify.key': 'Device key',
  'notify.keyHint': 'In the Bark app: the part after api.day.app/ in its example URL.',
  'notify.url': 'URL',
  'notify.urlHint': 'Gets JSON with event, title, body, chat_id and url. Relay it to Server酱, PushPlus or a group bot.',
  'notify.saved': 'Saved {mask}: type to replace',
  'notify.test': 'Send test',
  'notify.sent': 'Sent. Check your phone.',
  'notify.notSent': 'Not sent: {error}',
  'notify.lastFailed': 'The last notice was not sent: {error}',
  'notify.link': 'Link back',
  'notify.address': 'lovia address',
  'notify.addressHint': 'Where your phone reaches lovia: a LAN or tunnel address. Empty: no link.',
  'notify.save': 'Save',
  'notify.didSave': 'Saved',
  'notify.saveFailed': 'Could not save',
  'notify.loadFailed': 'Could not load the settings',
  'notify.unsaved': 'Unsaved changes',
  'notify.problem.address': 'The lovia address must start with http:// or https://',
  'notify.problem.ntfy_server': 'The ntfy server must start with http:// or https://',
  'notify.problem.ntfy_topic': 'The ntfy topic is 1–64 letters, digits, - or _',
  'notify.problem.bark_server': 'The Bark server must start with http:// or https://',
  'notify.problem.bark_key': 'Add the Bark device key',
  'notify.problem.webhook_url': 'Add a webhook URL that starts with http:// or https://',
});
lovia.addMessages('zh', {
  'notify.title': '通知',
  'notify.sub': '助手需要你的时候，推送到手机。',
  'notify.when': '这些时候通知我',
  'notify.finished': '回答好了',
  'notify.failed': '运行出错',
  'notify.waiting': '助手在等你',
  'notify.waitingHint': '要你同意，或者回答问题',
  'notify.min': '跳过很快结束的',
  'notify.minHint': '短于这个时长的不通知；要你同意时，先等这么久。填 0 每次都发。',
  'notify.seconds': '秒',
  'notify.to': '发到',
  'notify.ntfyHint': 'Android 和 iOS：ntfy App',
  'notify.barkHint': 'iPhone：Bark App',
  'notify.webhookHint': '向你自己的地址发 JSON POST',
  'notify.server': '服务器',
  'notify.topic': '主题',
  'notify.topicHint': '在 ntfy App 里订阅它。知道主题的人都能收到，别用好猜的。',
  'notify.token': '访问令牌',
  'notify.tokenHint': '只有要登录的服务器才需要。',
  'notify.optional': '可不填',
  'notify.key': '设备 Key',
  'notify.keyHint': '在 Bark App 里：示例地址中 api.day.app/ 后面那段。',
  'notify.url': '地址',
  'notify.urlHint': '收到含 event、title、body、chat_id、url 的 JSON。可自己转发给 Server酱、PushPlus 或群机器人。',
  'notify.saved': '已保存 {mask}，输入新的可替换',
  'notify.test': '发条测试',
  'notify.sent': '已发出，看看手机。',
  'notify.notSent': '没发出：{error}',
  'notify.lastFailed': '上一条通知没发出：{error}',
  'notify.link': '点开回到对话',
  'notify.address': 'lovia 地址',
  'notify.addressHint': '手机能访问 lovia 的地址：局域网或内网穿透地址。不填就不带链接。',
  'notify.save': '保存',
  'notify.didSave': '已保存',
  'notify.saveFailed': '没能保存',
  'notify.loadFailed': '没能读取设置',
  'notify.unsaved': '有改动未保存',
  'notify.problem.address': 'lovia 地址要以 http:// 或 https:// 开头',
  'notify.problem.ntfy_server': 'ntfy 服务器要以 http:// 或 https:// 开头',
  'notify.problem.ntfy_topic': 'ntfy 主题是 1–64 个字母、数字、- 或 _',
  'notify.problem.bark_server': 'Bark 服务器要以 http:// 或 https:// 开头',
  'notify.problem.bark_key': '填上 Bark 的设备 Key',
  'notify.problem.webhook_url': '填上以 http:// 或 https:// 开头的 webhook 地址',
});
const t = (key, params) => lovia.t(`notify.${key}`, params);
// The words lovia adds to a notice ("Done", "Approve …?") go in the page's.
const lang = () => lovia.state.lang || 'en';

// ------------------------------------------------------------------ state -

/** The form's own copy of the saved settings: a secret is null (keep the
 *  saved one) until something is typed in its place. */
const editable = (saved) => {
  const out = structuredClone(saved);
  for (const [channel, field] of Object.entries(SECRET)) out[channel][field] = null;
  return out;
};

const withValue = (obj, path, value) => {
  const [head, ...rest] = path;
  return { ...obj, [head]: rest.length ? withValue(obj[head], rest, value) : value };
};

const randomTopic = () => {
  const bytes = crypto.getRandomValues(new Uint8Array(9));
  return `lovia-${Array.from(bytes, (b) => 'abcdefghijkmnpqrstuvwxyz23456789'[b % 32]).join('')}`;
};

async function call(path, method, body) {
  const res = await lovia.fetch(`${API}${path}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (res.ok) return data;
  const code = data?.detail?.problem;
  throw new Error(code ? t(`problem.${code}`) : t('saveFailed'));
}

// ------------------------------------------------------------- components -

function Switch({ on, onChange }) {
  return html`<button
    type="button"
    role="switch"
    class="lv-switch"
    aria-checked=${on ? 'true' : 'false'}
    onClick=${() => onChange(!on)}
  >
    <span class="lv-switch-knob" />
  </button>`;
}

/** A row of a card: what it is on the left, its control on the right. A
 *  click anywhere on a switch's row flips it, as in lovia's Settings. */
function Row({ label, hint, children }) {
  return html`<label class="notify-row">
    <span class="notify-row-text">
      <span class="notify-label">${label}</span>
      ${hint && html`<span class="notify-hint">${hint}</span>`}
    </span>
    ${children}
  </label>`;
}

function Field({ label, hint, aside, children }) {
  return html`<div class="notify-field">
    <label>
      <span class="notify-field-head">
        <span class="notify-field-label">${label}</span>
        ${aside && html`<span class="notify-field-aside">${aside}</span>`}
      </span>
      ${children}
    </label>
    ${hint && html`<span class="notify-hint">${hint}</span>`}
  </div>`;
}

function Text({ value, onInput, placeholder, secret, mono }) {
  return html`<input
    class=${`notify-input${mono ? ' mono' : ''}`}
    type=${secret ? 'password' : 'text'}
    value=${value ?? ''}
    placeholder=${placeholder}
    autocomplete="off"
    spellcheck=${false}
    onInput=${(e) => onInput(e.currentTarget.value)}
  />`;
}

function Secret({ channel, draft, saved, set, mono = true }) {
  const field = SECRET[channel];
  const mask = saved[channel][field];
  return html`<${Text}
    secret=${field !== 'url'}
    mono=${mono}
    value=${draft[channel][field]}
    placeholder=${mask ? t('saved', { mask }) : ''}
    onInput=${(v) => set([channel, field], v === '' && mask ? null : v)}
  />`;
}

function Channel({ id, name, hint, draft, last, set, children }) {
  const [result, setResult] = useState(null); // { ok, text } of the last test here
  const [testing, setTesting] = useState(false);
  const on = draft[id].on;
  const test = async () => {
    setTesting(true);
    try {
      const out = await call('/test', 'POST', { channel: id, settings: { ...draft, lang: lang() } });
      setResult(out.error ? { ok: false, text: t('notSent', { error: out.error }) } : { ok: true, text: t('sent') });
    } catch (err) {
      setResult({ ok: false, text: err.message });
    }
    setTesting(false);
  };
  const failed = !result && last?.error;
  return html`<section class=${`notify-card notify-channel${on ? ' on' : ''}`} data-channel=${id}>
    <${Row} label=${name} hint=${hint}>
      <${Switch} on=${on} onChange=${(v) => set([id, 'on'], v)} />
    <//>
    ${on &&
    html`<div class="notify-channel-body">
      ${children}
      <div class="notify-test">
        <button type="button" class="notify-btn" disabled=${testing} onClick=${test}>${t('test')}</button>
        ${result && html`<span class=${result.ok ? 'notify-ok' : 'notify-error'} role="status">${result.text}</span>`}
        ${failed && html`<span class="notify-error">${t('lastFailed', { error: last.error })}</span>`}
      </div>
    </div>`}
  </section>`;
}

function Page({ initial }) {
  const [saved, setSaved] = useState(initial.settings);
  const [draft, setDraft] = useState(() => editable(initial.settings));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const set = (path, value) => {
    setError(null);
    setDraft((d) => {
      let next = withValue(d, path, value);
      // A fresh ntfy channel gets a topic nobody guesses.
      if (path.join('.') === 'ntfy.on' && value && !next.ntfy.topic) {
        next = withValue(next, ['ntfy', 'topic'], randomTopic());
      }
      return next;
    });
  };
  const dirty = JSON.stringify(draft) !== JSON.stringify(editable(saved));
  const save = async (event) => {
    event.preventDefault();
    setSaving(true);
    try {
      const out = await call('/settings', 'PUT', { ...draft, lang: lang() });
      setSaved(out.settings);
      setDraft(editable(out.settings));
      lovia.toast(t('didSave'));
    } catch (err) {
      setError(err.message);
    }
    setSaving(false);
  };
  const shared = { draft, saved, set };
  const here = /^(localhost|127\.|\[::1\])/.test(location.host) ? 'http://192.168.1.5:5683' : location.origin;

  return html`<form class="notify" onSubmit=${save}>
    <header class="notify-head">
      <h1>${t('title')}</h1>
      <p>${t('sub')}</p>
    </header>

    <h2>${t('when')}</h2>
    <section class="notify-card">
      ${['finished', 'failed', 'waiting'].map(
        (event) => html`<${Row} label=${t(event)} hint=${event === 'waiting' ? t('waitingHint') : null}>
          <${Switch} on=${draft.events[event]} onChange=${(v) => set(['events', event], v)} />
        <//>`,
      )}
      <${Row} label=${t('min')} hint=${t('minHint')}>
        <span class="notify-seconds">
          <input
            class="notify-input"
            type="number"
            min="0"
            max="86400"
            step="5"
            value=${draft.min_seconds}
            onInput=${(e) => set(['min_seconds'], Math.max(0, Math.round(Number(e.currentTarget.value) || 0)))}
          />
          ${t('seconds')}
        </span>
      <//>
    </section>

    <h2>${t('to')}</h2>
    <${Channel} id="ntfy" name="ntfy" hint=${t('ntfyHint')} last=${initial.last.ntfy} ...${shared}>
      <${Field} label=${t('topic')} hint=${t('topicHint')}>
        <${Text} mono value=${draft.ntfy.topic} onInput=${(v) => set(['ntfy', 'topic'], v.trim())} />
      <//>
      <${Field} label=${t('server')}>
        <${Text} value=${draft.ntfy.server} onInput=${(v) => set(['ntfy', 'server'], v.trim())} />
      <//>
      <${Field} label=${t('token')} aside=${t('optional')} hint=${t('tokenHint')}>
        <${Secret} channel="ntfy" ...${shared} />
      <//>
    <//>
    <${Channel} id="bark" name="Bark" hint=${t('barkHint')} last=${initial.last.bark} ...${shared}>
      <${Field} label=${t('key')} hint=${t('keyHint')}>
        <${Secret} channel="bark" ...${shared} />
      <//>
      <${Field} label=${t('server')}>
        <${Text} value=${draft.bark.server} onInput=${(v) => set(['bark', 'server'], v.trim())} />
      <//>
    <//>
    <${Channel} id="webhook" name="Webhook" hint=${t('webhookHint')} last=${initial.last.webhook} ...${shared}>
      <${Field} label=${t('url')} hint=${t('urlHint')}>
        <${Secret} channel="webhook" mono=${false} ...${shared} />
      <//>
    <//>

    <h2>${t('link')}</h2>
    <section class="notify-card notify-pad">
      <${Field} label=${t('address')} hint=${t('addressHint')}>
        <${Text} value=${draft.address} placeholder=${here} onInput=${(v) => set(['address'], v.trim())} />
      <//>
    </section>

    <footer class="notify-bar">
      ${error ? html`<span class="notify-error" role="alert">${error}</span>` : dirty && html`<span class="notify-hint">${t('unsaved')}</span>`}
      <button type="submit" class="notify-btn primary" disabled=${!dirty || saving}>${t('save')}</button>
    </footer>
  </form>`;
}

const NAV_ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>';

lovia.registerView('notify', {
  title: t('title'),
  // A setup page, opened once in a while: under the sidebar's More.
  nav: { icon: NAV_ICON, pinned: false },
  async render(el) {
    const res = await lovia.fetch(`${API}/settings`);
    if (!res.ok) throw new Error(t('loadFailed'));
    render(html`<${Page} initial=${await res.json()} />`, el);
    return () => render(null, el);
  },
});
