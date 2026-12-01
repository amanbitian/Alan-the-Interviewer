// Browser-transcript sweep of the finished-sentence wait (same simulated answers as
// endpointing_bench.mjs). The quiet timer starts at the final result, 400 ms after speech.
import { readFileSync } from 'node:fs';
import { adaptiveQuietNeeded } from './build/endOfTurn.js';
const answers = JSON.parse(readFileSync('../dataset/results/answers_text.json', 'utf8'));
const LAG = 400;
for (const complete of [900, 1000, 1100, 1200, 1300, 1500]) {
  let seed = 42; const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
  const between = (a, b) => a + (b - a) * rnd();
  let cuts = 0, thinking = 0, sentenceCuts = 0, gaps = 0;
  for (const text of answers) {
    const sentences = text.split(/(?<=[.!?])\s+/).filter(Boolean);
    const phrases = sentences.map((s) => ({ text: s, pause: between(350, 800) }));
    if (rnd() < 1 / 3 && phrases.length) {
      const i = Math.floor(rnd() * phrases.length); const words = phrases[i].text.split(/\s+/);
      if (words.length >= 6) { const cut = 2 + Math.floor(rnd() * (words.length - 4)); const cue = rnd() < 0.6 ? (rnd() < 0.5 ? 'um' : 'and') : null;
        phrases.splice(i, 1, { text: words.slice(0, cut).join(' ') + (cue ? ` ${cue}` : ''), pause: between(900, 1800), thinking: true }, { text: words.slice(cut).join(' '), pause: phrases[i].pause }); }
    }
    phrases[phrases.length - 1].pause = Infinity;
    let spoken = '';
    for (const ph of phrases) {
      spoken = (spoken + ' ' + ph.text).trim(); if (ph.thinking) thinking++;
      const d = adaptiveQuietNeeded({ recognizerActive: true, recognizerSettled: true, transcript: spoken, voicedMs: 0, eagerEndMs: 2240, responsiveEnd: true },
        { completeQuietMs: complete, trailingQuietMs: 2200, micOnlyQuietMs: 1700 });
      if (ph.pause === Infinity) continue;
      if (!ph.thinking) gaps++;
      if (ph.pause >= d.quietMs + LAG) { cuts++; if (!ph.thinking) sentenceCuts++; }
    }
  }
  console.log(`finished-sentence wait ${complete} ms (+${LAG} recognizer = ${complete + LAG} ms): thinking pauses cut ${cuts - sentenceCuts} of ${thinking} (${Math.round(100 * (cuts - sentenceCuts) / thinking)}%), sentence gaps cut ${sentenceCuts} of ${gaps}`);
}
