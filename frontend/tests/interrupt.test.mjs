// The rules for interrupting Buddy, on 40 simulated moments (no microphone, no browser).
//   cd frontend && node --test "tests/*.test.mjs"        (Node 22.18 or newer: it reads the .ts files as they are)
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  charsSaid, heardPart, isEcho, NOTHING_HEARD, realWords, step, turnsItselfOff,
} from '../src/lib/interrupt.ts';

const CHUNKS = 'Good. Now suppose the search returns the right contract, but the wrong paragraph. '
  + 'How would you choose a chunk size for these contracts, and what would you measure to know it is better?';
const KAFKA = 'You said the payment service reads events from Kafka. What happens when the same event arrives twice? '
  + 'Take one real case, and tell me what the customer would see.';
const TEAM = 'Tell me about a time when you disagreed with a senior engineer. What did you do, and how did it end?';

/**
 * Plays one moment: the sound begins at `at` ms (Buddy started at 0), and the words arrive one after another.
 * `late`: the server recognises them only after they were said (no browser recognition).
 */
function play({ buddy, at = 3000, say = '', ms = Math.max(350, say.split(' ').length * 330), late = false, gap = 400 }) {
  let watch = NOTHING_HEARD;
  const words = say.split(' ').filter(Boolean);
  const actions = [];
  for (let now = 0; now <= at + ms + 4000; now += 100) {
    // The microphone confirms a voice 150 ms after it began.
    const heardVoice = now >= at + 150 ? Math.min(now, at + ms) : null;
    const lag = late ? 900 : gap;
    const n = Math.max(0, Math.min(words.length, Math.floor((now - at - lag) / 330) + 1));
    const r = step(watch, {
      now, lastVoiceAt: ms >= 150 ? heardVoice : null, voiceBeganAt: at, heard: now < at + lag ? '' : words.slice(0, n).join(' '),
      buddyText: buddy, chars: charsSaid(buddy, { seconds: now / 1000 }),
    });
    watch = r.watch;
    if (r.action) actions.push({ action: r.action, after: now - at, echo: r.echo });
    if (r.action === 'stop') break;
  }
  return { stopped: actions.at(-1)?.action === 'stop', actions };
}

const REAL = [
  { buddy: CHUNKS, say: 'wait one question' },
  { buddy: CHUNKS, say: 'sorry can I ask something' },
  { buddy: CHUNKS, say: 'hold on' },
  { buddy: CHUNKS, say: 'what do you mean by better' },
  { buddy: CHUNKS, say: 'how long are the contracts' },
  { buddy: CHUNKS, say: 'I would start with the headings', at: 7000 },
  { buddy: CHUNKS, say: 'okay so I would split by clause', at: 8000 },
  { buddy: CHUNKS, say: 'yes but which language are they in' },
  { buddy: CHUNKS, say: 'I would measure recall at five', at: 9000 },
  { buddy: CHUNKS, say: 'stop please' },
  { buddy: KAFKA, say: 'no it was RabbitMQ actually' },
  { buddy: KAFKA, say: 'actually we moved to Pulsar', at: 1500 },
  { buddy: KAFKA, say: 'we use an idempotency key', at: 5000 },
  { buddy: KAFKA, say: 'the second one is ignored', at: 6500 },
  { buddy: KAFKA, say: 'can you repeat that', at: 6500 },
  { buddy: KAFKA, say: 'right so we store every id', at: 5500 },
  { buddy: KAFKA, say: 'um the consumer checks a table', at: 6000 },
  { buddy: TEAM, say: 'let me think of one' },
  { buddy: TEAM, say: 'does it have to be at work' },
  { buddy: TEAM, say: 'sure last year my lead wanted microservices', at: 4000 },
  { buddy: TEAM, say: 'could you say that again', late: true },
  { buddy: CHUNKS, say: 'I have a question first', late: true },
];
const NOT_AN_INTERRUPTION = [
  { buddy: CHUNKS, say: 'okay' },
  { buddy: CHUNKS, say: 'mm-hmm' },
  { buddy: CHUNKS, say: 'right yes okay' },
  { buddy: CHUNKS, say: 'yes' },
  { buddy: CHUNKS, say: 'I see' },
  { buddy: KAFKA, say: 'yeah that makes sense' },
  { buddy: KAFKA, say: 'got it thanks' },
  { buddy: KAFKA, say: '', ms: 250 },                                           // a cough
  { buddy: KAFKA, say: 'thank you', ms: 400 },                                  // what recognition writes for a cough
  { buddy: KAFKA, say: '', ms: 3000 },                                          // a chair, a passing car
  { buddy: KAFKA, say: '', ms: 9000 },                                          // a fan
  { buddy: TEAM, say: 'coffee', ms: 500 },                                      // one word from another room
  { buddy: CHUNKS, say: 'Now suppose the search returns the right contract', at: 600 },     // Buddy's own voice
  { buddy: CHUNKS, say: 'how would you choose a junk size for these contracts', at: 5500 }, // ...misheard
  { buddy: KAFKA, say: 'you said the payment service reads events from', at: 300 },
  { buddy: KAFKA, say: 'happens when the same event arrives', at: 4000, late: true },
  { buddy: TEAM, say: 'senior engineer', at: 3500 },
  { buddy: TEAM, say: 'okay a time when you disagreed', at: 1500 },
];

test('40 moments: at least 38 right, and at most 2 stops without a reason', () => {
  const missed = REAL.filter((c) => !play(c).stopped);
  const wrong = NOT_AN_INTERRUPTION.filter((c) => play(c).stopped);
  assert.equal(REAL.length + NOT_AN_INTERRUPTION.length, 40);
  const report = JSON.stringify({ missed: missed.map((c) => c.say), wrong: wrong.map((c) => c.say) });
  assert.ok(wrong.length <= 2, report);
  assert.ok(missed.length + wrong.length <= 2, report);
});

test('Buddy gets quieter after 0.3 s of voice, and stops only after the second real word', () => {
  const { actions } = play({ buddy: CHUNKS, say: 'wait one question' });
  assert.deepEqual(actions.map((a) => a.action), ['quieter', 'stop']);
  assert.equal(actions[0].after, 300);
  assert.equal(actions[1].after, 800);      // the second word is recognised 730 ms after the first sound
});

test('listening along makes Buddy quieter for a moment, then it goes on at the normal volume', () => {
  const { actions } = play({ buddy: CHUNKS, say: 'okay right' });
  assert.deepEqual(actions.map((a) => a.action), ['quieter', 'louder']);
  assert.ok(!actions[1].echo);
});

test('a steady noise does not keep Buddy quiet, and is not tried again until it ends', () => {
  const { actions } = play({ buddy: CHUNKS, ms: 9000 });
  assert.deepEqual(actions.map((a) => [a.action, a.after]), [['quieter', 300], ['louder', 5000]]);
});

test('hearing itself counts as a false trigger, and three of them turn the feature off', () => {
  const { actions } = play({ buddy: CHUNKS, say: 'Now suppose the search returns', at: 600 });
  assert.equal(actions.at(-1).action, 'louder');
  assert.ok(actions.at(-1).echo);
  assert.ok(isEcho('the search returns the right', CHUNKS, 60) && !isEcho('okay', CHUNKS, 60));
  assert.deepEqual([0, 1, 2, 3].map(turnsItselfOff), [false, false, false, true]);
});

test('words Buddy has not reached yet are the person\'s own', () => {
  const start = charsSaid(CHUNKS, { seconds: 0.3 });
  assert.deepEqual(realWords('measure better', CHUNKS, start), ['measure', 'better']);
  assert.deepEqual(realWords('measure better', CHUNKS, CHUNKS.length - 5), []);
});

test('what was heard ends on a whole word', () => {
  const text = 'How would you choose a chunk size?';
  assert.equal(heardPart(text, { chars: 15 }), 'How would you');
  assert.equal(heardPart(text, { chars: 13 }), 'How would you');
  assert.equal(heardPart(text, { fraction: 0.5 }), 'How would you');
  assert.equal(heardPart(text, { fraction: 1 }), text);
  assert.equal(heardPart(text, { seconds: 60 }), text);
  assert.equal(heardPart(text, { seconds: 0 }), '');
});
