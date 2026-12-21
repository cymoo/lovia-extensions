// The cat, one drawing per pose, in any of the looks of looks.js. What moves is
// an element of its own laid over the others: the browser moves a whole element
// without painting it again, which it can't do for a part of a drawing.

/** @typedef {import('./looks.js').Look} Look */

const layer = (body, cls = '') =>
  `<svg class="${cls}" viewBox="0 0 72 72" aria-hidden="true">${body}</svg>`;

/** A stroke with an outline: `d` drawn twice, then its tip. */
const tail = (cat, d, tip) =>
  `<path class="pet-line" style="stroke-width:11.4" d="${d}"/>` +
  `<path stroke="${cat.tail}" stroke-width="6.6" d="${d}"/>` +
  `<path stroke="${cat.tip}" stroke-width="6.6" d="${tip}"/>`;
const tailLow = (cat) => tail(cat, 'M50 62c12 1 18-6 14-15', 'M64.5 52c.2-2-.1-3.5-.6-5');
const tailLeft = (cat) =>
  tail(cat, 'M22 62c-12 1-18-5-15-13', 'M6.4 53.5c-.2-1.6 0-3 .6-4.5');
const tailUp = (cat) =>
  tail(cat, 'M50 62c16 0 14-17 14-29 0-7 1-10 4-13', 'M64.2 29c.3-4 1.5-6.8 3.8-9');

const paws = (cat, ...at) =>
  at
    .map(
      ([x, y, rx, ry]) =>
        `<ellipse class="pet-line" fill="${cat.paw ?? cat.fur}" cx="${x}" cy="${y}" rx="${rx}" ry="${ry}"/>`,
    )
    .join('');

/** An outline filled with `fur`, and markings that stay inside it. */
const marked = (id, d, fur, marks) =>
  `<clipPath id="pet-${id}"><path d="${d}"/></clipPath><path fill="${fur}" d="${d}"/>` +
  `<g clip-path="url(#pet-${id})">${marks}</g><path class="pet-line" d="${d}"/>`;

const HEAD = 'M36 14C50 14 60 22 61 34.5 62 47 50 52 36 52S10 47 11 34.5C12 22 22 14 36 14Z';
const EARS = ['M13 27 14.5 9.5 29 16.5Z', 'M59 27 57.5 9.5 43 16.5Z'];
const EARS_DOWN = ['M23 16 3 27.5 12.5 36Z', 'M49 16 69 27.5 59.5 36Z'];
const INSIDE_EARS = '<path class="pet-pink" d="m17.2 19 .7-5.5 5 2.7ZM54.8 19l-.7-5.5-5 2.7Z"/>';
const WHISKERS =
  '<path class="pet-face" style="stroke-width:1.2" d="m8 40 6 .5M9 45l5.5-1M64 40l-6 .5M63 45l-5.5-1"/>';
const CHEEKS =
  '<g class="pet-pink" opacity=".75"><ellipse cx="17.5" cy="42" rx="3.2" ry="1.9"/><ellipse cx="54.5" cy="42" rx="3.2" ry="1.9"/></g>';
const NOSE = '<path class="pet-pink" d="M34 40h4l-2 2.2Z"/>';

const ears = ([left, right], one, two) =>
  `<path class="pet-line" fill="${one}" d="${left}"/><path class="pet-line" fill="${two}" d="${right}"/>`;
const head = (cat, face, down = false) =>
  ears(down ? EARS_DOWN : EARS, cat.ear, cat.ear2 ?? cat.ear) +
  (down ? '' : INSIDE_EARS) +
  marked('head', HEAD, cat.fur, cat.face) +
  WHISKERS +
  CHEEKS +
  face +
  NOSE;

const trunk = (cat) =>
  cat.fat
    ? 'M19 45c-9 8-9 22 1 22h32c10 0 10-14 1-22Z'
    : 'M21 45c-6 8-6 22 1 22h28c7 0 7-14 1-22Z';
const body = (cat) =>
  marked('body', trunk(cat), cat.fur, cat.coat ?? '') +
  paws(cat, [28.5, 64.8, 6, 3.8], [43.5, 64.8, 6, 3.8]);

// ---- Faces -----------------------------------------------------------------

const EYES = [24.5, 47.5];
const each = (draw) => EYES.map(draw).join('');

/** Its eyes, in what stays, what looks about, and what lies over that. */
function eyes(cat, y = 35, r = 6, drowsy = cat.drowsy) {
  if (!cat.eye) {
    const dots = [27.5, 44.5].map(
      (x) =>
        `<ellipse class="pet-ink" cx="${x}" cy="${y - 1}" rx="${r * 0.53}" ry="${r * 0.7}"/><circle fill="#fff" cx="${x + 1.1}" cy="${y - 2.6}" r="1.1"/>`,
    );
    return ['', dots.join(''), ''];
  }
  const pupil = (x, i) => {
    const at = x + (i ? -1 : 1) * (cat.cross ?? 0);
    return (
      `<circle class="pet-ink" cx="${at}" cy="${y + 0.2}" r="${r * 0.64}"/>` +
      `<circle fill="#fff" cx="${at + 1.5}" cy="${y - 1.7}" r="1.5"/><circle fill="#fff" cx="${at - 1.3}" cy="${y + 1.7}" r=".7"/>`
    );
  };
  const lid = (x) =>
    `<path fill="${cat.fur}" stroke="${cat.fur}" stroke-width="3" d="M${x - r} ${y - 2}a${r} ${r - 1.4} 0 0 1 ${2 * r} 0Z"/>` +
    `<path class="pet-face" d="M${x - r - 0.6} ${y - 0.6}h${2 * r + 1.2}"/>`;
  return [
    each((x) => `<circle fill="${cat.eye}" cx="${x}" cy="${y}" r="${r}"/>`),
    each(pupil),
    each(
      (x) => `<circle class="pet-line" style="stroke-width:1.9" cx="${x}" cy="${y}" r="${r}"/>`,
    ) + (drowsy ? each(lid) : ''),
  ];
}
/** Eyes that blink and look about. */
const lively = (cat) => {
  const [under, pupils, over] = eyes(cat);
  return `<span class="pet-eyes">${layer(under)}${layer(pupils, 'pet-pupils')}${layer(over)}</span>`;
};
const wide = (cat) => eyes(cat, 34, 6.5, false).join('');

const bold = (d) => `<path class="pet-face" style="stroke-width:3" d="${d}"/>`;
const SMILING = bold(each((x) => `M${x - 4.5} 36.5c2-4.8 7-4.8 9 0`));
const SHUT = bold(each((x) => `M${x - 4} 35c2 2.6 6 2.6 8 0`));
const HURT = bold('m21 33 6.5 3-6.5 3M51 33l-6.5 3 6.5 3');

const lips = (cat) => (cat.lips ? `style="stroke:${cat.lips}"` : '');
const oh = (cat, rx = 2.1, ry = 2.6) =>
  `<ellipse class="pet-ink" ${cat.lips ? `stroke="${cat.lips}" stroke-width="1.4"` : ''} cx="36" cy="46" rx="${rx}" ry="${ry}"/>`;
const grin = (cat) =>
  `<path class="pet-ink" ${cat.lips ? `stroke="${cat.lips}" stroke-width="1.4"` : ''} d="M31 43.5h10c0 7-10 7-10 0Z"/>` +
  '<path class="pet-tongue" d="M33.2 47c1.5-1 4.1-1 5.6 0-1.2 2-4.4 2-5.6 0Z"/>';
const TONGUE =
  '<path class="pet-tongue pet-line" style="stroke-width:1.3" d="M33.8 45h4.4v2.6a2.2 2.2 0 0 1-4.4 0Z"/>';
const mouth = (cat) =>
  cat.mouth === 'oh'
    ? oh(cat, 1.9, 2.2)
    : (cat.mouth === 'tongue' ? TONGUE : '') +
      `<path class="pet-face" ${lips(cat)} d="M32 43.8c.8 2 3.5 2 4 0 .5 2 3.2 2 4 0"/>`;

// ---- Poses -----------------------------------------------------------------

/** A ball of yarn round (x, y). */
const yarn = (x, y) =>
  `<g transform="translate(${x - 10.2} ${y - 10.2}) scale(.6)"><circle class="pet-line" style="stroke-width:4" fill="#f0997b" cx="17" cy="17" r="14.5"/><path stroke="#993c1d" stroke-width="2.4" d="M6 12c8-1 17 4 21 13M12 5c8 2 15 8 17 15M4 20c6 0 12 4 14 10"/></g>`;
const ARM = 'M53 58c8-4 11-14 12-27';

/** @type {Record<string, (cat: Look) => string>} */
const POSES = {
  // What the chats are doing (mood.js).
  idle: (cat) =>
    layer(tailLow(cat), 'pet-swing') + layer(body(cat) + head(cat, mouth(cat))) + lively(cat),
  run: (cat) =>
    layer(
      tailLow(cat) +
        body(cat) +
        head(cat, eyes(cat, 36).join('') + (cat.mouth === 'tongue' ? mouth(cat) : '')) +
        '<rect class="pet-line" fill="#6c7788" x="15" y="50" width="42" height="18" rx="3.5"/><circle fill="#f8f4ea" opacity=".8" cx="36" cy="59" r="2.6"/>',
    ) +
    layer(paws(cat, [13, 63.5, 5, 4.2]), 'pet-tap') +
    layer(paws(cat, [59, 63.5, 5, 4.2]), 'pet-tap pet-late'),
  wait: (cat) =>
    layer(tailLeft(cat) + body(cat) + head(cat, wide(cat) + oh(cat))) +
    layer(
      `<path class="pet-line" style="stroke-width:13" d="${ARM}"/><path stroke="${cat.paw ?? cat.fur}" stroke-width="8.2" d="${ARM}"/><circle class="pet-pink" cx="65" cy="30.5" r="2.5"/>`,
      'pet-wave',
    ),
  done: (cat) =>
    layer(tailUp(cat), 'pet-swing') + layer(body(cat) + head(cat, SMILING + grin(cat))),
  fail: (cat) =>
    layer(
      tail(cat, 'M46 64h20', 'M62 64h4') +
        body(cat) +
        `<g transform="translate(0 5)">${head(
          cat,
          `${HURT}<path class="pet-face" ${lips(cat)} d="M32.5 47c2-2.2 5-2.2 7 0"/>`,
          true,
        )}</g>`,
    ),
  sleep: (cat) =>
    layer(
      `<path class="pet-line" fill="${cat.nap ?? cat.tail}" d="M8 55c0-14 12-22 29-22s31 8 31 21c0 9-8 13-18 13H22C13 67 8 63 8 55Z"/>` +
        `<g transform="translate(-1 26) scale(.78)">${head(cat, SHUT)}</g>` +
        tail(cat, 'M63 55c1 8-8 10-17 10H29', 'M34 65h-5'),
    ),

  // What the user's hand does to it (play.js).
  pet: (cat) =>
    layer(tailUp(cat), 'pet-swing') +
    layer(body(cat)) +
    layer(head(cat, SMILING + mouth(cat)), 'pet-nuzzle'),
  back: (cat) =>
    layer(
      `<path class="pet-line" fill="${cat.back.fur}" d="${trunk(cat)}"/>` +
        ears(EARS, cat.ear2 ?? cat.ear, cat.ear) +
        marked('head', HEAD, cat.back.fur, cat.back.face),
    ) + layer(tail(cat, 'M37 62c12 5 24 1 23-9', 'M60.3 56c.1-1 0-2-.3-3'), 'pet-flick'),
  held: (cat) =>
    layer(
      tail(cat, 'M43 77c10 3 15-3 12-10', 'M55.9 70.5c.1-1.3-.2-2.5-.9-3.5') +
        marked(
          'long',
          cat.fat
            ? 'M23 46c-8 12-8 37 2 37h22c10 0 10-25 2-37Z'
            : 'M25 46c-5 12-5 37 2 37h18c7 0 7-25 2-37Z',
          cat.fur,
          `<g transform="translate(0 6) scale(1 1.05)">${cat.coat ?? ''}</g>`,
        ) +
        paws(cat, [28.5, 84, 5, 6], [43.5, 84, 5, 6], [24, 59, 4.4, 6.6], [48, 59, 4.4, 6.6]) +
        head(cat, wide(cat) + oh(cat)),
    ),
  yawn: (cat) =>
    layer(
      tailLow(cat) +
        body(cat) +
        head(cat, `${SHUT}${oh(cat, 4.4, 4.4)}<ellipse class="pet-tongue" cx="36" cy="48.2" rx="2.7" ry="1.7"/>`),
    ),
  ball: (cat) =>
    layer(tailUp(cat), 'pet-swing') + layer(body(cat) + head(cat, mouth(cat))) + lively(cat),
  hug: (cat) =>
    layer(tailUp(cat), 'pet-swing') +
    layer(
      body(cat) +
        head(cat, SMILING + mouth(cat)) +
        yarn(36, 59.5) +
        paws(cat, [26, 60, 4.6, 5.2], [46, 60, 4.6, 5.2]),
    ),
};

const HEART = layer(
  '<path d="M62 7c-5.5-3.7-7-6.3-5-8.7 1.7-1.8 4.2-.9 5 1 .8-1.9 3.3-2.8 5-1 2 2.4.5 5-5 8.7Z"/>',
  'pet-heart',
);
/** What doesn't hop or breathe with the cat. @type {Record<string, (cat: Look) => string>} */
const BESIDE = {
  wait: () =>
    layer('<circle cx="7.5" cy="11" r="8.5"/><path d="M7.5 6.5v5M7.5 15.3v.1"/>', 'pet-badge'),
  fail: () =>
    layer('<circle cx="62.5" cy="13" r="8.5"/><path d="m59.5 10 6 6M65.5 10l-6 6"/>', 'pet-badge'),
  sleep: () => layer('<path d="M53 18h6l-6 7h6M62 9.5h4.5l-4.5 5h4.5"/>', 'pet-zz'),
  pet: () => HEART,
  hug: () => HEART,
  ball: (cat) =>
    `<span class="pet-toy">${layer(yarn(5, 60), 'pet-ball')}${layer(paws(cat, [20, 61.5, 5.5, 4.6]), 'pet-bat')}</span>`,
};

/** The markup of `cat` in `pose`. @param {Look} cat @param {string} pose */
export const drawCat = (cat, pose) =>
  `<span class="pet-body">${POSES[pose](cat)}</span>${BESIDE[pose]?.(cat) ?? ''}`;
