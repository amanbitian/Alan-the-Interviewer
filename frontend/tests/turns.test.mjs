// When an answer ends, and when Buddy cuts in. Run with: cd frontend && node --test "tests/*.test.mjs"
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adaptiveQuietNeeded, afterInterruption, DEFAULT_ADAPTIVE_END, trailsOff } from '../src/lib/endOfTurn.ts';
import { isTalkSection, shouldCutIn } from '../src/lib/longAnswer.ts';

const said = (transcript) => ({
  recognizerActive: true, recognizerSettled: true, transcript, voicedMs: 4000, eagerEndMs: 2240, responsiveEnd: true,
});

test('an unfinished sentence gets more time than a finished one', () => {
  assert.equal(adaptiveQuietNeeded(said('We used Kafka for the events')).quietMs, DEFAULT_ADAPTIVE_END.completeQuietMs);
  for (const open of ['We used Kafka because', 'I would start with the', 'and then um']) {
    assert.ok(trailsOff(open), open);
    assert.equal(adaptiveQuietNeeded(said(open)).quietMs, DEFAULT_ADAPTIVE_END.trailingQuietMs);
  }
});

test('after an interruption ("wait, one question") Buddy waits longer, and never less than the server asked for', () => {
  const waits = afterInterruption(DEFAULT_ADAPTIVE_END);
  assert.ok(waits.completeQuietMs > DEFAULT_ADAPTIVE_END.completeQuietMs);
  assert.equal(waits.trailingQuietMs, DEFAULT_ADAPTIVE_END.trailingQuietMs);
  assert.equal(afterInterruption({ ...DEFAULT_ADAPTIVE_END, completeQuietMs: 2500 }).completeQuietMs, 2500);
  assert.equal(afterInterruption(null), null);
});

const minutes = (n) => n * 60_000;
const long = { talk: true, alreadyDone: false, talkedMs: minutes(2.5), quietMs: 400 };

test('Buddy cuts in after two and a half minutes, at a breath, once', () => {
  assert.ok(shouldCutIn(long));
  assert.ok(!shouldCutIn({ ...long, talkedMs: minutes(2.4) }));
  assert.ok(!shouldCutIn({ ...long, quietMs: 50 }));                              // in the middle of a word
  assert.ok(shouldCutIn({ ...long, quietMs: 0, talkedMs: minutes(2.9) }));        // no breath at all
  assert.ok(!shouldCutIn({ ...long, alreadyDone: true }));
  assert.ok(!shouldCutIn({ ...long, talk: false, talkedMs: minutes(9) }));
});

test('only in talk sections', () => {
  for (const section of ['projects', 'skills', 'behaviour']) assert.ok(isTalkSection({ kind: 'blueprint', section, coding: false }), section);
  for (const section of ['coding', 'design', 'case_study', 'closing', null, undefined]) {
    assert.ok(!isTalkSection({ kind: 'blueprint', section, coding: false }), String(section));
  }
  assert.ok(isTalkSection({ coding: false }));                                    // a mock interview about one topic
  assert.ok(!isTalkSection({ coding: false, design: true }));
  assert.ok(!isTalkSection({ kind: 'blueprint', section: 'skills', coding: true }));
});
