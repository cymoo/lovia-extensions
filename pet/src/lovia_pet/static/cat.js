// The cat, one drawing per pose. What moves is an <svg> of its own laid over
// the others: the browser moves a whole element without painting it again,
// which it can't do for a part of a drawing.

const layer = (body, cls = '') =>
  `<svg class="${cls}" viewBox="0 0 72 72" aria-hidden="true">${body}</svg>`;

/** A stroke with an outline: `d` drawn twice, then its dark tip. */
const tail = (d, tip) =>
  `<path class="pet-t1" d="${d}"/><path class="pet-t2" d="${d}"/><path class="pet-t3" d="${tip}"/>`;

const TAIL_LOW = tail('M49 62c11 1 17-6 13-15', 'M63.3 52c.2-2-.3-3.5-1.3-5');
const TAIL_LEFT = tail('M23 62c-11 1-17-5-14-13', 'M8.4 53.5c-.2-1.6 0-3 .6-4.5');
const TAIL_UP = tail('M49 62c15 0 14-17 14-29 0-7 1-10 4-13', 'M63.2 29c.3-4 1.5-6.8 3.8-9');
const TAIL_FLAT = tail('M46 64h19', 'M61 64h4');

const EARS =
  '<path class="pet-patch pet-line" d="M16 27 17.5 7.5 32 16Z"/><path class="pet-fur" d="M56 27 54.5 7.5 40 16Z"/><path class="pet-pink" d="m20 19 .6-6.5 5 3ZM52 19l-.6-6.5-5 3Z"/>';
const EARS_DOWN =
  '<path class="pet-patch pet-line" d="M24 17 4 27.5 16 36Z"/><path class="pet-fur" d="M48 17 68 27.5 56 36Z"/>';

const eyes = (x1, x2, y, rx, ry, [gx, gy, gr]) =>
  [x1, x2]
    .map(
      (x) =>
        `<ellipse class="pet-ink" cx="${x}" cy="${y}" rx="${rx}" ry="${ry}"/><circle class="pet-glint" cx="${x + gx}" cy="${y + gy}" r="${gr}"/>`,
    )
    .join('');

const sitting = (face, { ears = EARS, drop = 0 } = {}) =>
  '<path class="pet-fur" d="M23 44c-5 8-5 23 0 23h26c5 0 5-15 0-23Z"/>' +
  '<ellipse class="pet-fur" cx="29.5" cy="64.5" rx="5.5" ry="3.7"/><ellipse class="pet-fur" cx="42.5" cy="64.5" rx="5.5" ry="3.7"/>' +
  `<g transform="translate(0 ${drop})">${ears}` +
  '<ellipse class="pet-fur" cx="36" cy="32" rx="22" ry="18"/>' +
  '<path class="pet-patch" d="M33 14.2A22 18 0 0 0 14.2 34.5C23 35 32 27 33 14.2Z"/>' +
  '<path class="pet-stripe" d="M40 18v3.5M46 20v3"/>' +
  '<ellipse class="pet-line" cx="36" cy="32" rx="22" ry="18"/>' +
  '<path class="pet-face pet-thin" d="m17 38.5 5 .6M18.5 43l4.6-.8M55 38.5l-5 .6M53.5 43l-4.6-.8"/>' +
  `${face}<path class="pet-pink" d="M33.8 37.8h4.4L36 40.2Z"/></g>`;

const PAW = '<ellipse class="pet-fur" cx="14.5" cy="63" rx="5" ry="4.2"/>';
const PAW_2 = '<ellipse class="pet-fur" cx="57.5" cy="63" rx="5" ry="4.2"/>';

const POSES = {
  idle: () =>
    layer(TAIL_LOW, 'pet-swing') +
    layer(
      sitting('<path class="pet-face" d="M32.5 41.5c1 1.8 3 1.8 3.5 0 .5 1.8 2.5 1.8 3.5 0"/>'),
    ) +
    layer(eyes(27.5, 44.5, 34, 3.2, 4.2, [1.1, -1.6, 1.1]), 'pet-blink'),
  run: () =>
    layer(
      TAIL_LOW +
        sitting(eyes(28.5, 43.5, 37.5, 3, 3.6, [0.8, 1.5, 1.1]), { drop: 1 }) +
        '<rect class="pet-laptop" x="16" y="48" width="40" height="19" rx="3.5"/><circle class="pet-logo" cx="36" cy="57.5" r="2.6"/>',
    ) +
    layer(PAW, 'pet-tap') +
    layer(PAW_2, 'pet-tap pet-late'),
  wait: () =>
    layer(
      TAIL_LEFT +
        sitting(
          `${eyes(27.5, 44.5, 33.5, 4, 5.2, [1.5, -2.1, 1.5])}<ellipse class="pet-ink" cx="36" cy="44" rx="2" ry="2.5"/>`,
        ),
    ) +
    layer(
      '<path class="pet-t1 pet-arm1" d="M51 57c7-4 11-14 12-29"/><path class="pet-t2 pet-arm2" d="M51 57c7-4 11-14 12-29"/><circle class="pet-pink" cx="63" cy="27.5" r="2.5"/>',
      'pet-wave',
    ),
  done: () =>
    layer(TAIL_UP, 'pet-swing') +
    layer(
      sitting(
        '<path class="pet-face pet-bold" d="M23.5 36c1.8-4.5 6.2-4.5 8 0M40.5 36c1.8-4.5 6.2-4.5 8 0"/><path class="pet-ink" d="M31.5 41.5h9c0 6-9 6-9 0Z"/><ellipse class="pet-pink" cx="22" cy="40.5" rx="3" ry="1.9"/><ellipse class="pet-pink" cx="50" cy="40.5" rx="3" ry="1.9"/>',
      ),
    ),
  fail: () =>
    layer(
      TAIL_FLAT +
        sitting(
          '<path class="pet-face pet-bold" d="m24 33 6.5 3-6.5 3M48 33l-6.5 3 6.5 3"/><path class="pet-face" d="M32.5 45c2-2.2 5-2.2 7 0"/>',
          { ears: EARS_DOWN, drop: 6 },
        ),
    ),
  sleep: () =>
    layer(
      '<path class="pet-fur" d="M6 55c0-13 13-21 30-21s30 8 30 20c0 9-8 13-18 13H20C11 67 6 63 6 55Z"/>' +
        '<path class="pet-patch" d="M41 35.5c9 .6 17 3.8 21 9-4 5-19 3-21-9Z"/>' +
        '<path class="pet-patch pet-line" d="M11 45 11.5 31 22 37.5Z"/><path class="pet-fur" d="M41 45 40 31 30 37.5Z"/>' +
        '<ellipse class="pet-fur" cx="26" cy="50" rx="17" ry="13.5"/>' +
        '<path class="pet-patch" d="M24 37.7A17 13.5 0 0 0 9.3 52C17 52 23.5 46 24 37.7Z"/>' +
        '<ellipse class="pet-line" cx="26" cy="50" rx="17" ry="13.5"/>' +
        '<path class="pet-face pet-bold" d="M16 52c1.6 2 4.4 2 6 0M30 52c1.6 2 4.4 2 6 0"/><path class="pet-pink" d="M24.2 54.5h3.6L26 56.5Z"/>' +
        tail('M62 54c1 8-8 10-17 10H25', 'M30 64h-5'),
    ),
};

/** What doesn't hop or breathe with the cat. */
const BESIDE = {
  wait: () =>
    layer('<circle cx="9.5" cy="14" r="8.5"/><path d="M9.5 9.5v5M9.5 18.3v.1"/>', 'pet-badge'),
  fail: () =>
    layer('<circle cx="61" cy="14" r="8.5"/><path d="m58 11 6 6M64 11l-6 6"/>', 'pet-badge'),
  sleep: () =>
    layer('<path d="M53 18h6l-6 7h6M62 9.500h4.500l-4.500 5h4.500"/>', 'pet-zz'),
};

/** The markup of the cat in `pose`. @param {import('./mood.js').Mood['pose']} pose */
export const drawCat = (pose) =>
  `<span class="pet-body">${POSES[pose]()}</span>${BESIDE[pose]?.() ?? ''}`;
