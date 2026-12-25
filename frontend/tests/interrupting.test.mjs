// The room's side of interrupting (pages/interview/room/interrupting.ts) with a pretend microphone and voice: who gets
// the recording, when Buddy goes on, and when the feature gives up. Run with: node --test "tests/*.test.mjs"
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { mock, test } from 'node:test';

const SRC = new URL('../src/', import.meta.url);
const stub = (code) => ({ url: `data:text/javascript,${encodeURIComponent(code)}`, shortCircuit: true });
registerHooks({
  resolve(name, context, next) {
    if (name === 'react') return stub('export const useCallback = (f) => f; export const useRef = (v) => ({ current: v });');
    if (name === '@/lib/answerCapture') return stub('export const speechRecognitionSupported = () => true;');
    if (name === '@/api/client') return stub('export class ApiError extends Error {}');
    if (name.startsWith('@/')) return next(new URL(`${name.slice(2)}.ts`, SRC).href, context);
    if (name.startsWith('./') && context.parentURL?.endsWith('.ts')) return next(`${name}.ts`, context);
    return next(name, context);
  },
});
const saved = {};
globalThis.window = {
  setInterval: (...a) => setInterval(...a), clearInterval: (id) => clearInterval(id),
  sessionStorage: { setItem: (k, v) => { saved[k] = v; }, getItem: (k) => saved[k] ?? null },
};
const { useInterrupting } = await import('../src/pages/interview/room/interrupting.ts');

const TEXT = 'You said the payment service reads events from Kafka. What happens when the same event arrives twice?';
const settle = () => new Promise((r) => setImmediate(r));

/** A room in which `say(words, ms)` makes a sound, and every recording is a pretend one. */
function pretendRoom() {
  const log = [];
  const captures = [];
  const ref = (current) => ({ current });
  const room = {
    sessionId: `s${Math.random()}`, setPhase: (p) => log.push(p), setFinalText: () => {}, setInterim: () => {},
    workspaceRef: ref(null), playback: ref(null), capture: ref(null), currentTurn: ref({ contentText: TEXT }), ttsTimes: ref({}),
    unmounted: ref(false), techRef: ref(null), browserRecognition: ref(true), earlyTranscript: ref(false),
    submitAnswerRef: ref(async () => log.push('submit')), interruptOn: ref(true),
    setInterruptOff: (v) => log.push(`off ${v}`), interruptOffRef: ref(false), falseTriggers: ref(0), pausedTalk: ref(null),
    watching: ref(null), heardOfTurn: ref(null), roomNoise: ref(undefined),
    startListeningRef: ref((_, already) => { room.capture.current = already?.cap ?? 'new'; log.push(already ? 'same recording' : 'new recording'); }),
  };
  const makeCapture = (_, meanwhile) => {
    const cap = {
      ...meanwhile, lastVoice: null, hasSpeech: false, cancelled: false, speakingNow: false,
      start() {}, cancel() { this.cancelled = true; },
    };
    captures.push(cap);
    return cap;
  };
  const buddy = {
    volume: 1, from: performance.now(), started: Promise.resolve(new Date()),
    setVolume(v) { this.volume = v; }, pause: () => log.push('pause'), resume: () => log.push('resume'), stop: () => log.push('stopped'),
    position() { return { seconds: (performance.now() - this.from) / 1000 }; },
  };
  room.playback.current = buddy;
  return { room, log, captures, buddy, hook: useInterrupting(room, makeCapture) };
}

/** Pretend time: performance.now() and the intervals move together. */
function clock() {
  let now = 1000;
  const real = performance.now;
  performance.now = () => now;
  mock.timers.enable({ apis: ['setInterval'] });
  return {
    pass(ms, each) { for (let t = 0; t < ms; t += 50) { now += 50; each?.(now); mock.timers.tick(50); } },
    end() { performance.now = real; mock.timers.reset(); },
  };
}
const sound = (r, words) => {
  const cap = r.captures.at(-1);
  const beganAt = performance.now();
  return (now) => {
    cap.lastVoice = { at: now, beganAt };
    cap.hasSpeech = cap.speakingNow = true;
    if (now - beganAt >= 600) cap.onHeard(words);
  };
};

test('a real interruption: Buddy pauses, and the same recording becomes the answer', async () => {
  const time = clock();
  try {
    const r = pretendRoom();
    r.hook.listenWhileTalking({ contentText: TEXT, awaiting: 'candidate_response' }, r.buddy);
    await settle();
    time.pass(2000);
    time.pass(400, sound(r, ''));
    assert.ok(r.buddy.volume < 1);
    time.pass(800, sound(r, 'sorry one question'));
    assert.deepEqual(r.log, ['pause', 'same recording']);
    assert.equal(r.room.capture.current, r.captures[0]);
    assert.ok(!r.captures[0].cancelled);
    assert.match(TEXT, new RegExp(`^${r.room.heardOfTurn.current}`));
    assert.ok(r.room.heardOfTurn.current.length > 20 && r.room.heardOfTurn.current.length < TEXT.length);
    r.captures[0].onEnd();
    assert.equal(r.log.at(-1), 'submit');
    assert.equal(r.room.falseTriggers.current, 0);
  } finally { time.end(); }
});

test('it was nothing after all: Buddy says the rest and listens again; the third time it gives up', async () => {
  const time = clock();
  try {
    const r = pretendRoom();
    r.hook.listenWhileTalking({ contentText: TEXT, awaiting: 'candidate_response' }, r.buddy);
    for (let n = 1; n <= 3; n += 1) {
      time.pass(300);
      time.pass(800, sound(r, 'big noise'));
      assert.equal(r.log.at(-1), 'same recording', `round ${n}`);
      r.room.capture.current.onHeard('noise');            // the recogniser changed its mind
      r.room.capture.current.onEnd();
      assert.equal(r.room.falseTriggers.current, n);
      assert.equal(r.log.at(-1), 'resume');
      assert.equal(r.room.playback.current, r.buddy);
      assert.equal(r.buddy.volume, 1);
    }
    assert.ok(r.log.includes('off true'));
    assert.equal(saved[`buddy-no-interrupting:${r.room.sessionId}`], '1');
    const count = r.captures.length;
    time.pass(5000);
    assert.equal(r.captures.length, count);               // no microphone while Buddy talks any more
    assert.ok(!r.log.includes('submit'));
  } finally { time.end(); }
});

test('"okay" only makes Buddy quieter for a moment, and the recording starts again without it', () => {
  const time = clock();
  try {
    const r = pretendRoom();
    r.hook.listenWhileTalking({ contentText: TEXT, awaiting: 'candidate_response' }, r.buddy);
    time.pass(700, sound(r, 'okay'));
    assert.ok(r.buddy.volume < 1);
    time.pass(2000);
    assert.equal(r.buddy.volume, 1);
    assert.deepEqual(r.log, []);
    assert.ok(r.captures[0].cancelled && r.captures.length === 2);
    assert.equal(r.room.falseTriggers.current, 0);
  } finally { time.end(); }
});

test('Buddy finishes while the person is already speaking: nothing they said is lost', () => {
  const time = clock();
  try {
    const r = pretendRoom();
    r.hook.listenWhileTalking({ contentText: TEXT, awaiting: 'candidate_response' }, r.buddy);
    assert.equal(r.hook.takeOver(), undefined);
    time.pass(500, sound(r, ''));
    const taken = r.hook.takeOver();
    assert.equal(taken.cap, r.captures[0]);
    // Only Buddy's own voice after all: it is not sent as an answer.
    r.room.playback.current = null;
    r.room.capture.current = taken.cap;
    taken.cap.onHeard('the same event arrives twice');
    taken.cap.onEnd();
    assert.deepEqual(r.log, ['new recording']);
    assert.equal(r.room.falseTriggers.current, 1);
  } finally { time.end(); }
});

test('off, while an editor is open, and in the last words of the interview: Buddy is left alone', () => {
  for (const change of [
    (r) => { r.room.interruptOn.current = false; }, (r) => { r.room.interruptOffRef.current = true; },
    (r) => { r.room.workspaceRef.current = {}; }, (r) => { r.room.techRef.current = {}; },
    (r) => { r.room.browserRecognition.current = false; }, (r) => { r.awaiting = 'interview_complete'; },
  ]) {
    const r = pretendRoom();
    change(r);
    r.hook.listenWhileTalking({ contentText: TEXT, awaiting: r.awaiting ?? 'candidate_response' }, r.buddy);
    assert.equal(r.captures.length, 0);
  }
});
