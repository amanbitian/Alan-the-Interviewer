// Pausing Buddy's voice and going on (lib/tts.ts), with a pretend browser. Run with: node --test "tests/*.test.mjs"
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';

registerHooks({
  resolve(name, context, next) {
    if (name === '@/api/client') return { url: 'data:text/javascript,export const withToken = (u) => u;', shortCircuit: true };
    return next(name, context);
  },
});
const spoken = [];
globalThis.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
class PretendAudio {
  static last = null;
  currentTime = 10; state = 'running'; sources = [];
  constructor() { PretendAudio.last = this; }
  resume() { this.state = 'running'; return Promise.resolve(); }
  suspend() { this.state = 'suspended'; return Promise.resolve(); }
  close() { this.state = 'closed'; return Promise.resolve(); }
  createGain() { return { gain: { value: 1, setTargetAtTime(v) { this.value = v; } }, connect() {} }; }
  createBuffer(_c, frames, rate) { return { duration: frames / rate, getChannelData: () => new Float32Array(frames) }; }
  createBufferSource() { return { connect() {}, start() {} }; }
}
globalThis.window = {
  setTimeout, clearTimeout, AudioContext: PretendAudio,
  speechSynthesis: {
    getVoices: () => [{ name: 'Zira', lang: 'en-US', localService: true }], resume() {},
    speak(u) { spoken.push(u); u.onstart?.(); }, cancel() { const u = spoken.at(-1); queueMicrotask(() => u?.onerror?.({ error: 'canceled' })); },
  },
};
const { playPcmStream, speakWithBrowser } = await import('../src/lib/tts.ts');
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

test('the browser voice goes on from the start of the sentence it was stopped in', async () => {
  spoken.length = 0;
  const h = speakWithBrowser('First one is done. How would you test it? Tell me.');
  let done = false;
  void h.done.then(() => { done = true; });
  spoken[0].onboundary({ charIndex: 28 });
  assert.equal(h.position().chars, 28);
  h.pause();
  await wait(5);
  assert.ok(!done && spoken.length === 1);
  h.resume();
  assert.equal(spoken.length, 2);
  assert.equal(spoken[1].text.trim(), 'How would you test it? Tell me.');
  spoken[1].onboundary({ charIndex: 5 });
  assert.equal(h.position().chars, 23);
  spoken[1].onend();
  assert.equal((await h.done).via, 'speech');
});

test('stopping a paused voice ends the turn', async () => {
  const h = speakWithBrowser('Hello there.');
  h.pause();
  h.stop();
  assert.equal((await h.done).problem, undefined);
});

test('the streamed voice waits while it is paused, knows how far it is, and ends after the rest', async () => {
  const rate = 1000;
  const wav = new Uint8Array(44 + rate * 2 * 0.2);              // 0.2 seconds
  const put = (at, text) => [...text].forEach((c, i) => { wav[at + i] = c.charCodeAt(0); });
  const view = new DataView(wav.buffer);
  put(0, 'RIFF'); put(8, 'WAVE'); put(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); put(36, 'data'); view.setUint32(40, rate * 0.4, true);
  globalThis.fetch = async () => new Response(wav);
  const h = playPcmStream('x', 'Hello there.');
  let done = false;
  void h.done.then(() => { done = true; });
  await h.started;
  h.pause();
  assert.equal(PretendAudio.last.state, 'suspended');
  PretendAudio.last.currentTime += 0.13;                         // starts 0.03 s after the first sample arrived
  await wait(350);
  assert.ok(!done);
  assert.ok(Math.abs(h.position().fraction - 0.5) < 0.01);
  h.resume();
  await wait(250);
  assert.ok(done);
});
