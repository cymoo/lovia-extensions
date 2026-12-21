// Run by test_logic.py, which puts play.js beside it as play.mjs.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { LASTS, TOO_MANY, WITHIN, createPlay } from './play.mjs';

const pose = (play, now) => play.read(now)?.pose ?? null;

test('a stroke lasts a moment, and another begins it again', () => {
  const play = createPlay();
  assert.equal(pose(play, 0), null);
  assert.equal(play.next(0), null); // no timer while nothing goes on
  play.stroke(0, false);
  assert.equal(play.next(0), LASTS.pet);
  play.stroke(1000, false);
  assert.equal(play.read(1000).since, 1000);
  assert.equal(pose(play, LASTS.pet), 'pet');
  assert.equal(pose(play, 1000 + LASTS.pet), null);
});

test('too many strokes at once and it turns its back, for as long as they go on', () => {
  const play = createPlay();
  for (let n = 1; n < TOO_MANY; n++) play.stroke(n * 100, false);
  assert.equal(pose(play, 400), 'pet');
  play.stroke(500, false);
  assert.equal(pose(play, 500), 'back');
  play.stroke(2000, false);
  assert.equal(pose(play, 500 + LASTS.back), 'back');
  assert.equal(play.read(2000).since, 500); // it doesn't turn round again
  assert.equal(pose(play, 2000 + LASTS.back), null);
  play.stroke(6000, false);
  assert.equal(pose(play, 6000), 'pet'); // and all is forgiven
});

test('strokes far enough apart are never too many', () => {
  const play = createPlay();
  const apart = WITHIN / (TOO_MANY - 1);
  for (let n = 0; n < 20; n++) {
    play.stroke(n * apart, false);
    assert.equal(pose(play, n * apart), 'pet');
  }
});

test('woken, it yawns', () => {
  const play = createPlay();
  play.stroke(0, true);
  assert.equal(pose(play, 0), 'yawn');
  assert.equal(pose(play, LASTS.yawn), null);
});

test('it catches the ball in the end', () => {
  const play = createPlay();
  play.throwBall(0);
  assert.equal(pose(play, LASTS.ball - 1), 'ball');
  assert.equal(pose(play, LASTS.ball), 'hug');
  assert.equal(play.next(LASTS.ball), LASTS.hug);
  assert.equal(pose(play, LASTS.ball + LASTS.hug), null);
});

test('held until it is let go, and stopped at any time', () => {
  const play = createPlay();
  play.hold(0);
  assert.equal(pose(play, 1e9), 'held');
  assert.equal(play.next(1e9), null);
  play.stop();
  assert.equal(pose(play, 1e9), null);
});
