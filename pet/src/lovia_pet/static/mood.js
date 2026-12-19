// What the pet shows, from what it has heard. No DOM, no clock and no requests
// here: the time is passed in.

/** Without a run for this long, it falls asleep. */
export const SLEEP_AFTER = 10 * 60_000;
/** How long it shows that a run ended. */
export const MOMENT = 4000;

/** A subagent task's run: its outcome is its main chat's business, not the user's. */
export const isTask = (source) => String(source ?? '').startsWith('subagent:');

/**
 * @typedef {{ run_id: string, session_id: string, started_at?: number | null,
 *   waits_on?: { kind: string, id: string } | null, chat?: string }} Run
 *   A row of `GET /api/runs`; `chat` is where a person answers it, when that
 *   isn't the run's own chat.
 * @typedef {{ pose: 'wait' | 'fail' | 'done' | 'run' | 'idle' | 'sleep',
 *   chat: string | null, say: { kind: string, count: number } | null }} Mood
 *   `chat`: where a click goes. `say`: what the bubble says of `chat`.
 */

/** @param {number} now */
export function createMood(now) {
  let running = 0;
  /** Longest waiting first. @type {{ key: string, chat: string, kind: string }[]} */
  let waits = [];
  /** Chats whose last run failed, not looked at since. @type {Set<string>} */
  const failed = new Set();
  let moment = { pose: 'idle', until: 0 };
  let quietSince = now;

  return {
    /** The server's live and waiting runs, as they are now. @param {Run[]} rows */
    runs(rows, now) {
      if (running && !rows.length) quietSince = now;
      running = rows.length;
      const next = rows
        .filter((run) => run.waits_on)
        .sort((a, b) => (a.started_at ?? 0) - (b.started_at ?? 0))
        .map((run) => ({
          key: `${run.run_id}:${run.waits_on.id}`,
          chat: run.chat ?? run.session_id,
          kind: run.waits_on.kind,
        }));
      // The server doesn't say since when a run waits: those seen before go first.
      const before = new Map(waits.map((wait, at) => [wait.key, at]));
      const rank = (wait) => before.get(wait.key) ?? Infinity;
      waits = next.sort((a, b) => (rank(a) === rank(b) ? 0 : rank(a) - rank(b)));
    },
    started(chat) {
      failed.delete(chat);
    },
    /** A run ended; `onScreen` is the chat the user is looking at. */
    finished(chat, status, onScreen, now) {
      quietSince = now;
      failed.delete(chat);
      if (status === 'completed') moment = { pose: 'done', until: now + MOMENT };
      else if (status !== 'failed') return; // stopped, or it will go on
      else if (chat === onScreen) moment = { pose: 'fail', until: now + MOMENT };
      else failed.add(chat);
    },
    seen(chat) {
      failed.delete(chat);
    },
    /** Chats were deleted (null: all of them). @param {string[] | null} chats */
    gone(chats) {
      if (!chats) failed.clear();
      else for (const chat of chats) failed.delete(chat);
    },
    wake(now) {
      quietSince = now;
    },
    /** @returns {Mood} */
    read(onScreen, now) {
      if (waits.length) {
        const others = waits.filter((wait) => wait.chat !== onScreen);
        const { chat, kind } = others[0] ?? waits[0];
        const count = new Set(others.map((wait) => wait.chat)).size;
        return { pose: 'wait', chat, say: count ? { kind, count } : null };
      }
      if (failed.size) {
        const [chat] = failed;
        return { pose: 'fail', chat, say: { kind: 'failed', count: failed.size } };
      }
      const pose =
        now < moment.until
          ? moment.pose
          : running
            ? 'run'
            : now - quietSince >= SLEEP_AFTER
              ? 'sleep'
              : 'idle';
      return { pose, chat: null, say: null };
    },
    /** In how many ms it changes with nothing new heard; null: it doesn't. */
    next(now) {
      if (now < moment.until) return moment.until - now;
      const left = quietSince + SLEEP_AFTER - now;
      return running || left <= 0 ? null : left;
    },
  };
}
