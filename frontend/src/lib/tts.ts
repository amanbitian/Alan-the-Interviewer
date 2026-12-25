/**
 * Plays an interviewer turn: the server TTS audio when the turn has a
 * `ttsAudioUrl`, otherwise (provider "browser") the browser's speechSynthesis.
 * Resolves with the playback start/end timestamps the utterance route records.
 *
 * Voice choice: a voice installed on the device is preferred over a network
 * one. Chrome's "Google …" voices are synthesised by an online service — they
 * start late on a slow connection, are cut off after ~15 s per utterance and do
 * not work offline — while an installed voice starts at once and needs nothing
 * but the machine. A network voice is used only when the device has no English
 * voice of its own.
 */
import { withToken } from '@/api/client';
import type { Position } from './interrupt';

export interface PlaybackResult {
  startedAt: Date;
  endedAt: Date;
  via: 'audio' | 'speech' | 'none';
  /** Set when the voice failed (never when it was skipped): nothing was heard, or
   *  the server's voice failed and the browser's was used instead. */
  problem?: { kind: 'voice_not_played' | 'voice_fallback'; detail: string };
}

/** The result of the browser voice that stood in for the server's. */
function afterFallback(r: PlaybackResult, why: string): PlaybackResult {
  return { ...r, problem: r.problem
    ? { kind: 'voice_not_played', detail: `${why}; then ${r.problem.detail}` }
    : { kind: 'voice_fallback', detail: why } };
}

export interface PlaybackHandle {
  done: Promise<PlaybackResult>;
  /** The moment of the first sound, or null when nothing was played. */
  started: Promise<Date | null>;
  stop: () => void;
  /** Local addition, for interrupting. 0 to 1; the browser's own voice cannot change while it speaks. */
  setVolume: (volume: number) => void;
  /** Stop for now: `done` does not resolve until `resume` has played the rest, or `stop`. */
  pause: () => void;
  resume: () => void;
  /** How far Buddy got in its text. */
  position: () => Position;
}

export interface VoiceInfo {
  name: string;
  lang: string;
  /** True when the voice is installed on this device (no network needed). */
  local: boolean;
}

/** Best first. Only used to rank voices of the same kind (installed vs network). */
const VOICE_PREFS = [
  /\((Premium|Enhanced)\)/i,
  /Samantha/i,
  /\bAva\b/i,
  /\bZoe\b/i,
  /\bEvan\b/i,
  /\bAllison\b/i,
  /Microsoft (Aria|Jenny|Guy|Zira|David|Mark)/i,
  /Google US English/i,
  /Daniel/i,
];

/** Network voices are cut off after ~15 s per utterance (Chrome), so they get short chunks. */
const NETWORK_CHUNK_CHARS = 220;
const LOCAL_CHUNK_CHARS = 600;

function isEnglish(v: SpeechSynthesisVoice): boolean {
  return /^en([-_]|$)/i.test(v.lang);
}

function best(pool: SpeechSynthesisVoice[]): SpeechSynthesisVoice | null {
  if (!pool.length) return null;
  const us = pool.filter((v) => /^en[-_]US$/i.test(v.lang));
  for (const group of [us, pool]) {
    for (const p of VOICE_PREFS) {
      const v = group.find((x) => p.test(x.name));
      if (v) return v;
    }
  }
  return us[0] ?? pool[0];
}

function pickVoice(): SpeechSynthesisVoice | null {
  const voices = window.speechSynthesis?.getVoices?.() ?? [];
  const english = voices.filter(isEnglish);
  return best(english.filter((v) => v.localService)) ?? best(english) ?? voices[0] ?? null;
}

/** The voice Buddy will speak with on this device, or null before voices load. */
export function currentVoice(): VoiceInfo | null {
  const v = typeof window !== 'undefined' && window.speechSynthesis ? pickVoice() : null;
  return v ? { name: v.name, lang: v.lang, local: Boolean(v.localService) } : null;
}

/** Split long text into sentence chunks no longer than `max` characters. */
function chunks(text: string, max: number): string[] {
  const parts = text.match(/[^.!?]+[.!?]+["')\]]*\s*|[^.!?]+$/g) ?? [text];
  const out: string[] = [];
  let cur = '';
  for (const p of parts) {
    if ((cur + p).length > max && cur) {
      out.push(cur.trim());
      cur = p;
    } else cur += p;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

export function speakWithBrowser(text: string, rate = 1): PlaybackHandle {
  let stopped = false;
  let paused = false;
  let round = 0;          // a part that was cut off by a pause must not start the next one
  let continueSpeaking: () => void = () => undefined;
  let at: Position = { chars: 0 };
  let finished = false;
  let finishPlayback: () => void = () => undefined;
  const synth = window.speechSynthesis;
  let markStarted: (at: Date | null) => void = () => undefined;
  const started = new Promise<Date | null>((resolve) => (markStarted = resolve));
  const done = new Promise<PlaybackResult>((resolve) => {
    const startedAt = new Date();
    if (!synth || !text.trim()) {
      finished = true;
      markStarted(null);
      resolve({ startedAt, endedAt: new Date(), via: 'none',
        ...(text.trim() ? { problem: { kind: 'voice_not_played' as const, detail: 'this browser has no speech voice' } } : {}) });
      return;
    }
    synth.cancel();
    // A network voice is only ever picked when the device has no English voice
    // of its own, so there is nothing better to fall back to mid-utterance.
    const voice = pickVoice();
    const list = chunks(text, voice?.localService ? LOCAL_CHUNK_CHARS : NETWORK_CHUNK_CHARS);
    let i = 0;
    let realStart: Date | null = null;
    let lastError = '';
    // Safety net: if the engine never fires onend (known Chrome bug), finish
    // after a generous reading-time estimate.
    const estimateMs = Math.max(4000, (text.split(/\s+/).length / 2.3) * 1000 * 1.8);
    let guard = window.setTimeout(() => finish(), estimateMs + 8000);
    const finish = () => {
      if (finished) return;
      finished = true;
      window.clearTimeout(guard);
      markStarted(realStart);
      const silent = !stopped && !realStart;
      resolve({ startedAt: realStart ?? startedAt, endedAt: new Date(), via: 'speech',
        ...(silent ? { problem: { kind: 'voice_not_played' as const,
          detail: lastError || (voice ? 'the voice never started' : 'no English voice available') } } : {}) });
    };
    finishPlayback = finish;
    let before = 0;       // characters in the parts already said
    let current = '';
    let word = 0;         // the word being said, inside the current part
    // Speech cannot be paused reliably (Chrome drops a long pause), so it goes on from the start of the sentence.
    continueSpeaking = () => {
      window.clearTimeout(guard);
      guard = window.setTimeout(() => finish(), estimateMs + 8000);
      if (current) {
        const from = current.slice(0, word).search(/[^.!?]*$/);
        before += from;
        list[--i] = current.slice(from);
      }
      next();
    };
    const next = () => {
      if (stopped || i >= list.length) {
        finish();
        return;
      }
      current = list[i++];
      word = 0;
      const said = before;
      const mine = round;
      const u = new SpeechSynthesisUtterance(current);
      if (voice) u.voice = voice;
      u.rate = rate;
      // Each utterance advances exactly once, whichever of onend/onerror fires.
      let handled = false;
      const advance = () => {
        if (handled || mine !== round) return;
        handled = true;
        before += current.length + 1;
        next();
      };
      u.onboundary = (e) => {
        if (handled) return;
        word = e.charIndex;
        at = { chars: said + word };
      };
      u.onstart = () => {
        if (!realStart) {
          realStart = new Date();
          markStarted(realStart);
        }
      };
      u.onend = advance;
      u.onerror = (e) => {
        lastError = `browser voice error: ${e.error}`;
        advance();
      };
      try {
        synth.resume(); // a tab that was hidden can leave the engine paused
        synth.speak(u);
      } catch {
        advance();
      }
    };
    next();
  });
  return {
    done,
    started,
    stop: () => {
      if (finished) return;
      stopped = true;
      synth?.cancel();
      finishPlayback();
    },
    setVolume: () => undefined,
    pause: () => {
      if (finished || paused) return;
      paused = true;
      round += 1;
      synth?.cancel();
    },
    resume: () => {
      if (finished || !paused) return;
      paused = false;
      continueSpeaking();
    },
    position: () => at,
  };
}

/**
 * Local addition: play a WAV that is still being made (Buddy's cloned voice is
 * streamed sentence by sentence). An <audio> element waits for several seconds
 * of an open-ended stream before it starts (measured: first audio at the
 * client after 2.3 s, sound after 8.9 s), so the PCM is read as it arrives and
 * scheduled with Web Audio. Any failure before the first sound speaks the text
 * with the browser voice instead.
 */
export function playPcmStream(url: string, text: string): PlaybackHandle {
  const abort = new AbortController();
  let stopped = false;
  let paused = false;
  let finishWhenPlayed: () => void = () => undefined;
  let fallback: PlaybackHandle | null = null;
  let ctx: AudioContext | null = null;
  let gain: GainNode | null = null;
  let volume = 1;
  let firstAt = 0;          // on the audio clock, like `lastAt`
  let lastAt = 0;
  let complete = false;     // the whole text has arrived, so its length is known
  let finishTimer: number | null = null;
  let finishNow: () => void = () => undefined;
  let markStarted: (at: Date | null) => void = () => undefined;
  const started = new Promise<Date | null>((resolve) => (markStarted = resolve));
  const done = new Promise<PlaybackResult>((resolve) => {
    let startedAt: Date | null = null;
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      markStarted(startedAt);
      ctx?.close().catch(() => undefined);
      resolve({ startedAt: startedAt ?? new Date(), endedAt: new Date(), via: 'audio' });
    };
    finishNow = finish;
    const fail = (why: string) => {
      if (stopped || startedAt) {
        finish();
        return;
      }
      finished = true;
      ctx?.close().catch(() => undefined);
      fallback = speakWithBrowser(text);
      void fallback.started.then(markStarted);
      void fallback.done.then((r) => resolve(stopped ? r : afterFallback(r, why)));
    };
    (async () => {
      const res = await fetch(withToken(url) ?? url, { signal: abort.signal });
      if (!res.ok || res.status === 204 || !res.body) return fail(`voice audio: HTTP ${res.status}`);
      const Ctx = window.AudioContext || (window as any).webkitAudioContext;
      ctx = new Ctx();
      gain = ctx.createGain();
      gain.gain.value = volume;
      gain.connect(ctx.destination);
      await ctx.resume().catch(() => undefined);
      const reader = res.body.getReader();
      let head = new Uint8Array(0);
      let rate = 0;
      let channels = 1;
      let carry = new Uint8Array(0);
      let nextTime = 0;
      const playPcm = (bytes: Uint8Array) => {
        const frames = Math.floor(bytes.length / (2 * channels));
        if (!frames || !ctx) return;
        const view = new DataView(bytes.buffer, bytes.byteOffset, frames * 2 * channels);
        const buffer = ctx.createBuffer(1, frames, rate);
        const out = buffer.getChannelData(0);
        for (let i = 0; i < frames; i++) out[i] = view.getInt16(i * 2 * channels, true) / 32768;
        const src = ctx.createBufferSource();
        src.buffer = buffer;
        src.connect(gain);
        const at = Math.max(ctx.currentTime + 0.03, nextTime);
        src.start(at);
        nextTime = at + buffer.duration;
        lastAt = nextTime;
        if (!startedAt) {
          firstAt = at;
          startedAt = new Date(Date.now() + (at - ctx.currentTime) * 1000);
          markStarted(startedAt);
        }
      };
      for (;;) {
        const { value, done: end } = await reader.read();
        if (end) break;
        if (!value || stopped) continue;
        let chunk = value;
        if (!rate) {
          // Header: 'fmt ' gives channels and rate; samples start after the 'data' chunk id + size.
          const joined = new Uint8Array(head.length + chunk.length);
          joined.set(head);
          joined.set(chunk, head.length);
          head = joined;
          const ascii = (o: number) => String.fromCharCode(head[o], head[o + 1], head[o + 2], head[o + 3]);
          let dataAt = -1;
          for (let o = 12; o + 8 <= head.length; ) {
            const id = ascii(o);
            const size = new DataView(head.buffer, o + 4, 4).getUint32(0, true);
            if (id === 'fmt ' && o + 16 <= head.length) {
              const fmt = new DataView(head.buffer, o + 8);
              channels = fmt.getUint16(2, true) || 1;
              rate = fmt.getUint32(4, true);
            }
            if (id === 'data') {
              dataAt = o + 8;
              break;
            }
            o += 8 + size + (size % 2);
          }
          if (dataAt < 0 || !rate) {
            rate = 0;
            if (head.length > 4096) return fail('voice audio: not a WAV stream');
            continue;
          }
          chunk = head.subarray(dataAt);
        }
        const bytes = new Uint8Array(carry.length + chunk.length);
        bytes.set(carry);
        bytes.set(chunk, carry.length);
        const usable = bytes.length - (bytes.length % (2 * channels));
        carry = bytes.slice(usable);
        playPcm(bytes.subarray(0, usable));
      }
      if (!startedAt) return fail('voice audio: empty');
      complete = true;
      finishWhenPlayed = () => {
        const left = ctx ? Math.max(0, nextTime - ctx.currentTime) : 0;
        finishTimer = window.setTimeout(finish, left * 1000 + 50);
      };
      if (!paused) finishWhenPlayed();
    })().catch((e) => fail(`voice audio: ${(e as Error)?.name ?? 'failed'}`));
  });
  return {
    done,
    started,
    stop: () => {
      stopped = true;
      abort.abort();
      (fallback as PlaybackHandle | null)?.stop();
      finishNow();
    },
    setVolume: (v) => {
      volume = v;
      if (gain && ctx) gain.gain.setTargetAtTime(v, ctx.currentTime, 0.05);
    },
    pause: () => {
      if (fallback) return fallback.pause();
      paused = true;
      if (finishTimer !== null) window.clearTimeout(finishTimer);
      void ctx?.suspend().catch(() => undefined);
    },
    resume: () => {
      if (fallback) return fallback.resume();
      paused = false;
      void ctx?.resume().catch(() => undefined).then(() => finishWhenPlayed());
    },
    position: () => {
      if (fallback) return fallback.position();
      if (!ctx || !firstAt) return { chars: 0 };
      const seconds = Math.max(0, ctx.currentTime - firstAt);
      return complete && lastAt > firstAt ? { fraction: Math.min(1, seconds / (lastAt - firstAt)) } : { seconds };
    },
  };
}

export function playTurn(turn: { ttsAudioUrl: string | null; contentText: string | null; ttsAudioStream?: boolean | null }): PlaybackHandle {
  const text = turn.contentText ?? '';
  if (!turn.ttsAudioUrl) return speakWithBrowser(text);
  if (turn.ttsAudioStream && typeof fetch === 'function' && typeof ReadableStream !== 'undefined') {
    return playPcmStream(turn.ttsAudioUrl, text);
  }

  const audio = new Audio(withToken(turn.ttsAudioUrl));
  let fallback: PlaybackHandle | null = null;
  let stopped = false;
  let markStarted: (at: Date | null) => void = () => undefined;
  const started = new Promise<Date | null>((resolve) => (markStarted = resolve));
  const done = new Promise<PlaybackResult>((resolve) => {
    let startedAt: Date | null = null;
    let failed = false;
    const fail = (why: string) => {
      if (failed) return; // onerror and the rejected play() both report one failure
      failed = true;
      if (stopped) {
        markStarted(startedAt);
        resolve({ startedAt: startedAt ?? new Date(), endedAt: new Date(), via: 'audio' });
        return;
      }
      // 204 (provider "browser"), network error or autoplay refusal → speak it.
      fallback = speakWithBrowser(text);
      void fallback.started.then(markStarted);
      void fallback.done.then((r) => resolve(stopped ? r : afterFallback(r, why)));
    };
    audio.onplaying = () => {
      if (!startedAt) {
        startedAt = new Date();
        markStarted(startedAt);
      }
    };
    audio.onended = () => {
      markStarted(startedAt);
      resolve({ startedAt: startedAt ?? new Date(), endedAt: new Date(), via: 'audio' });
    };
    audio.onerror = () => fail(`voice audio: media error ${audio.error?.code ?? ''}`.trim());
    audio.play().catch((e) => fail(`voice audio: ${(e as Error)?.name ?? 'failed'}`));
  });
  return {
    done,
    started,
    stop: () => {
      stopped = true;
      audio.pause();
      audio.dispatchEvent(new Event('ended'));
      (fallback as PlaybackHandle | null)?.stop();
    },
    setVolume: (v) => {
      audio.volume = v;
    },
    pause: () => (fallback ? fallback.pause() : audio.pause()),
    resume: () => {
      if (fallback) fallback.resume();
      else void audio.play().catch(() => undefined);
    },
    position: () => {
      if (fallback) return fallback.position();
      return Number.isFinite(audio.duration) && audio.duration > 0
        ? { fraction: audio.currentTime / audio.duration } : { seconds: audio.currentTime };
    },
  };
}

// Voices load asynchronously in Chrome.
if (typeof window !== 'undefined' && window.speechSynthesis) {
  window.speechSynthesis.getVoices();
  window.speechSynthesis.onvoiceschanged = () => window.speechSynthesis.getVoices();
}
