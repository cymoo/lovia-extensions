// The cats to choose from. All of them take the same poses (cat.js); a look is
// its colours, its markings and what is silly about its face.

/**
 * @typedef {object} Look
 * @property {string} fur
 * @property {string} ear
 * @property {string} [ear2] The right ear's, when it isn't the left one's.
 * @property {string} tail
 * @property {string} tip The tail's.
 * @property {string} [paw] The fur's, unless given.
 * @property {string} [nap] The curled-up body's; the tail's, unless given.
 * @property {string} [eye] The iris; without one its eyes are two dark dots.
 * @property {number} [cross] How far its pupils sit towards the nose.
 * @property {boolean} [drowsy] Its lids hang half down.
 * @property {'tongue' | 'oh'} [mouth] A closed one, unless given.
 * @property {string} [lips] Its mouth's outline, where the face is dark.
 * @property {boolean} [fat]
 * @property {string} face Markings, clipped to the head.
 * @property {string} [coat] Markings, clipped to the body.
 * @property {{ fur: string, face: string }} back The head and body from behind.
 */

const shaded = (cap, dark, light) =>
  `<path fill="${cap}" d="M5 5h62v27c-7-7-16-7-21-1-4-5-16-5-20 0-5-6-14-6-21 1Z"/>` +
  `<path stroke="${dark}" stroke-width="2.6" d="M30 17.5V22M36 16.5V23M42 17.5V22"/>` +
  `<path stroke="${light}" stroke-width="2.2" d="m12 38 4 .8M60 38l-4 .8"/>`;
const sides = (colour) =>
  `<path fill="${colour}" d="M12 40h13c-4 9-5 18-2 28H12ZM60 40H47c4 9 5 18 2 28h11Z"/>`;
const stripes = (colour) =>
  `<path stroke="${colour}" stroke-width="3" d="M29.5 16v7M36 15v9M42.5 16v7"/>`;

/** The first is the one it starts as. @type {Record<string, Look>} */
export const LOOKS = {
  silver: {
    fur: '#f5f6f7',
    ear: '#bcc2cc',
    tail: '#d5d9df',
    tip: '#8a91a0',
    eye: '#9cc06c',
    mouth: 'tongue',
    face: shaded('#c3c8d1', '#8a91a0', '#a9afbb'),
    coat: sides('#cfd4db'),
    back: { fur: '#d5d9df', face: stripes('#8a91a0') },
  },
  golden: {
    fur: '#fdf1dc',
    ear: '#dfa866',
    tail: '#ecc48d',
    tip: '#a26d38',
    eye: '#86b277',
    mouth: 'oh',
    face: shaded('#e8bb80', '#a87340', '#d09a5c'),
    coat: sides('#efcb99'),
    back: { fur: '#ecc48d', face: stripes('#a87340') },
  },
  orange: {
    fur: '#f7b667',
    ear: '#f7b667',
    tail: '#f7b667',
    tip: '#d97f2f',
    paw: '#fff4e4',
    eye: '#f7e08a',
    drowsy: true,
    fat: true,
    face:
      '<path fill="#fff4e4" d="M36 36c-10 0-15 5-15 10 0 8 30 8 30 0 0-5-5-10-15-10Z"/>' +
      '<path stroke="#d97f2f" stroke-width="3" d="M29.5 16v5M36 15v7M42.5 16v5M12 34l5 1M60 34l-5 1"/>',
    coat:
      '<path fill="#fff4e4" d="M36 46c-9 0-11 22 0 22s9-22 0-22Z"/>' +
      '<path stroke="#d97f2f" stroke-width="3" d="m16 55 5 1M56 55l-5 1"/>',
    back: { fur: '#f7b667', face: stripes('#d97f2f') },
  },
  tuxedo: {
    fur: '#fffdf8',
    ear: '#55525f',
    tail: '#55525f',
    tip: '#fffdf8',
    eye: '#f3cf57',
    cross: 1.7,
    face:
      '<path fill="#55525f" d="M5 5h31c0 11-5 20-14 21-6 1-10 5-17 6ZM67 5H36c0 11 5 20 14 21 6 1 10 5 17 6Z"/>' +
      '<path fill="#55525f" d="M39 42.5c5-2 9 0 8 3.5s-7 3-8-3.5Z"/>',
    coat: '<path fill="#55525f" d="M60 44H48c-3 6 0 13 12 14Z"/>',
    back: { fur: '#55525f', face: '' },
  },
  siamese: {
    fur: '#f7ead8',
    ear: '#6b5146',
    tail: '#6b5146',
    tip: '#513b33',
    paw: '#6b5146',
    nap: '#ead6bf',
    eye: '#7cbcec',
    cross: -1.5,
    lips: '#f7ead8',
    face:
      '<path fill="#cdb5a1" d="M36 21c-14 0-20 9-19 17 1 9 10 13 19 13s18-4 19-13c1-8-5-17-19-17Z"/>' +
      '<path fill="#6b5146" d="M36 29c-6 0-10 7-9.5 13 .5 5 5 8 9.5 8s9-3 9.5-8c.5-6-3.5-13-9.5-13Z"/>',
    back: { fur: '#f7ead8', face: '<path fill="#ead6bf" d="M5 5h62v18c-18 7-44 7-62 0Z"/>' },
  },
  grey: {
    fur: '#f8f4ea',
    ear: '#9297a8',
    ear2: '#f8f4ea',
    tail: '#f8f4ea',
    tip: '#9297a8',
    face:
      '<path fill="#9297a8" d="M5 5h28c0 16-8 29-28 29Z"/>' +
      '<path stroke="#9297a8" stroke-width="3" d="M40 17v4M46 19v3"/>',
    back: {
      fur: '#f8f4ea',
      face:
        '<path fill="#9297a8" d="M67 5H39c0 16 8 29 28 29Z"/>' +
        '<path stroke="#9297a8" stroke-width="3" d="M32 17v5M26 19v3"/>',
    },
  },
};
