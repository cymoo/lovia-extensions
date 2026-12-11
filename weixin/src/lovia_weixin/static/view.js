// The WeChat page: connect by QR code, see that it is connected, disconnect.
const { lovia } = window;
const api = '/ext/weixin';

const zh = {
  'weixin.title': '微信',
  'weixin.intro': '在微信里和助手聊天。只有扫码的那个微信能用。',
  'weixin.connect': '扫码连接',
  'weixin.need': '需先在微信 → 我 → 设置 → 插件 里开启 ClawBot。',
  'weixin.scan': '用微信扫一扫',
  'weixin.pinAsk': '手机上显示了数字？',
  'weixin.pinHint': '输入数字',
  'weixin.ok': '确定',
  'weixin.cancel': '取消',
  'weixin.connected': '已连接',
  'weixin.paused': '微信要求暂停，{time} 恢复',
  'weixin.lastNow': '上次消息 刚刚',
  'weixin.lastMinutes': '上次消息 {n} 分钟前',
  'weixin.lastHours': '上次消息 {n} 小时前',
  'weixin.lastDays': '上次消息 {n} 天前',
  'weixin.send': '在微信里发：',
  'weixin.new': '开新对话',
  'weixin.stop': '停止回答',
  'weixin.files': '发图片、文件，助手都收得到。',
  'weixin.open': '在 lovia 里打开对话',
  'weixin.disconnect': '断开',
  'weixin.disconnectAsk': '断开微信？之后要重新扫码才能连接。',
  'weixin.failed': '没成功，请再试一次。',
};
const en = {
  'weixin.title': 'WeChat',
  'weixin.intro': 'Chat with the assistant in WeChat. Only the account that scans can use it.',
  'weixin.connect': 'Scan to connect',
  'weixin.need': 'First turn on ClawBot in WeChat → Me → Settings → Plugins.',
  'weixin.scan': 'Scan with WeChat',
  'weixin.pinAsk': 'A number on your phone?',
  'weixin.pinHint': 'Enter the number',
  'weixin.ok': 'OK',
  'weixin.cancel': 'Cancel',
  'weixin.connected': 'Connected',
  'weixin.paused': 'Paused by WeChat until {time}',
  'weixin.lastNow': 'Last message just now',
  'weixin.lastMinutes': 'Last message {n} min ago',
  'weixin.lastHours': 'Last message {n} h ago',
  'weixin.lastDays': 'Last message {n} d ago',
  'weixin.send': 'In WeChat, send:',
  'weixin.new': 'start a new chat',
  'weixin.stop': 'stop the answer',
  'weixin.files': 'Images and files reach the assistant too.',
  'weixin.open': 'Open the chat in lovia',
  'weixin.disconnect': 'Disconnect',
  'weixin.disconnectAsk': 'Disconnect WeChat? Connecting again takes a new scan.',
  'weixin.failed': 'That did not work. Try again.',
};
lovia.addMessages('zh', zh);
lovia.addMessages('en', en);
const t = (key, params) => lovia.t(`weixin.${key}`, params);

const css = `
.wx-card {
  max-width: 360px;
  margin: 24px auto;
  padding: 24px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  border: 1px solid var(--lv-border);
  border-radius: var(--lv-radius-lg);
  background: var(--lv-surface);
  color: var(--lv-ink);
  font-size: 14px;
  line-height: 1.6;
}
.wx-card h2 { margin: 0; font-size: 17px; font-weight: 600; }
.wx-card p { margin: 0; }
.wx-card .lv-btn-primary { width: 100%; }
.wx-muted { color: var(--lv-muted); font-size: 12.5px; }
.wx-error { color: var(--lv-danger); font-size: 13px; }
.wx-warn { color: var(--lv-warn); }
.wx-center { align-items: center; text-align: center; }
.wx-qr {
  width: 160px;
  height: 160px;
  padding: 8px;
  border-radius: var(--lv-radius);
  /* A QR code scans as dark on light, in either theme. */
  background: var(--lv-diagram-paper);
}
.wx-pin { display: flex; flex-direction: column; gap: 6px; width: 100%; }
.wx-pin form { display: flex; gap: 8px; }
.wx-pin .lv-dialog-input { margin: 0; flex: 1; min-width: 0; }
.wx-pin .lv-btn-primary { width: auto; }
.wx-status { display: flex; align-items: center; gap: 8px; font-weight: 600; }
.wx-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--lv-ok); }
.wx-card hr { width: 100%; margin: 2px 0; border: 0; border-top: 1px solid var(--lv-border); }
.wx-commands { margin: 0; padding: 0; list-style: none; }
.wx-commands code { font-family: var(--lv-mono); font-size: 13px; margin-right: 8px; }
.wx-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.wx-footer a { color: var(--lv-accent); font-size: 13px; }
.wx-footer .lv-btn { margin-left: auto; }
`;

function h(tag, props, ...children) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children.filter(Boolean));
  return el;
}

function lastMessage(at) {
  const minutes = Math.floor((Date.now() / 1000 - at) / 60);
  if (minutes < 1) return t('lastNow');
  if (minutes < 60) return t('lastMinutes', { n: minutes });
  if (minutes < 60 * 24) return t('lastHours', { n: Math.floor(minutes / 60) });
  return t('lastDays', { n: Math.floor(minutes / 60 / 24) });
}

const clock = (at) =>
  new Date(at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

lovia.registerView('weixin', {
  title: t('title'),
  nav: { icon: 'message-circle' },
  async render(el) {
    if (!document.getElementById('lovia-weixin-style')) {
      document.head.append(h('style', { id: 'lovia-weixin-style', textContent: css }));
    }
    const card = h('div', { className: 'wx-card' });
    el.replaceChildren(card);
    let open = true;
    let timer = null;
    let drawn = null; // the state on screen: a QR's refresh must not clear a typed number

    const show = (status) => {
      if (!open) return;
      clearTimeout(timer);
      const scanning = status.state === 'scanning' || status.state === 'need_pin';
      if (scanning) timer = setTimeout(refresh, 1000);
      if (scanning && drawn === status.state) {
        const image = card.querySelector('.wx-qr');
        if (image.src !== status.qr) image.src = status.qr;
        const error = card.querySelector('.wx-error');
        if (error) error.textContent = status.error || '';
        return;
      }
      drawn = status.state;
      let parts = disconnected;
      if (scanning) parts = scan;
      else if (status.state === 'connected' || status.state === 'paused') parts = connected;
      card.replaceChildren(...parts(status).filter(Boolean));
      card.classList.toggle('wx-center', scanning);
    };

    const refresh = async () => {
      try {
        const res = await lovia.fetch(`${api}/status`);
        if (res.ok) return show(await res.json());
      } catch {
        // The server is away for a moment.
      }
      // Keep asking while a code is on screen; otherwise the next event does.
      if (open && (drawn === 'scanning' || drawn === 'need_pin')) {
        clearTimeout(timer);
        timer = setTimeout(refresh, 1000);
      }
    };

    const post = async (path, body) => {
      try {
        const res = await lovia.fetch(`${api}/${path}`, {
          method: 'POST',
          headers: body ? { 'Content-Type': 'application/json' } : undefined,
          body: body ? JSON.stringify(body) : undefined,
        });
        if (!res.ok) throw new Error(String(res.status));
        show(await res.json());
      } catch {
        lovia.toast(t('failed'), { type: 'error' });
      }
    };

    const disconnected = (status) => [
      h('h2', {}, t('title')),
      h('p', {}, t('intro')),
      status.error && h('p', { className: 'wx-error' }, status.error),
      h('button', {
        className: 'lv-btn lv-btn-primary',
        type: 'button',
        onclick: () => post('login'),
      }, t('connect')),
      h('p', { className: 'wx-muted' }, t('need')),
    ];

    const scan = (status) => {
      const input = h('input', {
        className: 'lv-dialog-input',
        placeholder: t('pinHint'),
        inputMode: 'numeric',
        autocomplete: 'one-time-code',
      });
      const form = h('form', {
        onsubmit: (event) => {
          event.preventDefault();
          const code = input.value.trim();
          if (code) post('login/pin', { code });
        },
      }, input, h('button', { className: 'lv-btn lv-btn-primary lv-btn-sm' }, t('ok')));
      return [
        h('img', { className: 'wx-qr', src: status.qr, alt: t('scan') }),
        h('p', {}, t('scan')),
        status.state === 'need_pin' && h('div', { className: 'wx-pin' },
          h('p', {}, t('pinAsk')),
          form,
          h('p', { className: 'wx-error' }, status.error || '')),
        h('button', {
          className: 'lv-btn lv-btn-ghost lv-btn-sm',
          type: 'button',
          onclick: () => post('login/cancel'),
        }, t('cancel')),
      ];
    };

    const connected = (status) => [
      status.state === 'paused'
        ? h('p', { className: 'wx-warn' }, t('paused', { time: clock(status.pause_until) }))
        : h('p', { className: 'wx-status' }, h('span', { className: 'wx-dot' }), t('connected')),
      status.last_message_at != null &&
        h('p', { className: 'wx-muted' }, lastMessage(status.last_message_at)),
      h('hr'),
      h('p', {}, t('send')),
      h('ul', { className: 'wx-commands' },
        h('li', {}, h('code', {}, '/new'), t('new')),
        h('li', {}, h('code', {}, '/stop'), t('stop'))),
      h('p', {}, t('files')),
      h('div', { className: 'wx-footer' },
        status.session_id && h('a', {
          href: `?session=${encodeURIComponent(status.session_id)}`,
          onclick: (event) => {
            event.preventDefault();
            lovia.openChat(status.session_id);
          },
        }, t('open')),
        h('button', {
          className: 'lv-btn lv-btn-danger lv-btn-sm',
          type: 'button',
          onclick: () => {
            if (confirm(t('disconnectAsk'))) post('logout');
          },
        }, t('disconnect'))),
    ];

    await refresh();
    const off = lovia.on('lifecycle', ({ event }) => {
      if (event === 'open' || event === 'run_started' || event === 'run_finished') refresh();
    });
    return () => {
      open = false;
      clearTimeout(timer);
      off();
    };
  },
});
