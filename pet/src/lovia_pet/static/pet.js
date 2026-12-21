// A cat on the page that shows how the chats are doing: one look says whether
// any of them needs you, a click takes you there. With no chat to go to, it
// plays.
import { drawCat } from './cat.js';
import { LOOKS } from './looks.js';
import { createMood, isTask } from './mood.js';
import { createPlay } from './play.js';

const { lovia } = window;

lovia.addMessages('en', {
  'pet.name': 'Pet',
  'pet.command': 'Show or hide the pet',
  'pet.ball': 'Throw a ball of yarn',
  'pet.next': 'Another cat',
  'pet.corner': 'Back to the corner',
  'pet.hide': 'Hide',
  'pet.hidden': 'Hidden. Type /pet to bring it back',
  'pet.undo': 'Undo',
  'pet.untitled': 'Untitled chat',
  'pet.wait': 'This chat waits for you',
  'pet.fail': 'The run failed',
  'pet.done': 'The run finished',
  'pet.run': 'Working',
  'pet.idle': 'Nothing to do',
  'pet.sleep': 'Asleep',
  'pet.say.approval': '“{title}” needs your approval',
  'pet.say.question': '“{title}” asks you something',
  'pet.say.call': '“{title}” waits for you',
  'pet.say.failed': '“{title}” failed',
  'pet.many.wait': '{n} chats wait for you',
  'pet.many.fail': '{n} chats failed',
});
lovia.addMessages('zh', {
  'pet.name': '宠物',
  'pet.command': '显示或隐藏宠物',
  'pet.ball': '扔毛线球',
  'pet.next': '换一只',
  'pet.corner': '回到角落',
  'pet.hide': '隐藏',
  'pet.hidden': '已隐藏，输入 /pet 叫它回来',
  'pet.undo': '撤销',
  'pet.untitled': '未命名对话',
  'pet.wait': '这个对话在等你',
  'pet.fail': '运行出错了',
  'pet.done': '运行完成',
  'pet.run': '正在干活',
  'pet.idle': '没事做',
  'pet.sleep': '睡着了',
  'pet.say.approval': '「{title}」等你批准',
  'pet.say.question': '「{title}」在问你',
  'pet.say.call': '「{title}」在等你',
  'pet.say.failed': '「{title}」出错了',
  'pet.many.wait': '{n} 个对话在等你',
  'pet.many.fail': '{n} 个对话出错了',
});
const t = (key, params) => lovia.t(`pet.${key}`, params);

const SIZE = 68;
const EDGE = 8; // kept from the window's edges; pet.css has the same

const stored = (key) => {
  try {
    return JSON.parse(localStorage.getItem(`pet:${key}`));
  } catch {
    return null; // no storage, or not ours
  }
};
const store = (key, value) => {
  try {
    if (value === null) localStorage.removeItem(`pet:${key}`);
    else localStorage.setItem(`pet:${key}`, JSON.stringify(value));
  } catch {
    /* no storage: it holds until the page closes */
  }
};

let hidden = stored('hidden') === true;
/** Where the user dragged it, from the nearest corner; null: never, or put back. */
let corner = readCorner();
const names = Object.keys(LOOKS);
/** Which cat it is. */
let look = names.includes(stored('look')) ? stored('look') : names[0];

function readCorner() {
  const at = stored('corner');
  const ok = Number.isFinite(at?.x) && Number.isFinite(at?.y);
  return ok && [at.right, at.bottom].every((side) => typeof side === 'boolean') ? at : null;
}

// ---- What it knows ---------------------------------------------------------

const mood = createMood(Date.now());
const play = createPlay();
/** Chats looked up: their title, and the main chat of a subagent task. */
const chats = new Map();
let live = false; // the page hears the server's lifecycle events

/** The chat the user is looking at, null behind a view or in a hidden tab. */
const onScreen = () =>
  document.hidden || lovia.state.view !== null ? null : lovia.state.sessionId;

async function getJSON(path) {
  const res = await lovia.fetch(path);
  if (!res.ok) throw new Error(`${path}: ${res.status}`);
  return res.json();
}

async function learn(ids) {
  const unknown = [...new Set(ids)].filter((id) => !chats.has(id)).slice(0, 100);
  if (!unknown.length) return;
  try {
    const query = unknown.map(encodeURIComponent).join(',');
    for (const row of await getJSON(`/api/sessions?ids=${query}`)) {
      chats.set(row.id, { title: row.title, parent: row.parent_id });
    }
  } catch {
    /* the next event asks again; until then it names no chat */
  }
}

/** A task's approval card is in its main chat; what else a task asks, in its own. */
const answeredIn = (run) =>
  (run.waits_on?.kind === 'approval' && chats.get(run.session_id)?.parent) || run.session_id;

let asked = 0;
let answered = 0;
async function refresh() {
  if (hidden) return;
  const mine = ++asked;
  let rows;
  try {
    rows = await getJSON('/api/runs');
  } catch {
    return; // the next event, or the stream's next `open`, asks again
  }
  const waiting = rows.filter((run) => run.waits_on);
  await learn(waiting.map((run) => run.session_id));
  await learn(waiting.map(answeredIn));
  if (mine < answered) return; // a later request was answered first
  answered = mine;
  mood.runs(
    rows.map((run) => ({ ...run, chat: answeredIn(run) })),
    Date.now(),
  );
  update();
}

lovia.on('lifecycle', ({ event, data }) => {
  if (event === 'open') live = true;
  else if (event === 'run_started') mood.started(data.session_id);
  else if (event === 'run_finished' && !isTask(data.source)) {
    mood.finished(data.session_id, data.status, onScreen(), Date.now());
    if (data.status === 'failed') void learn([data.session_id]).then(update);
  } else if (event === 'session_deleted') mood.gone(data.all ? null : data.session_ids);
  else if (event === 'session_retitled' && chats.has(data.session_id)) {
    chats.get(data.session_id).title = data.title;
  }
  update();
  if (/^(open|run_\w+|session_(deleted|rewound))$/.test(event)) void refresh();
});

// Where the page polls it relays no events: only the chat on screen, then.
const only = (run) => {
  if (live) return;
  mood.runs(run ? [{ run_id: '', session_id: lovia.state.sessionId, ...run }] : [], Date.now());
  update();
};
lovia.on('run-start', () => only({}));
lovia.on('run-end', ({ sessionId, status }) => {
  const ended = { done: 'completed', error: 'failed' }[status];
  if (!live && ended) mood.finished(sessionId, ended, onScreen(), Date.now());
  only(status === 'waiting' ? { waits_on: { kind: 'approval', id: '' } } : null);
});
lovia.on('chat', () => {
  if (!lovia.state.busy) only(null);
});
lovia.on('state', () => update());
document.addEventListener('visibilitychange', () => update());

// ---- The element -----------------------------------------------------------

const el = (tag, cls, attrs = {}) => {
  const node = Object.assign(document.createElement(tag), attrs);
  node.className = cls;
  return node;
};
const root = el('div', 'pet');
const cat = el('button', 'pet-cat', { type: 'button' });
// The cat's own label says it, and its click does the same.
const say = el('button', 'pet-say', { type: 'button', hidden: true, tabIndex: -1 });
say.setAttribute('aria-hidden', 'true');
const menu = el('div', 'pet-menu', { hidden: true });
menu.setAttribute('role', 'group');
const ball = el('button', '', { type: 'button' });
const next = el('button', '', { type: 'button' });
const home = el('button', '', { type: 'button' });
const hide = el('button', '', { type: 'button' });
menu.append(ball, next, home, hide);
root.append(cat, say, menu);

const words = ({ chat, say: said, pose }) => {
  if (!said) return t(pose);
  if (said.count > 1) return t(`many.${pose}`, { n: said.count });
  const kind = said.kind === 'elicitation' ? 'question' : said.kind;
  const title = [...(chats.get(chat)?.title || t('untitled'))];
  return t(`say.${kind}`, {
    title: title.length > 24 ? `${title.slice(0, 23).join('')}…` : title.join(''),
  });
};

/** It has something to tell, so it doesn't play. */
const serious = (pose) => pose === 'wait' || pose === 'fail';

let timer = 0;
let drawn = '';
let last = 'idle'; // what the chats did, as of the last update
function update() {
  clearTimeout(timer);
  if (hidden) return;
  const now = Date.now();
  const here = onScreen();
  if (here) mood.seen(here);
  const read = mood.read(here, now);
  if (serious(read.pose) || (read.pose === 'done' && last !== 'done')) play.stop();
  last = read.pose;
  const act = play.read(now);
  const pose = act?.pose ?? read.pose;
  // Stroked again, it begins again.
  const drawing = [look, pose, act?.since].join();
  if (drawn !== drawing) {
    drawn = drawing;
    root.dataset.pose = pose;
    cat.innerHTML = drawCat(LOOKS[look], pose);
  }
  ball.hidden = serious(read.pose) || root.classList.contains('pet-docked');
  const text = words(read);
  say.textContent = text;
  // Not before it can name the chat: a title that is still on its way.
  const named = read.say?.count > 1 || chats.has(read.chat);
  say.hidden = !read.say || !named || root.classList.contains('pet-docked') || !menu.hidden;
  cat.setAttribute('aria-label', `${t('name')}: ${text}`);
  const left = Math.min(mood.next(now) ?? Infinity, play.next(now) ?? Infinity);
  if (left !== Infinity) timer = setTimeout(update, left);
}

// ---- Where it sits ---------------------------------------------------------

const part = (name) => document.querySelector(`[data-part="${name}"]`);
const phone = window.matchMedia('(max-width: 720px)'); // the page's own phone layout
const topbar = part('topbar');
const actions = part('topbar-actions');

function place() {
  if (hidden) {
    root.remove();
    return;
  }
  // Beside the composer, which is as wide as the top bar up to --lv-content-w.
  const bar = topbar?.getBoundingClientRect() ?? { right: innerWidth, width: innerWidth };
  const tokens = getComputedStyle(document.documentElement);
  const content = parseFloat(tokens.getPropertyValue('--lv-content-w')) || 800;
  const room = (bar.width - content) / 2;
  const docked = actions !== null && (phone.matches || (!corner && room < SIZE + 2 * EDGE));
  if (docked && root.parentElement !== actions) actions.prepend(root);
  if (!docked && root.parentElement !== document.body) document.body.append(root);
  root.classList.toggle('pet-docked', docked);
  home.hidden = docked || !corner;

  const gap = Math.max(EDGE, Math.min(22, (room - SIZE) / 2));
  const at = docked
    ? { right: true, bottom: false, x: 0, y: 0 }
    : (corner ?? { right: true, bottom: true, x: innerWidth - bar.right + gap, y: 18 });
  root.dataset.x = at.right ? 'right' : 'left';
  root.dataset.y = at.bottom ? 'bottom' : 'top';
  root.style.setProperty('--pet-x', `${at.x}px`);
  root.style.setProperty('--pet-y', `${at.y}px`);
  // In its corner the bubble keeps off the composer and the text above it.
  root.style.setProperty('--pet-room', corner ? '240px' : `${Math.min(240, room - gap - EDGE)}px`);
  update();
}

/**
 * Where the pointer and the cat were at first; `at`: the pointer's last x.
 * @type {{ x: number, y: number, left: number, top: number, at: number } | null}
 */
let drag = null;
let moved = false; // this press dragged it or opened the menu: no click
let press = 0;

const within = (value, size) => Math.min(size - SIZE - EDGE, Math.max(EDGE, value));
const dropAt = (event) => ({
  left: within(drag.left + event.clientX - drag.x, innerWidth),
  top: within(drag.top + event.clientY - drag.y, innerHeight),
});

function letGo() {
  clearTimeout(press);
  drag = null;
  root.style.transform = '';
  root.style.removeProperty('--pet-tilt');
  root.classList.remove('pet-dragging');
  if (play.read(Date.now())?.pose !== 'held') return;
  play.stop();
  root.classList.add('pet-landed');
  update();
}

cat.addEventListener('pointerdown', (event) => {
  if (event.button !== 0) return;
  moved = false;
  const { left, top } = root.getBoundingClientRect();
  drag = { x: event.clientX, y: event.clientY, left, top, at: event.clientX };
  cat.setPointerCapture(event.pointerId); // a quick flick leaves the cat at once
  // Safari on iOS sends no contextmenu for a long press.
  if (event.pointerType === 'touch') {
    press = setTimeout(() => {
      letGo();
      moved = true;
      openMenu();
    }, 500);
  }
});
cat.addEventListener('pointermove', (event) => {
  if (!drag) return;
  if (!root.classList.contains('pet-dragging')) {
    if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 5) return;
    clearTimeout(press);
    if (root.classList.contains('pet-docked')) return;
    moved = true;
    closeMenu();
    root.classList.remove('pet-landed');
    root.classList.add('pet-dragging');
    touch(play.hold);
  }
  const to = dropAt(event);
  root.style.transform = `translate(${to.left - drag.left}px, ${to.top - drag.top}px)`;
  // Its feet lag behind the hand.
  const tilt = Math.max(-16, Math.min(16, (event.clientX - drag.at) * 1.6));
  root.style.setProperty('--pet-tilt', `${tilt}deg`);
  drag.at = event.clientX;
});
cat.addEventListener('pointerup', (event) => {
  if (root.classList.contains('pet-dragging')) {
    const { left, top } = dropAt(event);
    const right = left + SIZE / 2 > innerWidth / 2;
    const bottom = top + SIZE / 2 > innerHeight / 2;
    corner = {
      right,
      bottom,
      x: Math.round(right ? innerWidth - left - SIZE : left),
      y: Math.round(bottom ? innerHeight - top - SIZE : top),
    };
    store('corner', corner);
    letGo();
    place();
  } else letGo();
});
cat.addEventListener('pointercancel', letGo);

// ---- What a click does -----------------------------------------------------

function go() {
  const { chat } = mood.read(onScreen(), Date.now());
  if (chat) {
    void lovia.openChat(chat, { latest: true }); // where the card is
    return;
  }
  touch(play.stroke);
}

/** The user does something to it: nothing comes of it while it has news to tell. */
function touch(act) {
  const now = Date.now();
  const { pose } = mood.read(onScreen(), now);
  if (serious(pose)) return;
  mood.wake(now);
  act(now, pose === 'sleep');
  update();
}
cat.addEventListener('animationend', (event) => {
  if (event.animationName === 'pet-land') root.classList.remove('pet-landed');
});
cat.addEventListener('click', () => {
  if (moved) moved = false;
  else if (!menu.hidden) closeMenu();
  else go();
});
say.addEventListener('click', go);

const outside = (event) => {
  if (!root.contains(event.target)) closeMenu();
};
function openMenu() {
  ball.textContent = t('ball');
  next.textContent = t('next');
  home.textContent = t('corner');
  hide.textContent = t('hide');
  menu.setAttribute('aria-label', t('name'));
  menu.hidden = false;
  document.addEventListener('pointerdown', outside);
  update();
  menu.querySelector('button:not([hidden])').focus({ preventScroll: true });
}
function closeMenu() {
  if (menu.hidden) return;
  const focused = menu.contains(document.activeElement);
  menu.hidden = true;
  document.removeEventListener('pointerdown', outside);
  update();
  if (focused) cat.focus({ preventScroll: true });
}
cat.addEventListener('contextmenu', (event) => {
  event.preventDefault();
  letGo();
  openMenu();
});
root.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape' || menu.hidden) return;
  event.stopPropagation(); // Escape stops a run elsewhere on the page
  closeMenu();
});
ball.addEventListener('click', () => {
  closeMenu();
  touch(play.throwBall);
});
// The menu stays open: the next one may be the one.
next.addEventListener('click', () => {
  look = names[(names.indexOf(look) + 1) % names.length];
  store('look', look);
  update();
});
home.addEventListener('click', () => {
  corner = null;
  store('corner', null);
  closeMenu();
  place();
});

// ---- Its eyes follow the pointer -------------------------------------------

const NEAR = 320; // px: farther off it looks straight ahead
const still = window.matchMedia('(prefers-reduced-motion: reduce)');
let frame = 0;
document.addEventListener('pointermove', (event) => {
  if (root.dataset.pose !== 'idle' || event.pointerType !== 'mouse') return;
  if (frame || hidden || still.matches) return;
  frame = requestAnimationFrame(() => {
    frame = 0;
    const eyes = cat.querySelector('.pet-eyes');
    if (!eyes || root.classList.contains('pet-docked')) return;
    const { left, top } = root.getBoundingClientRect();
    const x = event.clientX - left - SIZE / 2;
    const y = event.clientY - top - SIZE / 2;
    const far = Math.hypot(x, y);
    // All the way from an arm's length on; less when it is right at its nose.
    const by = far > NEAR ? 0 : 1 / Math.max(far, SIZE);
    eyes.style.setProperty('--look-x', (x * by).toFixed(2));
    eyes.style.setProperty('--look-y', (y * by).toFixed(2));
  });
});

// ---- Hidden, and back ------------------------------------------------------

function setHidden(value) {
  hidden = value;
  play.stop();
  store('hidden', value || null);
  closeMenu();
  place();
  if (value) clearTimeout(timer);
  else if (live) void refresh();
}
hide.addEventListener('click', () => {
  setHidden(true);
  lovia.toast(t('hidden'), { action: { label: t('undo'), run: () => setHidden(false) } });
});
lovia.registerCommand('pet', { description: t('command'), run: () => setHidden(!hidden) });

// The sidebar, the Files panel and the window all change the top bar's width.
if (topbar) new ResizeObserver(place).observe(topbar);
phone.addEventListener('change', place);
place();
