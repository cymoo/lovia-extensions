// The Run inspector: what the model was sent on each call of a chat's runs,
// against the call before it; and the message action that opens it at a
// message's call.
import { html, render, useCallback, useEffect, useRef, useState } from './ui.js';

const { lovia } = window;
const API = '/ext/inspector';

lovia.addMessages('en', {
  'inspector.title': 'Run inspector',
  'inspector.action': 'Inspect',
  'inspector.untitled': 'Untitled chat',
  'inspector.more': 'More',
  'inspector.pause': 'Pause recording',
  'inspector.resume': 'Resume recording',
  'inspector.clear': 'Clear this chat’s record',
  'inspector.cleared': 'Record cleared',
  'inspector.kept': '{used} of {cap} used · kept {days} days',
  'inspector.failed': 'Could not load the record',
  'inspector.note': 'Records what each model call is sent, on this machine only, for {days} days.',
  'inspector.paused': 'Recording is paused.',
  'inspector.noChat': 'Open a chat, then click Inspect under one of its messages.',
  'inspector.empty.title': 'Nothing recorded for this chat',
  'inspector.empty.body': 'Send a message: each model call it takes shows up here.',
  'inspector.you': 'You: {text}',
  'inspector.thisRun': 'This run',
  'inspector.head': '“{label}” · call {n}',
  'inspector.headBare': 'Call {n}',
  'inspector.openChat': 'Show in chat',
  'inspector.calls': 'Model calls',
  'inspector.status.running': 'Running',
  'inspector.status.overflow': 'Over the window',
  'inspector.status.failed': 'Failed',
  'inspector.status.cancelled': 'Stopped',
  'inspector.status.cut': 'Cut off',
  'inspector.status.suspended': 'Waiting for you',
  'inspector.flag.cache': 'cache missed',
  'inspector.flag.length': 'answer cut short',
  'inspector.flag.overflow': 'over the window',
  'inspector.flag.retry': 'retried',
  'inspector.flag.failed': 'failed',
  'inspector.bar': 'Input {input} · cached {cached} ({share}) · {took}',
  'inspector.barWindow': 'Input {input} of a {window} window · cached {cached} ({share}) · {took}',
  'inspector.approval.approve': '{name} allowed',
  'inspector.approval.auto': '{name} allowed by a saved rule',
  'inspector.approval.deny': '{name} denied',
  'inspector.approval.cancel': '{name} cancelled',
  'inspector.approval.superseded': '{name} skipped',
  'inspector.approval.pending': '{name} awaits approval',
  'inspector.compacted': 'Compacted {before}→{after}',
  'inspector.compactedBare': 'Compacted',
  'inspector.rejected': 'Input rejected: {reason}',
  'inspector.m.input': 'Input {n}',
  'inspector.m.cache': 'Cached {p}',
  'inspector.m.output': 'Output {n}',
  'inspector.m.window': 'Context {p}',
  'inspector.seconds': '{n} s',
  'inspector.m.retry': 'Retried {n}× ({why})',
  'inspector.banner.cache': 'The cache missed',
  'inspector.banner.cachePart': 'The cache covered only {p}',
  'inspector.banner.from': 'From entry {n} on it differs from the call before. {what}',
  'inspector.banner.why': '{what}: {why}.',
  'inspector.why.compaction': 'a compaction replaced {n} entries',
  'inspector.why.compaction.one': 'a compaction replaced 1 entry',
  'inspector.why.view': '{n} earlier entries are no longer sent',
  'inspector.why.view.one': '1 earlier entry is no longer sent',
  'inspector.why.system': 'the system prompt changed',
  'inspector.why.tools': 'the tools changed',
  'inspector.why.model': 'the model changed',
  'inspector.why.idle': '{n} minutes passed since the call before',
  'inspector.why.idle.one': '1 minute passed since the call before',
  'inspector.why.none': '{what}, though the request starts as the call before did.',
  'inspector.banner.length': 'The answer was cut off at max_tokens.',
  'inspector.banner.overflow': 'This request was over the model’s window; it was compacted and sent again.',
  'inspector.banner.overflowEnd': 'This request was over the model’s window, and the run failed there.',
  'inspector.unrecorded': 'The calls for that message were not recorded: it was sent before the inspector was installed, while recording was paused, more than {days} days ago, or its record was cleared. Pick a call on the left.',
  'inspector.deleted': 'This chat was deleted.',
  'inspector.banner.failed': 'The call failed: {error}',
  'inspector.sent': 'Sent · since the call before',
  'inspector.sentFirst': 'Sent',
  'inspector.system': 'System prompt',
  'inspector.tools': '{n} tools',
  'inspector.tools.one': '1 tool',
  'inspector.schemas': 'Show schemas',
  'inspector.tag.same': 'unchanged',
  'inspector.tag.changed': 'changed',
  'inspector.tag.once': 'this call only',
  'inspector.same': '{n} entries unchanged since the call before',
  'inspector.same.one': '1 entry unchanged since the call before',
  'inspector.earlier': '{n} earlier entries',
  'inspector.earlier.one': '1 earlier entry',
  'inspector.dropped': '{n} earlier entries no longer sent',
  'inspector.dropped.one': '1 earlier entry no longer sent',
  'inspector.expand': 'Show',
  'inspector.collapse': 'Hide unchanged',
  'inspector.kind.by.user': 'Your message',
  'inspector.kind.by.agent': 'The task it was given',
  'inspector.kind.by.subagent': 'A task’s report',
  'inspector.kind.by.scheduler': 'A scheduled instruction',
  'inspector.kind.by.runtime': 'A prompt from lovia',
  'inspector.kind.other': 'Message ({name})',
  'inspector.kind.assistant': 'The model’s reply',
  'inspector.kind.reasoning': 'The model’s thinking',
  'inspector.kind.tool_call': 'Call to {name}',
  'inspector.kind.tool_result': 'Result of {name}',
  'inspector.kind.tool': 'a tool',
  'inspector.kind.summary': 'Summary, in place of entries {from}–{to}',
  'inspector.kind.summaryCost': 'Summary, in place of entries {from}–{to} · cost {n} tokens',
  'inspector.kind.trimmed': '{what}, trimmed',
  'inspector.kind.reminder': 'Reminder',
  'inspector.kind.entry': 'Entry',
  'inspector.chars': '{n} chars',
  'inspector.chars.one': '1 char',
  'inspector.showAll': 'Show all',
  'inspector.gone': 'No longer kept',
  'inspector.truncated': 'Too long to keep whole: its start and end, of {n} bytes.',
  'inspector.noText': '(no text)',
  'inspector.image': '[image {type} · {n} bytes]',
  'inspector.file': '[file {name} · {n} bytes]',
  'inspector.returned': 'The model returned {what}',
  'inspector.returnedWhy': 'The model returned {what} · ended: {why}',
  'inspector.ret.calls': '{n} tool calls',
  'inspector.ret.calls.one': '1 tool call',
  'inspector.ret.text': '{n} chars of text',
  'inspector.ret.text.one': '1 char of text',
  'inspector.ret.and': ' and ',
  'inspector.ret.nothing': 'nothing',
  'inspector.finish.stop': 'normally',
  'inspector.finish.length': 'cut at max_tokens',
  'inspector.finish.tools': 'to call tools',
  'inspector.noReturn.running': 'Waiting for the model…',
  'inspector.noReturn.overflow': 'Nothing came back: the request was over the window.',
  'inspector.noReturn.failed': 'Nothing came back: the call failed.',
  'inspector.noReturn.cancelled': 'Stopped before the model answered.',
  'inspector.noReturn.cut': 'Cut off before the model answered.',
  'inspector.noReturn.suspended': 'The run paused here to wait for you.',
});
lovia.addMessages('zh', {
  'inspector.title': '运行检查',
  'inspector.action': '检查',
  'inspector.untitled': '未命名对话',
  'inspector.more': '更多',
  'inspector.pause': '暂停记录',
  'inspector.resume': '继续记录',
  'inspector.clear': '清除这个对话的记录',
  'inspector.cleared': '已清除记录',
  'inspector.kept': '占用 {used} / {cap} · 保留 {days} 天',
  'inspector.failed': '没能读取记录',
  'inspector.note': '会记下每次模型调用发出的内容，只存在这台机器上，保留 {days} 天。',
  'inspector.paused': '记录已暂停。',
  'inspector.noChat': '先打开一个对话，再点某条消息下的「检查」。',
  'inspector.empty.title': '这个对话还没有记录',
  'inspector.empty.body': '发一条消息，它用到的每次模型调用都会出现在这里。',
  'inspector.you': '你：{text}',
  'inspector.thisRun': '这次运行',
  'inspector.head': '“{label}” · 第 {n} 次调用',
  'inspector.headBare': '第 {n} 次调用',
  'inspector.openChat': '在对话中查看',
  'inspector.calls': '模型调用',
  'inspector.status.running': '进行中',
  'inspector.status.overflow': '超出窗口',
  'inspector.status.failed': '失败',
  'inspector.status.cancelled': '已停止',
  'inspector.status.cut': '已中断',
  'inspector.status.suspended': '在等你',
  'inspector.flag.cache': '缓存没有命中',
  'inspector.flag.length': '回答被截断',
  'inspector.flag.overflow': '超出窗口',
  'inspector.flag.retry': '重试过',
  'inspector.flag.failed': '失败',
  'inspector.bar': '输入 {input} · 缓存 {cached}（{share}）· {took}',
  'inspector.barWindow': '输入 {input}，窗口 {window} · 缓存 {cached}（{share}）· {took}',
  'inspector.approval.approve': '{name} 已允许',
  'inspector.approval.auto': '{name} 按已存规则允许',
  'inspector.approval.deny': '{name} 已拒绝',
  'inspector.approval.cancel': '{name} 已取消',
  'inspector.approval.superseded': '{name} 已跳过',
  'inspector.approval.pending': '{name} 等待批准',
  'inspector.compacted': '压缩 {before}→{after}',
  'inspector.compactedBare': '压缩',
  'inspector.rejected': '输入被拒绝：{reason}',
  'inspector.m.input': '输入 {n}',
  'inspector.m.cache': '缓存 {p}',
  'inspector.m.output': '输出 {n}',
  'inspector.m.window': '上下文 {p}',
  'inspector.seconds': '{n} 秒',
  'inspector.m.retry': '重试 {n} 次（{why}）',
  'inspector.banner.cache': '缓存没有命中',
  'inspector.banner.cachePart': '缓存只命中了 {p}',
  'inspector.banner.from': '从第 {n} 条起与上一次不同，{what}',
  'inspector.banner.why': '{what}：{why}。',
  'inspector.why.compaction': '压缩替换了 {n} 条',
  'inspector.why.view': '之前的 {n} 条不再发送',
  'inspector.why.system': '系统提示变了',
  'inspector.why.tools': '工具变了',
  'inspector.why.model': '换了模型',
  'inspector.why.idle': '距上一次调用已过 {n} 分钟',
  'inspector.why.none': '{what}，但发送内容的开头与上一次相同。',
  'inspector.banner.length': '回答在 max_tokens 处被截断。',
  'inspector.banner.overflow': '这次请求超出了模型窗口，随后压缩重发。',
  'inspector.banner.overflowEnd': '这次请求超出了模型窗口，运行在这里失败了。',
  'inspector.unrecorded': '这条消息的调用没有记录：它发在安装运行检查之前、暂停记录期间，已超过 {days} 天，或者记录被清除了。可以在左边选一次调用。',
  'inspector.deleted': '这个对话已删除。',
  'inspector.banner.failed': '这次调用失败了：{error}',
  'inspector.sent': '发送内容 · 与上一次相比',
  'inspector.sentFirst': '发送内容',
  'inspector.system': '系统提示',
  'inspector.tools': '工具 {n} 个',
  'inspector.schemas': '显示全部',
  'inspector.tag.same': '未变',
  'inspector.tag.changed': '已变',
  'inspector.tag.once': '仅本次',
  'inspector.same': '{n} 条与上一次相同',
  'inspector.earlier': '之前的 {n} 条',
  'inspector.dropped': '之前的 {n} 条不再发送',
  'inspector.expand': '展开',
  'inspector.collapse': '收起未变的',
  'inspector.kind.by.user': '你的消息',
  'inspector.kind.by.agent': '交给它的任务',
  'inspector.kind.by.subagent': '后台任务的报告',
  'inspector.kind.by.scheduler': '定时指令',
  'inspector.kind.by.runtime': 'lovia 写的提示',
  'inspector.kind.other': '消息（{name}）',
  'inspector.kind.assistant': '模型的回复',
  'inspector.kind.reasoning': '模型的思考',
  'inspector.kind.tool_call': '调用 {name}',
  'inspector.kind.tool_result': '{name} 的结果',
  'inspector.kind.tool': '工具',
  'inspector.kind.summary': '摘要，替换第 {from}–{to} 条',
  'inspector.kind.summaryCost': '摘要，替换第 {from}–{to} 条 · 花了 {n} token',
  'inspector.kind.trimmed': '{what}（已裁剪）',
  'inspector.kind.reminder': '提醒',
  'inspector.kind.entry': '条目',
  'inspector.chars': '{n} 字',
  'inspector.showAll': '显示全部',
  'inspector.gone': '已过保留期',
  'inspector.truncated': '内容太长，只保留了头尾（共 {n} 字节）。',
  'inspector.noText': '（没有文本）',
  'inspector.image': '[图片 {type} · {n} 字节]',
  'inspector.file': '[文件 {name} · {n} 字节]',
  'inspector.returned': '模型返回{what}',
  'inspector.returnedWhy': '模型返回{what} · 结束：{why}',
  'inspector.ret.calls': ' {n} 个工具调用',
  'inspector.ret.text': ' {n} 字文本',
  'inspector.ret.and': '和',
  'inspector.ret.nothing': '空内容',
  'inspector.finish.stop': '正常',
  'inspector.finish.length': '在 max_tokens 处截断',
  'inspector.finish.tools': '调用工具',
  'inspector.noReturn.running': '在等模型返回…',
  'inspector.noReturn.overflow': '没有返回：请求超出了模型窗口。',
  'inspector.noReturn.failed': '没有返回：调用失败了。',
  'inspector.noReturn.cancelled': '模型返回前就停止了。',
  'inspector.noReturn.cut': '模型返回前就中断了。',
  'inspector.noReturn.suspended': '运行停在这里等你。',
});
const t = (key, params) => lovia.t(`inspector.${key}`, params);
// English says one of a thing differently: `key.one`, for these.
const ONE = new Set(['chars', 'tools', 'same', 'earlier', 'dropped', 'ret.calls', 'ret.text', 'why.compaction', 'why.view', 'why.idle']);
const tn = (key, n, params) =>
  t(n === 1 && ONE.has(key) && lovia.state.lang !== 'zh' ? `${key}.one` : key, { ...params, n: exact(n) });

// A magnifier over brackets.
const ICON =
  '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 4H4v16h3M17 4h3v6"/><circle cx="13" cy="13" r="3.5"/><path d="m15.6 15.6 4.4 4.4"/></svg>';

// ---------------------------------------------------------------- numbers -

const locale = () => (lovia.state.lang === 'zh' ? 'zh-CN' : lovia.state.lang || 'en');
const exact = (n) => new Intl.NumberFormat(locale()).format(n ?? 0);
const compact = (n) =>
  new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: n < 1e4 ? 0 : 1 }).format(n ?? 0).toLowerCase();
const percent = (part, whole) =>
  new Intl.NumberFormat(locale(), { style: 'percent', maximumFractionDigits: 0 }).format(whole ? part / whole : 0);
const seconds = (s) =>
  t('seconds', { n: new Intl.NumberFormat(locale(), { maximumFractionDigits: s < 10 ? 1 : 0 }).format(s) });
function megabytes(bytes) {
  const mb = bytes / 1048576;
  if (mb < 1) return `${Math.round(bytes / 1024)} KB`;
  return `${new Intl.NumberFormat(locale(), { maximumFractionDigits: mb < 10 ? 1 : 0 }).format(mb)} MB`;
}

// -------------------------------------------------------------------- api -

const enc = encodeURIComponent;
async function call(path, method = 'GET', body = undefined) {
  const init = { method };
  if (body !== undefined) {
    init.headers = { 'content-type': 'application/json' };
    init.body = JSON.stringify(body);
  }
  const res = await lovia.fetch(API + path, init);
  if (!res.ok) throw Object.assign(new Error(t('failed')), { status: res.status });
  return res.status === 204 ? null : res.json();
}

// ----------------------------------------------------------------- action -

lovia.registerMessageAction('inspector', {
  label: t('action'),
  icon: ICON,
  // A message has a place in the chat's record once its run has finished.
  when: (msg) => msg.sessionId !== null && msg.entry !== null,
  run: (msg) => lovia.openView(`inspector/${enc(msg.sessionId)}/${enc(msg.entry.run)}/${msg.entry.index}`),
});

// ------------------------------------------------------------ the left column -

const callsOf = (list) => list.groups.flatMap((g) => g.items.filter((i) => i.kind === 'call'));
const groupLabel = (g) => (g.label ? (g.mine ? t('you', { text: g.label }) : g.label) : t('thisRun'));

function barTitle(item) {
  const share = percent(item.cache_read || 0, item.input);
  const params = {
    input: exact(item.input),
    window: exact(item.window),
    cached: exact(item.cache_read),
    share,
    took: seconds(item.took ?? 0),
  };
  return t(item.window ? 'barWindow' : 'bar', params);
}

function CallRow({ item, largest, on, tab, onPick }) {
  const flags = item.flags.map((f) => t(`flag.${f}`)).join(' · ');
  let rest;
  if (item.status === 'ok') {
    // Against the chat's largest request: against a large window all are dots.
    const share = Math.min(1, (item.input || 0) / (largest || 1));
    const cached = item.input ? Math.min(1, (item.cache_read || 0) / item.input) : 0;
    rest = html`<span class="inspector-bar" title=${barTitle(item)}>
      <span class="inspector-bar-fill" style=${`width:${Math.max(share * 100, 3)}%`}>
        <span class="inspector-bar-cached" style=${`width:${cached * 100}%`}></span>
      </span>
    </span>`;
  } else {
    const warn = item.status === 'overflow' || item.status === 'failed';
    rest = html`<span class=${`inspector-call-state${warn ? ' warn' : ''}`}>
      ${item.status === 'running' && html`<span class="inspector-spin"></span>`}${t(`status.${item.status}`)}
    </span>`;
  }
  return html`<button
    type="button"
    class="inspector-call"
    aria-current=${on ? 'true' : undefined}
    tabindex=${tab ? 0 : -1}
    data-call=${item.id}
    data-status=${item.status}
    onClick=${() => onPick(item.id)}
  >
    <span class=${`inspector-dot${flags ? ' on' : ''}`} title=${flags || undefined}></span>
    <span class="inspector-call-n">${item.n}</span>
    ${rest}
  </button>`;
}

function Decision({ item }) {
  let text;
  if (item.kind === 'approval') text = t(`approval.${item.outcome || 'pending'}`, { name: item.name });
  else if (item.kind === 'compaction') {
    text =
      item.before != null && item.after != null
        ? t('compacted', { before: compact(item.before), after: compact(item.after) })
        : t('compactedBare');
  } else text = t('rejected', { reason: item.reason });
  return html`<div class="inspector-decision" title=${text}>${text}</div>`;
}

function Calls({ list, selected, onPick }) {
  const keys = (e) => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    const ids = callsOf(list).map((c) => c.id);
    const next = ids[ids.indexOf(selected) + (e.key === 'ArrowDown' ? 1 : -1)];
    e.preventDefault();
    if (next === undefined) return;
    onPick(next);
    e.currentTarget.querySelector(`[data-call="${next}"]`)?.focus();
  };
  // One stop for Tab: the call picked, or the first while none is.
  const stop = selected ?? callsOf(list)[0]?.id;
  return html`<nav class="inspector-calls" aria-label=${t('calls')} onKeyDown=${keys}>
    ${list.groups.map((g) => {
      const on = g.items.some((i) => i.kind === 'call' && i.id === selected);
      return html`<section key=${g.key} class=${`inspector-group${on ? ' on' : ''}`}>
        <h2 title=${g.label || undefined}>${groupLabel(g)}</h2>
        ${g.items.map((item) =>
          item.kind === 'call'
            ? html`<${CallRow} key=${item.id} item=${item} largest=${list.largest} on=${item.id === selected} tab=${item.id === stop} onPick=${onPick} />`
            : html`<${Decision} item=${item} />`,
        )}
      </section>`;
    })}
  </nav>`;
}

// ----------------------------------------------------------- the right column -

const text = (value) => (typeof value === 'string' ? value : JSON.stringify(value, null, 2));
function partsText(content) {
  if (!Array.isArray(content)) return content || '';
  return content
    .map((p) => {
      if (p.type === 'image' && p.bytes != null) return t('image', { type: p.mime_type || '', n: exact(p.bytes) });
      if (p.type === 'file' && p.bytes != null) return t('file', { name: p.filename || p.mime_type || '', n: exact(p.bytes) });
      return p.text ?? p.url ?? text(p);
    })
    .join('\n');
}
function pretty(json) {
  try {
    return JSON.stringify(JSON.parse(json), null, 2);
  } catch {
    return json;
  }
}
/** A stored entry as the text the model read. */
function bodyText({ kind, body }) {
  if (kind === 'tools') {
    return body
      .map((tool) => {
        const fn = tool.function || tool;
        return [fn.name, fn.description, JSON.stringify(fn.parameters ?? fn.input_schema ?? {})].filter(Boolean).join('\n');
      })
      .join('\n\n');
  }
  if (kind === 'tool_call') return pretty(body.arguments || '');
  if (kind === 'tool_result') return body.parts ? partsText(body.parts) : body.output;
  return partsText(body.content);
}

function Body({ hash }) {
  const [blob, setBlob] = useState(undefined); // null: no longer kept
  const [all, setAll] = useState(false);
  const [long, setLong] = useState(false);
  const pre = useRef(null);
  useEffect(() => {
    let live = true;
    call(`/blobs/${hash}`)
      .then((found) => live && setBlob(found))
      .catch(() => live && setBlob(null));
    return () => (live = false);
  }, [hash]);
  useEffect(() => {
    if (pre.current) setLong(pre.current.scrollHeight > pre.current.clientHeight + 1);
  }, [blob]);
  if (blob === undefined) return null;
  if (blob === null) return html`<div class="inspector-body-gone">${t('gone')}</div>`;
  if (blob.kind === 'tools' && !all) {
    // Their names first: the schemas are long, and rarely what is asked.
    return html`<div class="inspector-body">
      <p class="inspector-names">${blob.body.map((tool) => (tool.function || tool).name).join(', ')}</p>
      <button type="button" class="inspector-link" onClick=${() => setAll(true)}>${t('schemas')}</button>
    </div>`;
  }
  return html`<div class="inspector-body">
    ${blob.body.truncated && html`<div class="inspector-body-note">${t('truncated', { n: exact(blob.body.truncated) })}</div>`}
    <pre ref=${pre} class=${all ? 'all' : ''}>${bodyText(blob) || t('noText')}</pre>
    ${long && !all && html`<button type="button" class="inspector-link" onClick=${() => setAll(true)}>${t('showAll')}</button>`}
  </div>`;
}

const MARKS = { new: '+', replaced: '~', injected: '*' };
// Who wrote a user-role entry, as lovia names them.
const ORIGINS = ['user', 'agent', 'subagent', 'scheduler', 'runtime'];

function rowLabel(row, d) {
  const name = row.name || t('kind.tool');
  let what;
  if (row.kind === 'user') {
    const by = row.name || 'user';
    what = ORIGINS.includes(by) ? t(`kind.by.${by}`) : t('kind.other', { name: by });
  }
  else if (row.kind === 'tool_call' || row.kind === 'tool_result') what = t(`kind.${row.kind}`, { name });
  else what = t(`kind.${['assistant', 'reasoning'].includes(row.kind) ? row.kind : 'entry'}`);
  if (row.state === 'injected') return t('kind.reminder');
  if (row.state !== 'replaced') return what;
  if (row.kind !== 'user' || !d.compaction?.summary) return t('kind.trimmed', { what });
  const span = { from: d.parted.at, to: d.parted.at + d.parted.dropped - 1 };
  const spent = d.compaction.usage && d.compaction.usage.input + d.compaction.usage.output;
  return spent ? t('kind.summaryCost', { ...span, n: exact(spent) }) : t('kind.summary', span);
}

function Row({ mark, label, size, tag, warn, hash, gone, state }) {
  const [open, setOpen] = useState(false);
  return html`<div class=${`inspector-row${open ? ' open' : ''}`} data-state=${state}>
    <button type="button" class="inspector-row-head" aria-expanded=${open ? 'true' : 'false'} disabled=${gone} onClick=${() => setOpen(!open)}>
      <span class="inspector-mark">${mark}</span>
      <span class="inspector-row-label">${label}</span>
      ${tag && html`<span class=${`inspector-tag${warn ? ' warn' : ''}`}>${tag}</span>`}
      <span class="inspector-size">${gone ? t('gone') : size}</span>
    </button>
    ${open && html`<${Body} hash=${hash} />`}
  </div>`;
}

function Sent({ d, expand, setExpand }) {
  const sys = d.system;
  const tools = d.tools;
  const delta = [...(tools.added || []).map((n) => `+${n}`), ...(tools.removed || []).map((n) => `−${n}`)];
  const changed = (flag) => (flag == null ? null : t(flag ? 'tag.changed' : 'tag.same'));
  return html`<section class="inspector-sent">
    <div class="inspector-sent-head">
      <h3>${t(d.first ? 'sentFirst' : 'sent')}</h3>
      ${expand && html`<button type="button" class="inspector-link" onClick=${() => setExpand(false)}>${t('collapse')}</button>`}
    </div>
    ${sys &&
    html`<${Row} key=${sys.hash} state="system" label=${t('system')} size=${tn('chars', sys.size)} tag=${changed(sys.changed)} warn=${sys.changed} hash=${sys.hash} gone=${sys.gone} />`}
    <${Row}
      key=${tools.hash}
      state="tools"
      label=${tn('tools', tools.count ?? 0)}
      tag=${tools.changed && delta.length ? delta.join(' ') : changed(tools.changed)}
      warn=${tools.changed}
      hash=${tools.hash}
      gone=${tools.count == null}
    />
    ${d.rows.map((row, i) => {
      if (row.count != null && !row.hash) {
        const words = html`<span class="inspector-mark">┆</span><span class="inspector-row-label">${tn(row.state, row.count)}</span>`;
        if (row.state === 'dropped') return html`<div class="inspector-fold" data-state="dropped">${words}</div>`;
        return html`<button type="button" class="inspector-fold" data-state=${row.state} onClick=${() => setExpand(true)}>
          ${words}<span class="inspector-fold-open">${t('expand')}</span>
        </button>`;
      }
      return html`<${Row}
        key=${`${i}:${row.hash}`}
        state=${row.state}
        mark=${MARKS[row.state] || ''}
        label=${row.gone ? t('kind.entry') : rowLabel(row, d)}
        size=${row.gone ? '' : tn('chars', row.size)}
        tag=${row.state === 'injected' ? t('tag.once') : null}
        hash=${row.hash}
        gone=${row.gone}
      />`;
    })}
  </section>`;
}

function banners(d) {
  const out = [];
  if (d.status === 'failed') out.push(['danger', t('banner.failed', { error: d.error || '' })]);
  if (d.status === 'overflow') out.push(['warn', t(d.resent ? 'banner.overflow' : 'banner.overflowEnd')]);
  if (d.finish_reason === 'length') out.push(['warn', t('banner.length')]);
  if (d.cache) {
    const read = d.cache_read || 0;
    const what = read ? t('banner.cachePart', { p: percent(read, d.input) }) : t('banner.cache');
    // Every cause that holds, in one sentence.
    const whys = d.cache.why.map((why) => tn(`why.${why}`, why === 'idle' ? Math.round(d.cache.idle / 60) : d.parted?.dropped));
    const list = new Intl.ListFormat(locale(), { type: 'conjunction' }).format(whys);
    const why = whys.length ? t('banner.why', { what, why: list }) : t('why.none', { what });
    const from = d.parted && d.cache.why.some((w) => w === 'compaction' || w === 'view');
    out.push(['warn', from ? t('banner.from', { n: d.parted.at, what: why }) : why]);
  }
  return out;
}

function returned(d) {
  if (d.status !== 'ok') return t(`noReturn.${d.status}`);
  const r = d.returned || { text: 0, calls: 0 };
  const parts = [];
  if (r.calls) parts.push(tn('ret.calls', r.calls));
  if (r.text) parts.push(tn('ret.text', r.text));
  const what = parts.join(t('ret.and')) || t('ret.nothing');
  const finish = { stop: 'stop', end_turn: 'stop', length: 'length', tool_calls: 'tools', tool_use: 'tools' }[d.finish_reason];
  if (!d.finish_reason) return t('returned', { what });
  return t('returnedWhy', { what, why: finish ? t(`finish.${finish}`) : d.finish_reason });
}

function Metrics({ d }) {
  if (d.status === 'running') return html`<div class="inspector-metrics"><span class="inspector-spin"></span>${t('status.running')}</div>`;
  const items = [];
  if (d.status !== 'ok') items.push([t(`status.${d.status}`), ['overflow', 'failed'].includes(d.status)]);
  if (d.input != null) {
    items.push([t('m.input', { n: exact(d.input) })]);
    items.push([t('m.cache', { p: percent(d.cache_read || 0, d.input) }), Boolean(d.cache)]);
    items.push([t('m.output', { n: exact(d.output) }), d.finish_reason === 'length']);
    if (d.window) items.push([t('m.window', { p: percent(d.input, d.window) }), d.input / d.window >= 0.9]);
  }
  if (d.took != null) items.push([seconds(d.took)]);
  if (d.retries.length) {
    const last = d.retries[d.retries.length - 1];
    items.push([t('m.retry', { n: d.retries.length, why: [last.status, last.message || last.error].filter(Boolean).join(' ') }), true]);
  }
  return html`<div class="inspector-metrics">
    <div>${items.map(([words, warn]) => html`<span class=${warn ? 'warn' : ''}>${words}</span>`)}</div>
  </div>`;
}

function Call({ d, group, n, expand, setExpand }) {
  const label = group?.label;
  const show = () => lovia.openChat(d.session_id, { entry: { run: d.run_id, index: d.out_first } });
  return html`<article class="inspector-call-detail" data-call=${d.id}>
    <header>
      <h2 title=${label || undefined}>${label ? t('head', { label, n }) : t('headBare', { n })}</h2>
      <button type="button" class="inspector-link" onClick=${show}>${t('openChat')}</button>
    </header>
    <${Metrics} d=${d} />
    ${banners(d).map(([tone, words]) => html`<p class=${`inspector-banner ${tone}`}>${words}</p>`)}
    <${Sent} d=${d} expand=${expand} setExpand=${setExpand} />
    <p class=${`inspector-returned${d.finish_reason === 'length' ? ' warn' : ''}`}>${returned(d)}</p>
  </article>`;
}

// ------------------------------------------------------------------- page -

const FOLLOW_EVERY = 2000;

function Menu({ status, onPause, onClear, canClear }) {
  const [open, setOpen] = useState(false);
  const root = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => {
      if (e.type === 'keydown' ? e.key === 'Escape' : !root.current?.contains(e.target)) setOpen(false);
    };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', away);
    return () => {
      document.removeEventListener('pointerdown', away);
      document.removeEventListener('keydown', away);
    };
  }, [open]);
  const pick = (fn) => () => {
    setOpen(false);
    fn();
  };
  return html`<div class="inspector-menu" ref=${root}>
    <button type="button" class="inspector-icon" aria-label=${t('more')} title=${t('more')} aria-haspopup="menu" aria-expanded=${open ? 'true' : 'false'} onClick=${() => setOpen(!open)}>
      <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.6" /><circle cx="12" cy="12" r="1.6" /><circle cx="19" cy="12" r="1.6" /></svg>
    </button>
    ${open &&
    html`<div class="inspector-menu-list" role="menu">
      <button type="button" role="menuitem" onClick=${pick(onPause)}>${t(status.paused ? 'resume' : 'pause')}</button>
      <button type="button" role="menuitem" disabled=${!canClear} onClick=${pick(onClear)}>${t('clear')}</button>
      <div class="inspector-menu-foot">${t('kept', { used: megabytes(status.bytes), cap: megabytes(status.cap), days: status.days })}</div>
    </div>`}
  </div>`;
}

function Page({ sessionId, entry }) {
  const [list, setList] = useState(null);
  const [status, setStatus] = useState(null);
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [expand, setExpand] = useState(false);
  const [failed, setFailed] = useState(false);
  const [deleted, setDeleted] = useState(false);
  // The chat is gone, and its record with it.
  const dropped = () => {
    setDeleted(true);
    setList(null);
    setSelected(null);
  };
  const [round, setRound] = useState(0); // goes up at each reload: the call is read again
  const first = useRef(true);
  const unrecorded = useRef(false);
  const calls = useRef(null);
  const atEnd = useRef(false); // the left column shows its last call
  const asked = useRef(0); // only the latest load's answer is shown

  const load = useCallback(async () => {
    const at = first.current && entry ? `?run=${enc(entry.run)}&index=${entry.index}` : '';
    const mine = ++asked.current;
    try {
      const [next, state] = await Promise.all([sessionId ? call(`/chats/${enc(sessionId)}${at}`) : null, call('/status')]);
      if (mine !== asked.current) return;
      const left = calls.current;
      atEnd.current = Boolean(left) && left.scrollHeight - left.scrollTop - left.clientHeight < 8;
      const ids = next ? callsOf(next).map((c) => c.id) : [];
      setStatus(state);
      setList(next);
      // Asked for a message whose calls are not in the record: none is
      // picked for it, and none until the user picks.
      if (first.current) unrecorded.current = Boolean(at && next && next.selected == null);
      const fallback = unrecorded.current ? null : ids[ids.length - 1] ?? null;
      setSelected((now) => (ids.includes(now) ? now : next?.selected ?? fallback));
      setRound((n) => n + 1);
      first.current = false;
    } catch (err) {
      if (mine !== asked.current) return;
      if (err.status !== 404) return setFailed(true);
      dropped();
      call('/status').then(setStatus, () => {});
    }
  }, [sessionId, entry]);

  useEffect(() => {
    load();
    let timer = 0;
    // A run of this chat began, ended, or waits on an approval or has its
    // answer; `open`: the stream is back, read again.
    const off = lovia.on('lifecycle', ({ event, data }) => {
      if (event === 'session_deleted' && sessionId && (data?.all || data?.session_ids?.includes(sessionId))) {
        clearTimeout(timer);
        return dropped();
      }
      const mine = ['run_started', 'run_status', 'run_finished', 'session_rewound'].includes(event) && data?.session_id === sessionId;
      if (!mine && event !== 'open') return;
      clearTimeout(timer);
      timer = setTimeout(load, 300);
    });
    return () => {
      clearTimeout(timer);
      off();
    };
  }, [load, sessionId]);

  // No event tells of a run's calls: while one is going, ask whether there
  // is anything new, and read the record only when there is.
  const { live, mark } = list || {};
  useEffect(() => {
    if (!live) return undefined;
    let on = true;
    const timer = setInterval(async () => {
      if (document.hidden) return;
      const now = await call(`/chats/${enc(sessionId)}/mark`).catch(() => null);
      if (on && now && now.mark !== mark) load();
    }, FOLLOW_EVERY);
    return () => {
      on = false;
      clearInterval(timer);
    };
  }, [live, mark, load, sessionId]);

  // The call picked stays picked; the column follows the new ones if it
  // was at its end.
  useEffect(() => {
    if (atEnd.current && calls.current) calls.current.scrollTop = calls.current.scrollHeight;
  }, [list]);

  useEffect(() => {
    if (selected == null) return setDetail(null);
    let live = true;
    call(`/calls/${selected}${expand ? '?expand=true' : ''}`)
      .then((d) => live && setDetail(d))
      .catch(() => live && setDetail(null));
    return () => (live = false);
  }, [selected, expand, round]);

  // The arrow keys move between calls from the start.
  const focused = useRef(false);
  useEffect(() => {
    if (focused.current || selected == null || !calls.current) return;
    focused.current = true;
    const row = calls.current.querySelector(`[data-call="${selected}"]`);
    row?.focus({ preventScroll: true });
    row?.scrollIntoView({ block: 'nearest' });
  }, [selected, list]);

  const pick = (id) => {
    unrecorded.current = false;
    setExpand(false);
    setSelected(id);
  };
  const act = async (fn) => {
    try {
      await fn();
    } catch (err) {
      lovia.toast(err.message, { type: 'error' });
    }
    await load();
  };
  const pause = () => act(() => call('/status', 'PUT', { paused: !status.paused }));
  const clear = () =>
    act(async () => {
      await call(`/chats/${enc(sessionId)}`, 'DELETE');
      lovia.toast(t('cleared'));
    });

  const some = list && list.groups.length > 0;
  const group = some && list.groups.find((g) => g.items.some((i) => i.kind === 'call' && i.id === selected));
  const item = group && group.items.find((i) => i.kind === 'call' && i.id === selected);
  return html`<div class="inspector">
    <div class="inspector-head">
      <h1>${t('title')}</h1>
      ${list && html`<span class="inspector-chat">${list.title || t('untitled')}</span>`}
      <span class="sp"></span>
      ${status && html`<${Menu} status=${status} onPause=${pause} onClear=${clear} canClear=${some} />`}
    </div>
    ${failed && !list && !status && html`<p class="inspector-line">${t('failed')}</p>`}
    ${status?.paused && html`<p class="inspector-line paused">
      ${t('paused')} <button type="button" class="inspector-link" onClick=${pause}>${t('resume')}</button>
    </p>`}
    ${status && !sessionId && html`<p class="inspector-line">${t('noChat')}</p>`}
    ${deleted && html`<p class="inspector-line">${t('deleted')}</p>`}
    ${list && !some &&
    html`<div class="inspector-empty">
      <div class="inspector-empty-ring" dangerouslySetInnerHTML=${{ __html: ICON }}></div>
      <h2>${t('empty.title')}</h2>
      <p>${t('empty.body')}</p>
    </div>`}
    ${some &&
    html`<div class="inspector-cols">
      <div class="inspector-left" ref=${calls}><${Calls} list=${list} selected=${selected} onPick=${pick} /></div>
      <div class="inspector-right">
        ${selected == null && status && html`<p class="inspector-line">${t('unrecorded', { days: status.days })}</p>`}
        ${detail && detail.id === selected && html`<${Call} key=${detail.id} d=${detail} group=${group} n=${item?.n} expand=${expand} setExpand=${setExpand} />`}
      </div>
    </div>`}
    ${status && !status.paused && html`<p class="inspector-foot">${t('note', { days: status.days })}</p>`}
  </div>`;
}

function Root({ session, entry }) {
  // Opened bare, it shows the chat on screen, and follows it.
  const [current, setCurrent] = useState(lovia.state.sessionId);
  useEffect(() => (session ? undefined : lovia.on('chat', ({ sessionId }) => setCurrent(sessionId))), [session]);
  const shown = session || current;
  return html`<${Page} key=${shown ?? ''} sessionId=${shown} entry=${entry} />`;
}

lovia.registerView('inspector', {
  title: t('title'),
  nav: { icon: ICON.replace('width="15" height="15"', 'width="16" height="16"'), pinned: false },
  render(el, ctx) {
    const [session, run, index] = ctx.path.split('/').map(decodeURIComponent);
    const entry = run && index ? { run, index: Number(index) } : null;
    render(html`<${Root} session=${session || null} entry=${entry} />`, el);
    return () => render(null, el);
  },
});
