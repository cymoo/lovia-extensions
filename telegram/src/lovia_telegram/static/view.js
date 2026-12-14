// The Telegram page: paste a bot token, pair with a code, see that it is
// connected, disconnect.
import { h } from './ui.js';

const { lovia } = window;
const api = '/ext/telegram';

const zh = {
  'telegram.title': 'Telegram',
  'telegram.intro': '在 Telegram 里和助手聊天。',
  'telegram.tokenHint': '粘贴 BotFather 给的 token',
  'telegram.connect': '连接',
  'telegram.how': '在 Telegram 里找 @BotFather，发 /newbot 创建机器人。',
  'telegram.sendThis': '把这条消息发给 @{bot}：',
  'telegram.copy': '复制',
  'telegram.copied': '已复制',
  'telegram.cancel': '取消',
  'telegram.connected': '已连接 @{bot}',
  'telegram.lastNow': '上次消息 刚刚',
  'telegram.lastMinutes': '上次消息 {n} 分钟前',
  'telegram.lastHours': '上次消息 {n} 小时前',
  'telegram.lastDays': '上次消息 {n} 天前',
  'telegram.new': '开新对话',
  'telegram.stop': '停止回答',
  'telegram.files': '发图片、文件、语音，助手都收得到。',
  'telegram.folder': '对话目录',
  'telegram.folderOwn': '默认（{name}）',
  'telegram.folderGeneral': '对话',
  'telegram.folderHint': '从下一个对话起生效：发 /new 就换过去。',
  'telegram.folderSaved': '已保存，下一个对话起生效',
  'telegram.open': '在 lovia 里打开对话',
  'telegram.disconnect': '断开',
  'telegram.disconnectAsk': '断开 Telegram？之后要重新粘贴 token、重新配对。',
  'telegram.failed': '没成功，请再试一次。',
};
const en = {
  'telegram.title': 'Telegram',
  'telegram.intro': 'Chat with the assistant in Telegram.',
  'telegram.tokenHint': 'Paste the token BotFather gave you',
  'telegram.connect': 'Connect',
  'telegram.how': 'In Telegram, find @BotFather and send /newbot to create a bot.',
  'telegram.sendThis': 'Send this to @{bot}:',
  'telegram.copy': 'Copy',
  'telegram.copied': 'Copied',
  'telegram.cancel': 'Cancel',
  'telegram.connected': 'Connected to @{bot}',
  'telegram.lastNow': 'Last message just now',
  'telegram.lastMinutes': 'Last message {n} min ago',
  'telegram.lastHours': 'Last message {n} h ago',
  'telegram.lastDays': 'Last message {n} d ago',
  'telegram.new': 'start a new chat',
  'telegram.stop': 'stop the answer',
  'telegram.files': 'Images, files and voice reach the assistant too.',
  'telegram.folder': 'Folder',
  'telegram.folderOwn': 'Default ({name})',
  'telegram.folderGeneral': 'Chats',
  'telegram.folderHint': 'From the next chat on: send /new to move there.',
  'telegram.folderSaved': 'Saved: from the next chat on',
  'telegram.open': 'Open the chat in lovia',
  'telegram.disconnect': 'Disconnect',
  'telegram.disconnectAsk': 'Disconnect Telegram? Connecting again takes the token and a new pairing.',
  'telegram.failed': 'That did not work. Try again.',
};
lovia.addMessages('zh', zh);
lovia.addMessages('en', en);
const t = (key, params) => lovia.t(`telegram.${key}`, params);

function lastMessage(at) {
  const minutes = Math.floor((Date.now() / 1000 - at) / 60);
  if (minutes < 1) return t('lastNow');
  if (minutes < 60) return t('lastMinutes', { n: minutes });
  if (minutes < 60 * 24) return t('lastHours', { n: Math.floor(minutes / 60) });
  return t('lastDays', { n: Math.floor(minutes / 60 / 24) });
}

const NAV_ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/></svg>';

lovia.registerView('telegram', {
  title: t('title'),
  // A setup page, opened once in a while: under the sidebar's More.
  nav: { icon: NAV_ICON, pinned: false },
  async render(el) {
    const card = h('div', { className: 'tg-card' });
    el.replaceChildren(card);
    let open = true;
    let timer = null;
    let drawn = null; // the state on screen: a poll must not clear a typed token

    const show = (status) => {
      if (!open) return;
      clearTimeout(timer);
      // Pairing ends in Telegram, not here: ask until it has.
      if (status.state === 'pairing') timer = setTimeout(refresh, 1500);
      if (drawn === 'setup' && status.state === 'setup') {
        // In place: what is typed stays, and only the error changes.
        card.querySelector('.tg-error')?.remove();
        const button = card.querySelector('button[type=submit]');
        if (status.error) button.before(h('p', { className: 'tg-error' }, status.error));
        return;
      }
      if (drawn === 'pairing' && status.state === 'pairing' && card.dataset.code === status.code) {
        return;
      }
      drawn = status.state;
      const parts = { setup, pairing, connected }[status.state] || setup;
      card.replaceChildren(...parts(status).filter(Boolean));
      card.dataset.code = status.code || '';
    };

    const refresh = async () => {
      try {
        const res = await lovia.fetch(`${api}/status`);
        if (res.ok) return show(await res.json());
      } catch {
        // The server is away for a moment.
      }
      if (open && drawn === 'pairing') {
        clearTimeout(timer);
        timer = setTimeout(refresh, 1500);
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
      return h('label', { className: 'tg-folder' },
        h('span', {}, t('folder')),
        select,
        h('span', { className: 'tg-muted' }, t('folderHint')));
    };

    const setup = (status) => {
      const input = h('input', {
        className: 'lv-input tg-input',
        type: 'password',
        placeholder: t('tokenHint'),
        autocomplete: 'off',
        spellcheck: false,
      });
      const button = h('button', { className: 'lv-btn lv-btn-primary', type: 'submit' }, t('connect'));
      const form = h('form', {
        onsubmit: async (event) => {
          event.preventDefault();
          const token = input.value.trim();
          if (!token) return input.focus();
          button.disabled = true;
          await post('token', { token });
          button.disabled = false;
        },
      },
      input,
      status.error && h('p', { className: 'tg-error' }, status.error),
      button);
      return [
        h('h2', {}, t('title')),
        h('p', {}, t('intro')),
        form,
        h('p', { className: 'tg-muted' }, t('how')),
      ];
    };

    const pairing = (status) => {
      const copy = h('button', {
        className: 'lv-btn lv-btn-ghost lv-btn-sm',
        type: 'button',
        onclick: async () => {
          try {
            await navigator.clipboard.writeText(status.code);
            lovia.toast(t('copied'));
          } catch {
            lovia.toast(t('failed'), { type: 'error' });
          }
        },
      }, t('copy'));
      const bot = status.bot;
      return [
        h('p', {}, t('sendThis', { bot })),
        h('div', { className: 'tg-code' }, h('code', {}, status.code), copy),
        h('div', { className: 'tg-actions' },
          h('a', {
            className: 'tg-link',
            href: `https://t.me/${encodeURIComponent(bot)}`,
            target: '_blank',
            rel: 'noopener',
          }, `t.me/${bot}`),
          h('button', {
            className: 'lv-btn lv-btn-ghost lv-btn-sm',
            type: 'button',
            onclick: () => post('disconnect'),
          }, t('cancel'))),
      ];
    };

    const connected = (status) => [
      h('p', { className: 'tg-status' }, h('span', { className: 'tg-dot' }), t('connected', { bot: status.bot })),
      status.last_message_at != null &&
        h('p', { className: 'tg-muted' }, lastMessage(status.last_message_at)),
      status.error && h('p', { className: 'tg-error' }, status.error),
      h('hr'),
      h('ul', { className: 'tg-commands' },
        h('li', {}, h('code', {}, '/new'), t('new')),
        h('li', {}, h('code', {}, '/stop'), t('stop'))),
      h('p', {}, t('files')),
      folderRow(),
      h('div', { className: 'tg-footer' },
        status.session_id && h('a', {
          className: 'tg-link',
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
            if (confirm(t('disconnectAsk'))) post('disconnect');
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
