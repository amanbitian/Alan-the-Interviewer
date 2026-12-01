import { readFileSync } from 'node:fs';
import { adaptiveQuietNeeded } from './build/endOfTurn.js';
const answers = JSON.parse(readFileSync('../dataset/results/answers_text.json', 'utf8'));
for (const micOnly of [1200, 1400, 1500, 1600, 1700, 1800]) {
  let seed = 42; const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
  const between = (a, b) => a + (b - a) * rnd();
  let cuts = 0, thinking = 0;
  for (const text of answers) {
    const sentences = text.split(/(?<=[.!?])\s+/).filter(Boolean);
    const phrases = sentences.map((s) => ({ text: s, pause: between(350, 800) }));
    if (rnd() < 1 / 3 && phrases.length) {
      const i = Math.floor(rnd() * phrases.length); const words = phrases[i].text.split(/\s+/);
      if (words.length >= 6) { const cut = 2 + Math.floor(rnd() * (words.length - 4)); const cue = rnd() < 0.6 ? (rnd() < 0.5 ? 'um' : 'and') : null;
        phrases.splice(i, 1, { text: words.slice(0, cut).join(' ') + (cue ? ` ${cue}` : ''), pause: between(900, 1800), thinking: true }, { text: words.slice(cut).join(' '), pause: phrases[i].pause }); }
    }
    phrases[phrases.length - 1].pause = Infinity;
    let voiced = 0;
    for (const ph of phrases) {
      voiced += ph.text.split(/\s+/).length / 2.5 * 1000; if (ph.thinking) thinking++;
      const d = adaptiveQuietNeeded({ recognizerActive: false, recognizerSettled: true, transcript: '', voicedMs: voiced, eagerEndMs: 2240, responsiveEnd: true },
        { completeQuietMs: 900, trailingQuietMs: 2200, micOnlyQuietMs: micOnly });
      if (ph.pause !== Infinity && ph.pause >= d.quietMs) cuts++;
    }
  }
  console.log(`mic-only wait ${micOnly} ms: thinking pauses cut ${cuts} of ${thinking} (${Math.round(100 * cuts / thinking)}%)`);
}
