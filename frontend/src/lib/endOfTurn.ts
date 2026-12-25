/**
 * End-of-turn rule: how long the candidate must be quiet before their answer
 * counts as finished. Pure (no browser APIs) so the capture and the latency
 * benchmark run the same code.
 *
 * Original rule: one wait for everything. 1.5 s once the transcript has settled,
 * 1.7 s on the microphone alone, otherwise `eagerEndMs` (about 2.2 s). A
 * thinking pause and a finished answer looked the same, so the wait could not
 * be shortened without cutting candidates off.
 *
 * Adaptive rule (local addition): the words decide.
 *   - The transcript ends like a finished sentence → a short wait (default 0.9 s).
 *   - It trails off on a connector or filler ("and", "because", "um", "the")
 *     → the long wait (default 2.2 s): the candidate is mid-thought.
 *   - The server transcribed the answer during the pause (early transcript):
 *     a finished sentence waits 1.2 s. Whisper leaves out the full stop when a
 *     sentence was cut short, so that counts as trailing too: on 70 cuts inside
 *     a sentence it gave 55 away (the last word alone 13), with 1 false alarm
 *     in 14 finished answers.
 *   - No transcript (the server transcribes) but well over a second of voice
 *     → the original 1.7 s (without words a shorter wait cuts thinking pauses).
 * Answer continuation stays the safety net: a candidate who resumes after the
 * cut is added to the same answer.
 */

export type EndKind = 'complete' | 'trailing' | 'micOnly' | 'unsure';

export interface AdaptiveEndConfig {
  completeQuietMs: number;
  trailingQuietMs: number;
  micOnlyQuietMs: number;
  /** After a sentence the server heard end (early transcript). */
  transcribedQuietMs?: number;
}

export const DEFAULT_ADAPTIVE_END: AdaptiveEndConfig = {
  completeQuietMs: 900,
  trailingQuietMs: 2200,
  // No words to read: the measured trade-off (evaluation/latency) cuts 27% of
  // thinking pauses at 1.5 s against 10% at 1.7 s, so the original wait stays.
  micOnlyQuietMs: 1700,
  transcribedQuietMs: 1200,
};

/** Words a sentence does not end on: the candidate is still thinking. */
// Only words that almost never end a spoken sentence: "it", "this", "that",
// "on" and "about" are left out because answers often end on them
// ("…before using it", "I'd avoid that", "…turned on").
const TRAILING_WORDS = new Set([
  'and', 'but', 'or', 'because', 'although', 'though', 'while', 'if', 'whether', 'than', 'plus', 'versus', 'vs',
  'the', 'a', 'an', 'my', 'our', 'their', 'its', 'some', 'each', 'every',
  'to', 'of', 'for', 'with', 'from', 'into', 'between',
  'would', 'could', 'should', 'might', 'must',
  'i', "i'd", "i'm", "i've", "we're", "we'd",
  'um', 'uh', 'erm', 'hmm', 'mm', 'like', 'basically',
]);
/** A trailing word that is fine at the end of an answer ("…that is all I'd do", "…as well"). */
const FINAL_PHRASES = [/\bas well$/, /\bthat's it$/, /\bthat is it$/, /\bthat's all$/, /\band so on$/, /\bor so$/];

export function trailsOff(transcript: string): boolean {
  const text = transcript.trim().toLowerCase().replace(/[.!?,;:]+$/g, '');
  if (!text) return false;
  if (FINAL_PHRASES.some((re) => re.test(text))) return false;
  const last = text.split(/\s+/).pop() ?? '';
  return TRAILING_WORDS.has(last.replace(/[^a-z']/g, ''));
}

/** Whisper sometimes writes a whole long answer with no full stops; the missing
 *  one at the end then says nothing. Very short texts say little either. */
export function punctuationUsable(text: string): boolean {
  const words = text.split(/\s+/).filter(Boolean).length;
  return words >= 3 && (words <= 14 || /[.!?]/.test(text));
}

/** A server (Whisper) transcript that stops in the middle of a sentence. */
export function soundsUnfinished(text: string): boolean {
  const t = text.trim();
  return trailsOff(t) || /(\.\.\.|…)["']?$/.test(t) || !/[.!?]["']?$/.test(t);
}

export interface EndState {
  /** The browser recognizer is (still) expected to transcribe. */
  recognizerActive: boolean;
  /** It has a final result and nothing interim pending. */
  recognizerSettled: boolean;
  transcript: string;
  /** The server's text for everything heard so far; null until it has arrived. */
  serverText?: string | null;
  /** Total time the microphone heard voice in this answer. */
  voicedMs: number;
  /** Original rule's settings. */
  eagerEndMs: number;
  responsiveEnd: boolean;
}

export const SETTLED_ANSWER_QUIET_MS = 1500;
export const MIC_ONLY_VOICED_MS = 1500;
export const MIC_ONLY_QUIET_MS = 1700;

/** The original rule: [quiet needed, whether the recognizer has settled]. */
export function originalQuietNeeded(s: EndState): { quietMs: number; settled: boolean } {
  const settled = !s.recognizerActive || s.recognizerSettled;
  const clearAnswer = s.responsiveEnd && s.recognizerActive && s.recognizerSettled
    && s.transcript.split(/\s+/).filter(Boolean).length >= 3;
  const voicedAnswer = s.responsiveEnd && !s.recognizerActive && s.voicedMs >= MIC_ONLY_VOICED_MS;
  const quietMs = clearAnswer
    ? Math.min(s.eagerEndMs, SETTLED_ANSWER_QUIET_MS)
    : voicedAnswer
      ? Math.min(s.eagerEndMs, MIC_ONLY_QUIET_MS)
      : s.eagerEndMs;
  return { quietMs, settled };
}

/** The adaptive rule: [quiet needed, settled, how the end was judged]. */
export function adaptiveQuietNeeded(
  s: EndState, cfg: AdaptiveEndConfig = DEFAULT_ADAPTIVE_END,
): { quietMs: number; settled: boolean; kind: EndKind } {
  const settled = !s.recognizerActive || s.recognizerSettled;
  const words = s.transcript.split(/\s+/).filter(Boolean).length;
  if (s.recognizerActive && s.recognizerSettled && words >= 3) {
    return trailsOff(s.transcript)
      ? { quietMs: cfg.trailingQuietMs, settled, kind: 'trailing' }
      : { quietMs: cfg.completeQuietMs, settled, kind: 'complete' };
  }
  if (!s.recognizerActive && s.serverText && punctuationUsable(s.serverText)) {
    return soundsUnfinished(s.serverText)
      ? { quietMs: cfg.trailingQuietMs, settled, kind: 'trailing' }
      : { quietMs: cfg.transcribedQuietMs ?? cfg.micOnlyQuietMs, settled, kind: 'complete' };
  }
  if (!s.recognizerActive && s.voicedMs >= MIC_ONLY_VOICED_MS) {
    return { quietMs: cfg.micOnlyQuietMs, settled, kind: 'micOnly' };
  }
  return { ...originalQuietNeeded(s), kind: 'unsure' };
}

/** Somebody who has just interrupted Buddy ("wait, one question") often breathes before the rest. */
export function afterInterruption(cfg: AdaptiveEndConfig | null): AdaptiveEndConfig | null {
  return cfg && {
    ...cfg,
    completeQuietMs: Math.max(cfg.completeQuietMs, 1600),
    transcribedQuietMs: Math.max(cfg.transcribedQuietMs ?? cfg.micOnlyQuietMs, 1800),
  };
}
