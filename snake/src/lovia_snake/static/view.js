// Snake, to play while the assistant works. A port of Pi's example extension
// (packages/coding-agent/examples/extensions/snake.ts, MIT: see NOTICE), with
// its rules: a 40×15 board, a step every 100 ms, 10 points a diamond, and the
// walls or your own tail end the game.
import { h } from './ui.js';

const { lovia } = window;

const TICK_MS = 100;
const BEST = 'lovia-snake:best';
const STEP = { up: [0, -1], down: [0, 1], left: [-1, 0], right: [1, 0] };
const OPPOSITE = { up: 'down', down: 'up', left: 'right', right: 'left' };
// By physical key, so WASD stays put on other keyboard layouts.
const TURNS = {
  ArrowUp: 'up', KeyW: 'up',
  ArrowDown: 'down', KeyS: 'down',
  ArrowLeft: 'left', KeyA: 'left',
  ArrowRight: 'right', KeyD: 'right',
};
// What a finished run says over the board, by its status.
const NOTICES = { failed: 'snake.failed', cancelled: 'snake.cancelled', waiting: 'snake.waiting' };
const ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19h9a3.5 3.5 0 0 0 0-7h-3a3.5 3.5 0 0 1 0-7h6"/><path d="m16 5 3-2M16 5l3 2"/></svg>';

lovia.addMessages('en', {
  'snake.title': 'Snake',
  'snake.score': 'Score',
  'snake.best': 'Best',
  'snake.start': 'Press an arrow key or Space to start',
  'snake.startTouch': 'Tap to start, swipe to turn',
  'snake.paused': 'Paused',
  'snake.resume': 'Press Space to go on',
  'snake.resumeTouch': 'Tap to go on',
  'snake.over': 'Game over',
  'snake.newBest': 'A new best!',
  'snake.again': 'Press Enter or R to play again',
  'snake.againTouch': 'Tap to play again',
  'snake.done': 'The assistant is done',
  'snake.failed': 'The assistant’s run failed',
  'snake.cancelled': 'The assistant’s run was stopped',
  'snake.waiting': 'The assistant needs you',
  'snake.open': 'Open the chat',
  'snake.keys': 'Arrow keys or WASD to turn · Space to pause · Enter to restart',
  'snake.keysTouch': 'Swipe to turn · Tap to pause',
});
lovia.addMessages('zh', {
  'snake.title': '贪吃蛇',
  'snake.score': '得分',
  'snake.best': '最高',
  'snake.start': '按方向键或空格开始',
  'snake.startTouch': '轻点开始，滑动转向',
  'snake.paused': '已暂停',
  'snake.resume': '按空格继续',
  'snake.resumeTouch': '轻点继续',
  'snake.over': '游戏结束',
  'snake.newBest': '新纪录！',
  'snake.again': '按 Enter 或 R 再来一局',
  'snake.againTouch': '轻点再来一局',
  'snake.done': '助手完成了',
  'snake.failed': '助手的运行出错了',
  'snake.cancelled': '助手的运行已停止',
  'snake.waiting': '助手在等你',
  'snake.open': '打开对话',
  'snake.keys': '方向键或 WASD 转向 · 空格暂停 · Enter 重来',
  'snake.keysTouch': '滑动转向 · 轻点暂停',
});

document.head.append(
  h('link', { rel: 'stylesheet', href: new URL('./snake.css', import.meta.url).href }),
);

// ------------------------------------------------------------------ rules -

function newGame(cols, rows) {
  const x = Math.floor(cols / 2);
  const y = Math.floor(rows / 2);
  const snake = [{ x, y }, { x: x - 1, y }, { x: x - 2, y }];
  return {
    cols, rows, snake, food: spawnFood(snake, cols, rows),
    dir: 'right', next: 'right', score: 0,
    status: 'ready', // ready | running | paused | over
    beat: false, // passed an earlier best
  };
}

/** A free cell, or null when the snake fills the board. */
function spawnFood(snake, cols, rows) {
  const taken = new Set(snake.map((s) => s.y * cols + s.x));
  const free = [];
  for (let i = 0; i < cols * rows; i++) if (!taken.has(i)) free.push(i);
  if (!free.length) return null;
  const i = free[Math.floor(Math.random() * free.length)];
  return { x: i % cols, y: Math.floor(i / cols) };
}

function step(game) {
  game.dir = game.next;
  const [dx, dy] = STEP[game.dir];
  const head = { x: game.snake[0].x + dx, y: game.snake[0].y + dy };
  if (
    head.x < 0 || head.y < 0 || head.x >= game.cols || head.y >= game.rows ||
    game.snake.some((s) => s.x === head.x && s.y === head.y)
  ) {
    game.status = 'over';
    return;
  }
  game.snake.unshift(head);
  if (game.food && head.x === game.food.x && head.y === game.food.y) {
    game.score += 10;
    game.food = spawnFood(game.snake, game.cols, game.rows);
    if (!game.food) game.status = 'over'; // the whole board: nothing left to eat
  } else {
    game.snake.pop();
  }
}

function readBest() {
  try {
    return Number(localStorage.getItem(BEST)) || 0;
  } catch {
    return 0; // storage blocked: the best lasts as long as the page
  }
}

function saveBest(score) {
  try {
    localStorage.setItem(BEST, String(score));
  } catch { /* storage blocked */ }
}

// Kept while the view is closed, which pauses it: reopening picks it up.
let game = null;
let best = readBest();

// ------------------------------------------------------------------- view -

const t = (key, params) => lovia.t(key, params);

function mount(el) {
  const touch = matchMedia('(pointer: coarse)').matches;
  const fresh = () => ((el.clientWidth || innerWidth) < 520 ? newGame(20, 20) : newGame(40, 15));
  if (!game) game = fresh();

  const score = h('b');
  const top = h('b');
  const canvas = h('canvas', { role: 'img', 'aria-label': t('snake.title') });
  const board = h('div', { class: 'snake-board', tabindex: 0 }, canvas);
  // Under the board, as Pi's footer: what to press, or why it stopped.
  const heading = h('b');
  const hint = h('span');
  const open = h('button', { type: 'button', class: 'snake-open' }, t('snake.open'));
  const status = h('p', { class: 'snake-status', 'aria-live': 'polite' }, heading, hint, open);
  const probe = h('span', { hidden: true });
  el.replaceChildren(
    h(
      'div',
      { class: 'snake' },
      h('div', { class: 'snake-bar' },
        h('span', {}, t('snake.score'), ' ', score),
        h('span', {}, t('snake.best'), ' ', top)),
      board,
      status,
      probe,
    ),
  );

  let timer = 0;
  let notice = null; // { sessionId, status } of a run that finished meanwhile
  let cell = 0;
  let colors = {};

  const resolveColors = () => {
    // The page's tokens as the canvas takes them: var() and color-mix() resolved.
    const color = (css) => {
      probe.style.color = css;
      return getComputedStyle(probe).color;
    };
    colors = {
      board: color('var(--lv-surface-2)'),
      body: color('color-mix(in srgb, var(--lv-accent) 70%, var(--lv-surface-2))'),
      head: color('var(--lv-accent)'),
      food: color('var(--lv-danger)'),
    };
  };

  const paint = () => {
    score.textContent = String(game.score);
    top.textContent = String(best);
    const { cols, rows } = game;
    const ctx = canvas.getContext('2d');
    const scale = canvas.width / (cols * cell) || 1;
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.fillStyle = colors.board;
    ctx.fillRect(0, 0, cols * cell, rows * cell);
    if (game.food) {
      // A diamond, as Pi draws it.
      const cx = (game.food.x + 0.5) * cell;
      const cy = (game.food.y + 0.5) * cell;
      const r = cell * 0.42;
      ctx.fillStyle = colors.food;
      ctx.beginPath();
      ctx.moveTo(cx, cy - r);
      ctx.lineTo(cx + r, cy);
      ctx.lineTo(cx, cy + r);
      ctx.lineTo(cx - r, cy);
      ctx.fill();
    }
    const pad = Math.max(1, cell * 0.08);
    for (let i = game.snake.length - 1; i >= 0; i--) {
      const { x, y } = game.snake[i];
      ctx.fillStyle = i ? colors.body : colors.head;
      ctx.beginPath();
      ctx.roundRect(x * cell + pad, y * cell + pad, cell - 2 * pad, cell - 2 * pad, cell * 0.25);
      ctx.fill();
    }

    const state = game.status;
    let said = { paused: 'snake.paused', over: game.beat ? 'snake.newBest' : 'snake.over' }[state];
    if (notice) said = NOTICES[notice.status] ?? 'snake.done';
    heading.textContent = said ? t(said) : '';
    heading.hidden = !said;
    const key = { ready: 'snake.start', paused: 'snake.resume', over: 'snake.again' }[state];
    hint.textContent = t(`${key ?? 'snake.keys'}${touch ? 'Touch' : ''}`);
    open.hidden = !notice?.sessionId;
    status.dataset.state = notice ? 'notice' : state;
  };

  const fit = () => {
    const { cols, rows } = game;
    const room = Math.max(120, innerHeight * 0.62);
    cell = Math.max(4, Math.floor(Math.min((board.clientWidth - 2) / cols, room / rows, 28)));
    const dpr = devicePixelRatio || 1;
    canvas.style.width = `${cols * cell}px`;
    canvas.style.height = `${rows * cell}px`;
    canvas.width = Math.round(cols * cell * dpr);
    canvas.height = Math.round(rows * cell * dpr);
    paint();
  };

  const tick = () => {
    step(game);
    if (game.score > best) {
      if (best > 0) game.beat = true;
      best = game.score;
      saveBest(best);
    }
    if (game.status === 'over') halt();
    else paint();
  };

  const play = () => {
    notice = null;
    game.status = 'running';
    clearInterval(timer);
    timer = setInterval(tick, TICK_MS);
    paint();
  };

  /** Stop the clock; a running game pauses. */
  function halt() {
    clearInterval(timer);
    timer = 0;
    if (game.status === 'running') game.status = 'paused';
    paint();
  }

  const restart = () => {
    game = fresh();
    fit();
    play();
  };

  const turn = (dir) => {
    if (game.status === 'over') return;
    if (dir !== OPPOSITE[game.dir]) game.next = dir;
    if (game.status !== 'running') play();
  };

  // Space, or a tap: start, pause, go on, play again.
  const toggle = () => {
    if (game.status === 'running') halt();
    else if (game.status === 'over') restart();
    else play();
  };

  const onKey = (e) => {
    if (e.defaultPrevented || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
    const target = e.target instanceof Element ? e.target : null;
    if (target?.closest('input, textarea, select, [contenteditable]')) return;
    if (target === open && (e.code === 'Space' || e.code === 'Enter')) return; // the button's own
    if (TURNS[e.code]) turn(TURNS[e.code]);
    else if (e.code === 'Space') toggle();
    else if (['Enter', 'NumpadEnter', 'KeyR'].includes(e.code) && game.status !== 'running') restart();
    else return;
    e.preventDefault();
  };

  // Swipe to turn (each 24px of a drag is one turn); a tap is Space.
  let from = null;
  let swiped = false;
  board.addEventListener('pointerdown', (e) => {
    from = { x: e.clientX, y: e.clientY };
    swiped = false;
  });
  board.addEventListener('pointermove', (e) => {
    if (!from) return;
    const dx = e.clientX - from.x;
    const dy = e.clientY - from.y;
    if (Math.max(Math.abs(dx), Math.abs(dy)) < 24) return;
    turn(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 'right' : 'left') : dy > 0 ? 'down' : 'up');
    from = { x: e.clientX, y: e.clientY };
    swiped = true;
  });
  board.addEventListener('pointerup', () => {
    if (from && !swiped) toggle();
    from = null;
  });
  board.addEventListener('pointercancel', () => { from = null; });
  open.addEventListener('click', () => {
    if (notice?.sessionId) void lovia.openChat(notice.sessionId);
  });

  const onHide = () => { if (document.hidden) halt(); };
  const offRun = lovia.on('lifecycle', ({ event, data }) => {
    if (event !== 'run_finished' || !data || data.status === 'interrupted') return;
    // A subagent task's own run: the chat that started it goes on.
    if (String(data.source ?? '').startsWith('subagent:')) return;
    notice = { sessionId: data.session_id ?? null, status: data.status };
    halt();
  });
  const offTheme = lovia.on('theme', () => {
    resolveColors();
    paint();
  });
  const resize = new ResizeObserver(fit);

  addEventListener('keydown', onKey);
  document.addEventListener('visibilitychange', onHide);
  resolveColors();
  fit();
  resize.observe(board);
  board.focus({ preventScroll: true });

  return () => {
    halt();
    offRun();
    offTheme();
    resize.disconnect();
    removeEventListener('keydown', onKey);
    document.removeEventListener('visibilitychange', onHide);
  };
}

lovia.registerView('snake', {
  title: t('snake.title'),
  nav: { icon: ICON },
  render: mount,
});
