// What the cat does under the user's hand. It never outlasts news of a chat:
// pet.js ends it then. As in mood.js, no DOM and no clock: the time is passed in.

/** How long each lasts; the ball's is also the length of its animation. */
export const LASTS = { pet: 1900, back: 3200, yawn: 1300, ball: 3100, hug: 1900, held: Infinity };
/** So many strokes within so long, and it has had enough. */
export const TOO_MANY = 5;
export const WITHIN = 2200;

/** @typedef {{ pose: keyof typeof LASTS, since: number, until: number }} Act */

export function createPlay() {
  /** @type {Act | null} */
  let act = null;
  /** When it was last stroked. @type {number[]} */
  let strokes = [];

  const begin = (pose, now) => {
    act = { pose, since: now, until: now + LASTS[pose] };
  };
  /** @returns {Act | null} */
  const read = (now) => {
    if (act && now >= act.until) {
      if (act.pose === 'ball') begin('hug', now);
      else act = null;
    }
    return act;
  };

  return {
    stroke(now, asleep) {
      if (asleep) begin('yawn', now);
      else if (read(now)?.pose === 'back') act.until = now + LASTS.back; // still cross
      else {
        strokes = [...strokes.filter((at) => now - at < WITHIN), now];
        if (strokes.length < TOO_MANY) begin('pet', now);
        else {
          strokes = [];
          begin('back', now);
        }
      }
    },
    throwBall(now) {
      begin('ball', now);
    },
    hold(now) {
      begin('held', now);
    },
    stop() {
      act = null;
    },
    read,
    /** In how many ms it is over or goes on to the next; null: not by itself. */
    next(now) {
      return act && act.until !== Infinity ? act.until - now : null;
    },
  };
}
