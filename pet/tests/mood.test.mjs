// Run by test_logic.py, which puts mood.js beside it as mood.mjs.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MOMENT, SLEEP_AFTER, createMood, isTask } from './mood.mjs';

const run = (id, waits = null, more = {}) => ({
  run_id: `r-${id}`,
  session_id: id,
  started_at: 1,
  waits_on: waits && { kind: waits, id: 'c1' },
  ...more,
});
const pose = (mood, here, now) => mood.read(here, now).pose;

test('what needs you comes first: waiting, failed, finished, running, idle', () => {
  const mood = createMood(0);
  assert.equal(pose(mood, null, 0), 'idle');
  mood.runs([run('a')], 0);
  assert.equal(pose(mood, null, 0), 'run');
  mood.finished('b', 'completed', null, 0);
  assert.equal(pose(mood, null, 0), 'done');
  mood.finished('c', 'failed', null, 0);
  assert.equal(pose(mood, null, 0), 'fail');
  mood.runs([run('a'), run('d', 'approval')], 0);
  assert.equal(pose(mood, null, 0), 'wait');

  // And back, as each is dealt with.
  mood.runs([run('a')], 0);
  assert.equal(pose(mood, null, 0), 'fail');
  mood.seen('c');
  assert.equal(pose(mood, null, MOMENT - 1), 'done');
  assert.equal(pose(mood, null, MOMENT), 'run');
  mood.runs([], MOMENT);
  assert.equal(pose(mood, null, MOMENT), 'idle');
});

test('it goes to the chat that has waited longest, and says only what is elsewhere', () => {
  const mood = createMood(0);
  mood.runs([run('b', 'question', { started_at: 5 })], 0);
  // `a` began earlier but waits only now.
  mood.runs([run('a', 'approval'), run('b', 'question', { started_at: 5 })], 1);
  assert.deepEqual(mood.read(null, 1), {
    pose: 'wait',
    chat: 'b',
    say: { kind: 'question', count: 2 },
  });
  // The chat on screen shows its own card: the bubble is about the other.
  assert.deepEqual(mood.read('b', 1), {
    pose: 'wait',
    chat: 'a',
    say: { kind: 'approval', count: 1 },
  });
  mood.runs([run('b', 'question')], 2);
  assert.deepEqual(mood.read('b', 2), { pose: 'wait', chat: 'b', say: null });
});

test('two calls waiting in one chat are one chat; a task waits for its main chat', () => {
  const mood = createMood(0);
  mood.runs([run('a', 'approval'), run('task', 'approval', { chat: 'a' })], 0);
  assert.deepEqual(mood.read(null, 0).say, { kind: 'approval', count: 1 });
  assert.equal(mood.read('a', 0).say, null);
  assert.equal(isTask('subagent:t1:fork'), true);
  assert.equal(isTask('subagent-report:t1'), false);
  assert.equal(isTask(null), false);
});

test('a failure stays until it is seen, retried or deleted', () => {
  for (const clear of [
    (mood) => mood.seen('a'),
    (mood) => mood.started('a'),
    (mood) => mood.gone(['a']),
    (mood) => mood.gone(null),
  ]) {
    const mood = createMood(0);
    mood.finished('a', 'failed', 'other', 0);
    assert.deepEqual(mood.read('other', SLEEP_AFTER), {
      pose: 'fail',
      chat: 'a',
      say: { kind: 'failed', count: 1 },
    });
    clear(mood);
    assert.equal(pose(mood, 'other', 1), 'idle');
  }
});

test('a failure in the chat on screen shows for a moment', () => {
  const mood = createMood(0);
  mood.finished('a', 'failed', 'a', 0);
  assert.deepEqual(mood.read('a', 0), { pose: 'fail', chat: null, say: null });
  assert.equal(pose(mood, 'a', MOMENT), 'idle');
});

test('a run the user stopped, or one that suspended, is no news', () => {
  const mood = createMood(0);
  for (const status of ['cancelled', 'interrupted', 'waiting']) {
    mood.finished('a', status, null, 0);
    assert.equal(pose(mood, null, 0), 'idle', status);
  }
});

test('it sleeps ten minutes after the last run, until something happens', () => {
  const mood = createMood(0);
  assert.equal(mood.next(0), SLEEP_AFTER);
  mood.runs([run('a')], 0);
  assert.equal(mood.next(0), null); // no timer while runs go on
  mood.runs([], 5000);
  assert.equal(pose(mood, null, SLEEP_AFTER), 'idle');
  assert.equal(pose(mood, null, SLEEP_AFTER + 5000), 'sleep');
  assert.equal(mood.next(SLEEP_AFTER + 5000), null); // nor once asleep
  mood.wake(SLEEP_AFTER + 5000);
  assert.equal(pose(mood, null, SLEEP_AFTER + 5001), 'idle');
});
