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
  'weixin.folder': '对话目录',
  'weixin.folderOwn': '默认（{name}）',
  'weixin.folderGeneral': '对话',
  'weixin.folderHint': '从下一个对话起生效：发 /new 就换过去。',
  'weixin.folderSaved': '已保存，下一个对话起生效',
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
  'weixin.folder': 'Folder',
  'weixin.folderOwn': 'Default ({name})',
  'weixin.folderGeneral': 'Chats',
  'weixin.folderHint': 'From the next chat on: send /new to move there.',
  'weixin.folderSaved': 'Saved: from the next chat on',
  'weixin.open': 'Open the chat in lovia',
  'weixin.disconnect': 'Disconnect',
  'weixin.disconnectAsk': 'Disconnect WeChat? Connecting again takes a new scan.',
  'weixin.failed': 'That did not work. Try again.',
};
lovia.addMessages('zh', zh);
lovia.addMessages('en', en);
const t = (key, params) => lovia.t(`weixin.${key}`, params);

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
  // A setup page, opened once in a while: under the sidebar's More.
  nav: { icon: 'message-circle', pinned: false },
  async render(el) {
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

    // Where new chats work: { folder, folders }, fetched once, then kept.
    let place = null;
    const loadPlace = async () => {
      try {
        const res = await lovia.fetch(`${api}/folder`);
        if (res.ok) place = await res.json();
      } catch {
        // No row, then.
      }
    };

    const folderRow = () => {
      if (!place?.folders?.length) return null;
      const label = { default: (f) => t('folderOwn', { name: f.name }), general: () => t('folderGeneral') };
      const option = (f) =>
        h('option', { value: f.kind === 'default' ? '' : f.root, title: f.root }, (label[f.kind] || ((x) => x.name))(f));
      const listed = place.folders.some((f) => f.root === place.folder);
      const select = h('select', {
        className: 'lv-input',
        onchange: async () => {
          try {
            const res = await lovia.fetch(`${api}/folder`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ root: select.value || null }),
            });
            if (!res.ok) throw new Error(String(res.status));
            place = await res.json();
            lovia.toast(t('folderSaved'));
          } catch {
            select.value = place.folder || '';
            lovia.toast(t('failed'), { type: 'error' });
          }
        },
      },
      ...place.folders.map(option),
      // Set, then taken off the page's list: still where chats go.
      place.folder && !listed ? option({ root: place.folder, name: place.folder }) : null);
      select.value = place.folder || '';
      return h('label', { className: 'wx-folder' },
        h('span', {}, t('folder')),
        select,
        h('span', { className: 'wx-muted' }, t('folderHint')));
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
        className: 'lv-input',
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
      folderRow(),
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

    await loadPlace();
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
