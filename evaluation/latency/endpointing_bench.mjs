// End-of-turn benchmark: the frontend's real rule (frontend/src/lib/endOfTurn.ts,
// compiled to ./build/endOfTurn.js) on simulated spoken answers.
//
//   npx tsc ../../frontend/src/lib/endOfTurn.ts --outDir build --module es2020 --target es2020
//   node endpointing_bench.mjs
//
// Each workbook answer is voiced at 150 words per minute, with a short pause
// after each sentence. One answer in three also has a thinking pause of 0.9-1.8 s
// (after "um" or "and" 60% of the time, otherwise with no spoken cue). The
// browser recognizer finalizes each phrase 0.4 s after it ends. Server reply
// times are sampled from the measured live turns. Seeded, so runs repeat.
import { readFileSync } from 'node:fs';
import { adaptiveQuietNeeded, originalQuietNeeded, DEFAULT_ADAPTIVE_END } from './build/endOfTurn.js';

const answers = JSON.parse(readFileSync('../dataset/results/answers_text.json', 'utf8'));
const serverMs = JSON.parse(readFileSync('../dataset/results/live_server_ms.json', 'utf8'));
let seed = 42;
const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const between = (a, b) => a + (b - a) * rnd();

const WPS = 2.5;            // 150 words per minute
const FINAL_LAG = 400;      // recognizer final result after a phrase ends
const EAGER_END_MS = 2240;  // max(1200, 5600 × 0.4): the balanced profile
const SPEAK_START = 150;    // browser voice: time to first sound (estimate)
const FILLER_AT = 150;      // instant acknowledgement is scheduled this soon

function timeline(text) {
  // phrases: [{words, pauseAfterMs, trailingCue}]
  const sentences = text.split(/(?<=[.!?])\s+/).filter(Boolean);
  const phrases = [];
  for (const s of sentences) phrases.push({ text: s, pause: between(350, 800) });
  if (rnd() < 1 / 3 && phrases.length) {
    // a thinking pause inside one sentence
    const i = Math.floor(rnd() * phrases.length);
    const words = phrases[i].text.split(/\s+/);
    if (words.length >= 6) {
      const cut = 2 + Math.floor(rnd() * (words.length - 4));
      const cue = rnd() < 0.6 ? (rnd() < 0.5 ? 'um' : 'and') : null;
      const head = words.slice(0, cut).join(' ') + (cue ? ` ${cue}` : '');
      const tail = words.slice(cut).join(' ');
      phrases.splice(i, 1, { text: head, pause: between(900, 1800), thinking: true }, { text: tail, pause: phrases[i].pause });
    }
  }
  phrases[phrases.length - 1].pause = Infinity; // the answer is over
  return phrases;
}

function run(rule, recognizer) {
  const waits = [], cuts = { n: 0, answers: 0 }, kinds = {};
  let thinkingPauses = 0;
  for (const text of answers) {
    const phrases = timeline(text);
    let spoken = '', voicedMs = 0, cut = false;
    for (const ph of phrases) {
      spoken = (spoken + ' ' + ph.text).trim();
      voicedMs += (ph.text.split(/\s+/).length / WPS) * 1000;
      if (ph.thinking) thinkingPauses++;
      // during this pause the recognizer settles after FINAL_LAG
      const state = { recognizerActive: recognizer, recognizerSettled: true, transcript: recognizer ? spoken : '',
                      voicedMs, eagerEndMs: EAGER_END_MS, responsiveEnd: true };
      const d = rule === 'old' ? { ...originalQuietNeeded(state), kind: 'old' } : adaptiveQuietNeeded(state);
      // A recognizer result counts as voice (answerCapture sets lastVoiceAt on
      // every result), so with a transcript the quiet timer starts at the final
      // result, FINAL_LAG after the speech ended.
      const fireAt = d.quietMs + (recognizer ? FINAL_LAG : 0);
      if (ph.pause === Infinity) {
        waits.push({ ms: fireAt, kind: d.kind });
        kinds[d.kind] = (kinds[d.kind] || 0) + 1;
      } else if (ph.pause >= fireAt) {
        cuts.n++;
        cut = true;
      }
    }
    if (cut) cuts.answers++;
  }
  return { waits, cuts, kinds, thinkingPauses };
}

const pct = (v, q) => { const s = [...v].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.floor(q * s.length))]; };
const mean = (v) => v.reduce((a, b) => a + b, 0) / v.length;
const pickServer = () => serverMs[Math.floor(rnd() * serverMs.length)];

const out = {};
for (const recognizer of [true, false]) {
  for (const rule of ['old', 'new']) {
    seed = 42; // same answers, same pauses for both rules
    const r = run(rule, recognizer);
    seed = 7;
    const firstSound = [], question = [];
    for (const w of r.waits) {
      const server = pickServer();
      // old: Buddy speaks when the reply arrives; the late filler (1.8 s) covers only slow replies
      const reply = w.ms + server + SPEAK_START;
      const lateFiller = server > 1800 ? w.ms + 1800 + SPEAK_START : Infinity;
      const instant = rule === 'new' && (w.kind === 'complete' || w.kind === 'micOnly');
      firstSound.push(instant ? w.ms + FILLER_AT + SPEAK_START : Math.min(reply, lateFiller));
      question.push(reply);
    }
    out[`${recognizer ? 'browser transcript' : 'server transcribes'} · ${rule}`] = {
      answers: r.waits.length,
      endWaitMs: { mean: Math.round(mean(r.waits.map((w) => w.ms))), p50: pct(r.waits.map((w) => w.ms), 0.5),
                   p90: pct(r.waits.map((w) => w.ms), 0.9) },
      firstSoundMs: { mean: Math.round(mean(firstSound)), p50: pct(firstSound, 0.5), p90: pct(firstSound, 0.9) },
      questionMs: { mean: Math.round(mean(question)), p50: pct(question, 0.5), p90: pct(question, 0.9) },
      thinkingPauses: r.thinkingPauses, cutsDuringThinking: r.cuts.n, answersCut: r.cuts.answers,
      endKinds: r.kinds,
    };
  }
}
console.log(JSON.stringify({ serverSamples: serverMs.length, serverP50: pct(serverMs, 0.5), ...out }, null, 1));
