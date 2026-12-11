// The Telegram page: paste a bot token, pair with a code, see that it is
// connected, disconnect.
import { h, style } from './ui.js';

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
  'telegram.open': 'Open the chat in lovia',
  'telegram.disconnect': 'Disconnect',
  'telegram.disconnectAsk': 'Disconnect Telegram? Connecting again takes the token and a new pairing.',
  'telegram.failed': 'That did not work. Try again.',
};
lovia.addMessages('zh', zh);
lovia.addMessages('en', en);
const t = (key, params) => lovia.t(`telegram.${key}`, params);

// Lucide's "send": a paper plane.
const planeIcon =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/></svg>';

const css = `
.tg-card {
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
.tg-card h2 { margin: 0; font-size: 17px; font-weight: 600; }
.tg-card p { margin: 0; }
.tg-card form { display: flex; flex-direction: column; gap: 10px; margin: 0; }
.tg-card .lv-dialog-input { margin: 0; width: 100%; box-sizing: border-box; font-family: var(--lv-mono); font-size: 13px; }
.tg-card .lv-dialog-input::placeholder { font-family: var(--lv-sans); }
.tg-card .lv-btn-primary { width: 100%; }
.tg-muted { color: var(--lv-muted); font-size: 12.5px; }
.tg-error { color: var(--lv-danger); font-size: 13px; }
.tg-code {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 8px 8px 14px;
  border: 1px solid var(--lv-border);
  border-radius: var(--lv-radius);
  background: var(--lv-surface-2);
}
.tg-code code { flex: 1; font-family: var(--lv-mono); font-size: 15px; letter-spacing: 0.02em; user-select: all; }
.tg-link { color: var(--lv-accent); font-size: 13px; }
.tg-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.tg-status { display: flex; align-items: center; gap: 8px; font-weight: 600; }
.tg-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--lv-ok); flex: none; }
.tg-card hr { width: 100%; margin: 2px 0; border: 0; border-top: 1px solid var(--lv-border); }
.tg-commands { margin: 0; padding: 0; list-style: none; }
.tg-commands code { font-family: var(--lv-mono); font-size: 13px; margin-right: 8px; }
.tg-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.tg-footer .lv-btn { margin-left: auto; }
`;

function lastMessage(at) {
  const minutes = Math.floor((Date.now() / 1000 - at) / 60);
  if (minutes < 1) return t('lastNow');
  if (minutes < 60) return t('lastMinutes', { n: minutes });
  if (minutes < 60 * 24) return t('lastHours', { n: Math.floor(minutes / 60) });
  return t('lastDays', { n: Math.floor(minutes / 60 / 24) });
}

lovia.registerView('telegram', {
  title: t('title'),
  nav: { icon: planeIcon },
  async render(el) {
    style('lovia-telegram-style', css);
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

    const setup = (status) => {
      const input = h('input', {
        className: 'lv-dialog-input',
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
