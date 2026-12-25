/**
 * Interrupting Buddy: when does a sound from the microphone mean "let me speak"?
 * Pure (no browser APIs), so the room and the tests run the same code.
 *
 *   - 0.3 s of voice                     → Buddy gets quieter
 *   - two real words                     → Buddy stops and listens
 *   - "okay", "mm-hmm", "right", "yes"   → only listening along: Buddy goes on
 *   - words Buddy is saying at that moment, coming back from the loudspeaker, are not the person's
 *   - three false triggers               → it turns itself off for this interview
 */

/** This much voice and Buddy gets quieter. */
export const QUIETER_AFTER_MS = 300;
/** How many real words stop Buddy. */
export const REAL_WORDS_TO_STOP = 2;
/** Quiet this long without a real interruption → normal volume again. Longer than the wait for the recognised words. */
export const LOUDER_AFTER_QUIET_MS = 1500;
/** A sound that goes on this long without real words is not somebody who wants to speak (a fan, traffic, an echo). */
export const NOISE_AFTER_MS = 5000;
/** A gap this short belongs to the same sound. */
export const SAME_SOUND_GAP_MS = 300;
export const OFF_AFTER_FALSE_TRIGGERS = 3;
/** Buddy's volume while somebody may be starting to speak. */
export const QUIET_VOLUME = 0.25;

/** Said while listening along. "Thank you" is also what speech recognition likes to write for a cough. */
const LISTENING_ALONG = [
  'i see what you mean', 'thanks for watching', 'that makes sense', 'makes sense', 'thank you', 'of course', 'all right',
  'got it', 'got you', 'i see', 'uh huh', 'mm hmm', 'mm hm', 'okay', 'ok', 'mhm', 'mm', 'mmm', 'hm', 'hmm', 'huh', 'uh', 'um',
  'erm', 'ah', 'oh', 'right', 'alright', 'yes', 'yeah', 'yep', 'yup', 'sure', 'good', 'great', 'nice', 'cool', 'fine',
  'exactly', 'true', 'absolutely', 'definitely', 'indeed', 'interesting', 'thanks', 'bye',
].map((phrase) => phrase.split(' ')).sort((a, b) => b.length - a.length);

/** So common that one of them alone, also in Buddy's sentence, says nothing about an echo. */
const SMALL_WORDS = new Set((
  'a an the and or but so if of to in on at for with from by is are was were be been do does did can could would should will '
  + 'have has had i you he she it we they me my your our its this that these those there what which who how when where why '
  + 'not no just about then than as'
).split(' '));

export function wordsOf(text: string): string[] {
  return (text ?? '').toLowerCase().replace(/['’]/g, '').split(/[^a-z0-9+#%]+/).filter(Boolean);
}

/** Where in its text Buddy is, from what the player knows. */
export interface Position {
  /** Characters said, when the voice reports its words. */
  chars?: number;
  /** 0 to 1, when the length of the audio is known. */
  fraction?: number;
  /** Otherwise the time since the first sound. */
  seconds?: number;
}
/** About 150 words a minute. */
const CHARS_PER_SECOND = 15;

export function charsSaid(text: string, at: Position): number {
  const chars = at.chars ?? (at.fraction !== undefined ? at.fraction * text.length : (at.seconds ?? 0) * CHARS_PER_SECOND);
  return Math.max(0, Math.min(text.length, Math.round(chars)));
}

/** The part of Buddy's text that was heard, without half a word at the end. */
export function heardPart(text: string, at: Position): string {
  const chars = charsSaid(text, at);
  if (chars >= text.length || /\s/.test(text[chars])) return text.slice(0, chars).trim();
  return text.slice(0, chars).replace(/\S*$/, '').trim();
}

/** What Buddy has said up to the end of the next sentence (the position is an estimate), and the words around the
 *  position: the previous, the current and the next sentence. */
function buddyWords(text: string, chars: number): { soFar: string[]; near: Set<string> } {
  const sentences = text.match(/[^.!?]+[.!?]*\s*/g) ?? [];
  let end = 0;
  let now = 0;
  for (; now < sentences.length - 1; now += 1) {
    end += sentences[now].length;
    if (end > chars) break;
  }
  return {
    soFar: wordsOf(sentences.slice(0, now + 2).join('')),
    near: new Set(wordsOf(sentences.slice(Math.max(0, now - 1), now + 2).join(''))),
  };
}

/** Which of the heard words are Buddy's own voice. */
function echoes(heard: string[], text: string, chars: number): boolean[] {
  const { soFar, near } = buddyWords(text, chars);
  const echo = heard.map(() => false);
  // Two or more words in Buddy's order.
  for (let i = 0; i < heard.length; i += 1) {
    let best = 0;
    for (let j = 0; j < soFar.length; j += 1) {
      let n = 0;
      while (i + n < heard.length && soFar[j + n] === heard[i + n]) n += 1;
      best = Math.max(best, n);
    }
    if (best >= 2) for (let n = 0; n < best; n += 1) echo[i + n] = true;
  }
  // One word from around the sentence Buddy is in.
  heard.forEach((word, i) => {
    if (near.has(word) && !SMALL_WORDS.has(word)) echo[i] = true;
  });
  // One or two misheard words in the middle of an echo ("a junk size" for "a chunk size").
  for (let i = 1; i < heard.length; i += 1) {
    if (echo[i] || !echo[i - 1]) continue;
    let end = i;
    while (end < heard.length && !echo[end]) end += 1;
    if (end < heard.length && end - i <= 2) for (let n = i; n < end; n += 1) echo[n] = true;
  }
  return echo;
}

/** The words of a person who wants to speak: without Buddy's own words and without listening along. */
export function realWords(heard: string, buddyText: string, chars: number): string[] {
  const words = wordsOf(heard);
  const skip = echoes(words, buddyText, chars);
  for (let i = 0; i < words.length;) {
    // The words arrive one by one, so the last ones may be the start of a phrase: "that makes" of "that makes sense".
    const phrase = LISTENING_ALONG.find((p) => p.every((word, n) => (i + n < words.length ? words[i + n] === word : true)));
    phrase?.forEach((_, n) => { if (i + n < words.length) skip[i + n] = true; });
    i += phrase?.length ?? 1;
  }
  return words.filter((_, i) => !skip[i]);
}

export function isInterruption(heard: string, buddyText: string, chars: number): boolean {
  return realWords(heard, buddyText, chars).length >= REAL_WORDS_TO_STOP;
}

/** Nothing but Buddy's own voice came back (at least two words of it). */
export function isEcho(heard: string, buddyText: string, chars: number): boolean {
  return echoes(wordsOf(heard), buddyText, chars).filter(Boolean).length >= 2 && !isInterruption(heard, buddyText, chars);
}

export interface Watch {
  quieter: boolean;
  /** Start of the sound that is going on, null in silence. */
  soundAt: number | null;
  lastVoiceAt: number | null;
  /** The sound was long enough to be a voice. */
  voice: boolean;
  /** This sound was judged to be noise: Buddy keeps its volume until it ends. */
  ignoring: boolean;
}
export const NOTHING_HEARD: Watch = { quieter: false, soundAt: null, lastVoiceAt: null, voice: false, ignoring: false };

export interface Moment {
  /** Milliseconds; all times on the same clock. */
  now: number;
  /** When the microphone last heard a voice, null when it has not. */
  lastVoiceAt: number | null;
  /** When that voice began, if the microphone knows: a voice is confirmed only after a moment. */
  voiceBeganAt?: number | null;
  /** Everything recognised since this listener began. */
  heard: string;
  buddyText: string;
  /** How far Buddy is (`charsSaid`). */
  chars: number;
}
/** `quieter` / `louder`: Buddy's volume. `stop`: the person wants to speak. */
export type Action = 'quieter' | 'louder' | 'stop' | null;

/** `echo`: Buddy got quieter only because of its own voice, which counts as a false trigger. */
export function step(watch: Watch, m: Moment): { watch: Watch; action: Action; echo: boolean } {
  const w = { ...watch };
  if (m.lastVoiceAt !== null && m.now - m.lastVoiceAt <= SAME_SOUND_GAP_MS) {
    if (w.soundAt === null) w.soundAt = Math.min(m.lastVoiceAt, m.voiceBeganAt ?? m.lastVoiceAt);
    w.lastVoiceAt = m.lastVoiceAt;
  } else {
    w.soundAt = null;
    w.ignoring = false;
  }
  if (w.soundAt !== null && m.now - w.soundAt >= QUIETER_AFTER_MS) w.voice = true;
  if (!w.voice) return { watch: w, action: null, echo: false };

  if (isInterruption(m.heard, m.buddyText, m.chars)) return { watch: { ...w, quieter: true }, action: 'stop', echo: false };
  const over = w.soundAt === null && m.now - (w.lastVoiceAt ?? 0) >= LOUDER_AFTER_QUIET_MS;
  const noise = w.quieter && w.soundAt !== null && m.now - w.soundAt >= NOISE_AFTER_MS;
  if (over || noise) {
    return {
      watch: { ...w, quieter: false, voice: false, ignoring: noise },
      action: w.quieter ? 'louder' : null,
      echo: w.quieter && isEcho(m.heard, m.buddyText, m.chars),
    };
  }
  if (!w.quieter && !w.ignoring && w.soundAt !== null) return { watch: { ...w, quieter: true }, action: 'quieter', echo: false };
  return { watch: w, action: null, echo: false };
}

/** Too many false triggers: Buddy finishes speaking before it listens, for the rest of this interview. */
export function turnsItselfOff(falseTriggers: number): boolean {
  return falseTriggers >= OFF_AFTER_FALSE_TRIGGERS;
}
export const TURNED_OFF_NOTE = 'I keep stopping by mistake, so from now on I finish speaking before I listen. '
  + 'Press Stop to cut in. Headphones help next time.';
