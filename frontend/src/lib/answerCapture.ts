/**
 * Captures one candidate answer: MediaRecorder (audio/webm) + live browser
 * SpeechRecognition transcript (interim + final) + energy-based end-of-turn
 * detection.
 *
 * End-of-turn: the hosted client used Cartesia Ink's model-driven turn
 * detection with the thresholds from `realtime_token.turnDetection`
 * (start/eagerEnd/end probabilities + endTimeoutMs). A browser has no turn
 * model, so locally:
 *   - speech onset  = mic RMS above an adaptive threshold for `onsetMs`
 *   - "eager" end   = the recognizer has a FINAL result, nothing interim is
 *                     pending, and the mic has been quiet for `eagerEndMs`
 *                     (derived from eagerEndThreshold × endTimeoutMs)
 *   - hard end      = quiet for `endTimeoutMs` regardless of the recognizer
 * plus a manual "Done answering" button in the UI.
 *
 * The browser recognizer is optional. It needs an online service in Chrome, so
 * offline (or when the server transcribes with Whisper and the recognizer is
 * simply silent) it never produces a result. Once that is clear — it reported
 * a service error, or the candidate has audibly spoken for 2 s and it returned
 * nothing — the eager end runs on the microphone level alone; otherwise every
 * turn would wait for the hard end, more than twice as long.
 */

import type { ProblemKind } from './problemReporter';
import { adaptiveQuietNeeded, originalQuietNeeded, type AdaptiveEndConfig, type EndKind } from './endOfTurn';

export interface TurnDetectionConfig {
  startThreshold: number;
  eagerEndThreshold: number;
  endThreshold: number;
  endTimeoutMs: number;
  profile?: string;
  source?: string;
}

export const DEFAULT_TURN_DETECTION: TurnDetectionConfig = {
  // BUDDY_CARTESIA_TURN_PROFILES.balanced
  startThreshold: 0.8,
  eagerEndThreshold: 0.4,
  endThreshold: 0.2,
  endTimeoutMs: 5600,
  profile: 'balanced',
  source: 'code',
};

export interface CaptureResult {
  blob: Blob;
  mimeType: string;
  transcript: string;
  startedAt: Date;
  endedAt: Date;
  speechStartedAt: Date | null;
  /** When the candidate was last heard (null when nothing was said). */
  lastSpeechAt: Date | null;
  /** When the capture was stopped (end-of-turn decided, or "Done answering"). */
  stoppedAt: Date;
  /** How the end was judged: a finished sentence, a trailing one, the mic alone,
   *  or the original rule ('unsure'); 'manual' / 'timeout' otherwise. */
  endKind: EndKind | 'manual' | 'timeout';
  /** The room's calibrated noise level, so a follow-up capture can skip calibration. */
  noiseFloor: number;
  /** Set when the server transcribed during pauses: the capture, and the request
   *  that covers everything heard (absent when the candidate spoke after it). */
  captureId?: string;
  earlySeq?: number;
}

export interface CaptureCallbacks {
  onTranscript?: (finalText: string, interim: string) => void;
  onSpeechStart?: (at: Date) => void;
  onLevel?: (level: number) => void;
  /** Fired once when silence detection decides the turn is over. */
  onAutoEnd?: () => void;
  /** Fired when nothing at all was said for `noSpeechTimeoutMs`. */
  onNoSpeech?: () => void;
  /** The microphone, recorder or recognizer failed (for the reviewer, not the candidate). */
  onProblem?: (kind: ProblemKind, detail?: string) => void;
}

/** `SpeechRecognitionErrorEvent.error` values that mean "this will not work". */
const RECOGNIZER_FATAL_ERRORS = ['network', 'service-not-allowed', 'not-allowed', 'language-not-supported'];
/** Audible speech for this long with no recognizer result → it is not transcribing. */
const SILENT_RECOGNIZER_AFTER_VOICED_MS = 2000;
/** A live microphone always carries some noise; this is digital silence. */
const FLAT_LEVEL = 1e-5;
/** Too short a capture says nothing about the microphone. */
const MIN_JUDGED_MS = 10_000;
/** A sound this recent, not yet confirmed as voice, holds the end of the turn. */
const RESUME_HOLD_MS = 300;
/** Quiet this long → send the answer so far for transcription. */
const EARLY_AFTER_QUIET_MS = 300;
/** One request the candidate talked past may still be running; a third waits. */
const EARLY_MAX_RUNNING = 2;
/** While Buddy talks its words decide whether this is an interruption, so they are asked for during the speech too. */
const EARLY_WHILE_TALKING_MS = 700;
/** Beyond this the upload is no longer small; the answer is transcribed at the end. */
const EARLY_MAX_BYTES = 8 * 1024 * 1024;

/**
 * Local-only speech: the server reports (on the session status poll and the
 * room's token) whether the browser's own recognizer may run. Chrome's sends
 * audio to an online service, so it is off when the server transcribes with
 * Whisper. Captures that do not pass `browserRecognition` follow this value.
 */
let browserRecognitionAllowed = true;
export function setBrowserRecognitionAllowed(allowed: boolean): void {
  browserRecognitionAllowed = allowed;
}

export function speechRecognitionSupported(): boolean {
  return Boolean((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);
}

function newCaptureId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  // Not a secure context (plain http on another host): any unique v4-shaped id will do.
  return 'xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx'.replace(/x/g, () => Math.floor(Math.random() * 16).toString(16));
}

export class AnswerCapture {
  private recorder: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private recognition: any = null;
  private finals: string[] = [];
  private interim = '';
  /** The recognizer produced at least one result during this capture. */
  private sawRecognition = false;
  /** The recognizer reported that its service cannot be used (offline, blocked). */
  private recognizerBroken = false;
  /** How long the microphone has been above the voice threshold in total. */
  private voicedMs = 0;
  private lastVoicedTick = 0;
  private sampleLevel: (() => void) | null = null;
  private lastSampleAt = 0;
  /** Loudest level read so far, to tell a dead microphone from a quiet candidate. */
  private peakLevel = 0;
  private noSpeechFired = false;
  private stoppedAt: Date | null = null;
  private audioCtx: AudioContext | null = null;
  private raf: number | null = null;
  private timer: number | null = null;
  private stopped = false;
  private autoEndFired = false;
  private startedAt = new Date();
  private startedPerf = 0;
  private speechStartedAt: Date | null = null;
  private lastVoiceAt = 0;
  private aboveSince = 0;
  private noiseFloor = 0.01;
  private calibratedFloor = 0.01;
  private calibrationSamples: number[] = [];
  private mimeType = '';
  private endKind: EndKind | 'manual' | 'timeout' = 'manual';
  private debugGapAt = -1;
  /** Last frame above the voice threshold, before the 150 ms onset confirms it. */
  private lastAboveAt = 0;
  /** Early transcript (server transcription during a pause). */
  private readonly captureId = newCaptureId();
  private lastChunkAt = 0;
  private earlySeq = 0;
  private earlyRunning = 0;
  private earlySent: { seq: number; voiceAt: number; at: number } | null = null;
  private earlyText: string | null = null;
  private earlyShown = 0;

  constructor(
    private readonly micStream: MediaStream,
    private readonly cfg: TurnDetectionConfig,
    private readonly cb: CaptureCallbacks = {},
    private readonly opts: {
      mimeType?: string;
      lang?: string;
      noSpeechTimeoutMs?: number;
      responsiveEnd?: boolean;
      /** False: never start the browser's recognizer (local-only speech; the server transcribes). */
      browserRecognition?: boolean;
      /** Local addition: pause-aware end of turn (endOfTurn.ts); omitted = the original rule. */
      adaptiveEnd?: AdaptiveEndConfig | null;
      /** The room's noise level measured by an earlier capture: skip calibration
       *  (the candidate may already be talking when this one starts). */
      knownNoiseFloor?: number;
      /** Local addition: have the server transcribe the answer so far at each pause. */
      earlyTranscript?: ((blob: Blob, mimeType: string, captureId: string, seq: number) => Promise<string | null>) | null;
      /** True while Buddy is still talking (interrupting): only listen, the answer cannot end yet. */
      onlyListen?: () => boolean;
    } = {}
  ) {}

  get eagerEndMs(): number {
    return Math.max(1200, Math.round(this.cfg.endTimeoutMs * this.cfg.eagerEndThreshold));
  }

  get transcript(): string {
    return this.finals.join(' ').replace(/\s+/g, ' ').trim();
  }

  get hasSpeech(): boolean {
    return this.speechStartedAt !== null;
  }

  /** False once the browser recognizer is known not to be transcribing. */
  get recognizerActive(): boolean {
    if (!this.recognition || this.recognizerBroken) return false;
    return this.sawRecognition || this.voicedMs < SILENT_RECOGNIZER_AFTER_VOICED_MS;
  }

  /** Wall-clock time of the last detected voice (epoch ms), or null. */
  get lastSpeechAtMs(): number | null {
    if (!this.speechStartedAt) return null;
    return this.startedAt.getTime() + Math.round(this.lastVoiceAt - this.startedPerf);
  }

  /** The latest voice, on the `performance.now()` clock; null when nothing was heard. */
  get lastVoice(): { at: number; beganAt: number | null } | null {
    return this.speechStartedAt ? { at: this.lastVoiceAt, beganAt: this.aboveSince || null } : null;
  }

  /** How long the candidate has been answering, and how long they have been quiet now. */
  get talking(): { ms: number; quietMs: number } {
    if (!this.speechStartedAt) return { ms: 0, quietMs: 0 };
    return { ms: Date.now() - this.speechStartedAt.getTime(), quietMs: performance.now() - this.lastVoiceAt };
  }

  /** The room's noise level, once it has been measured. */
  get roomNoise(): number | undefined {
    return this.calibrationSamples.length < 24 ? undefined : this.calibratedFloor;
  }

  /** True while the candidate is mid-utterance (voice in the last 1.5 s). */
  get speakingNow(): boolean {
    return this.speechStartedAt !== null && performance.now() - this.lastVoiceAt < 1500;
  }

  start(): void {
    this.startedAt = new Date();
    this.startedPerf = performance.now();
    this.lastVoiceAt = this.startedPerf;
    const known = this.opts.knownNoiseFloor;
    if (known && Number.isFinite(known) && known > 0) {
      this.noiseFloor = Math.max(0.004, known);
      this.calibratedFloor = this.noiseFloor;
      this.calibrationSamples = new Array(24).fill(known);
    }
    const audioOnly = new MediaStream(this.micStream.getAudioTracks());

    // Recorder
    this.mimeType = this.opts.mimeType ?? '';
    try {
      this.recorder = this.mimeType
        ? new MediaRecorder(audioOnly, { mimeType: this.mimeType })
        : new MediaRecorder(audioOnly);
      this.mimeType = this.recorder.mimeType || this.mimeType || 'audio/webm';
      this.recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          this.chunks.push(e.data);
          this.lastChunkAt = performance.now();
        }
      };
      this.recorder.onerror = (e: any) => this.cb.onProblem?.('recorder_failed', e?.error?.name ?? 'recorder error');
      this.recorder.start(this.opts.earlyTranscript ? 100 : 250);
    } catch (e) {
      this.recorder = null;
      this.cb.onProblem?.('recorder_failed', (e as Error)?.name);
    }

    // Live transcript — skipped entirely in local-only mode, so no audio goes to
    // the browser vendor's speech service.
    const allowed = this.opts.browserRecognition ?? browserRecognitionAllowed;
    const SR = !allowed ? null : (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (SR) {
      const rec = new SR();
      rec.continuous = true;
      rec.interimResults = true;
      rec.lang = this.opts.lang ?? 'en-US';
      rec.onresult = (ev: any) => {
        let interim = '';
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const r = ev.results[i];
          if (r.isFinal) this.finals.push(String(r[0].transcript).trim());
          else interim += r[0].transcript;
        }
        this.interim = interim.trim();
        this.sawRecognition = true;
        this.lastVoiceAt = performance.now();
        if (!this.speechStartedAt && (this.interim || this.finals.length)) this.markSpeech();
        this.cb.onTranscript?.(this.transcript, this.interim);
      };
      rec.onerror = (ev: any) => {
        // 'no-speech' / 'aborted' are routine and onend restarts. These are not:
        // the service is unreachable or refused, and restarting only loops.
        if (RECOGNIZER_FATAL_ERRORS.includes(String(ev?.error)) && !this.recognizerBroken) {
          this.recognizerBroken = true;
          this.cb.onProblem?.('recognition_failed', String(ev.error));
        }
      };
      rec.onend = () => {
        // Chrome ends continuous recognition after a pause — keep it alive.
        if (!this.stopped && !this.recognizerBroken) {
          try {
            rec.start();
          } catch {
            /* already started */
          }
        }
      };
      try {
        rec.start();
        this.recognition = rec;
      } catch {
        this.recognition = null;
      }
    }

    // Level meter + silence detection
    try {
      const Ctx = window.AudioContext || (window as any).webkitAudioContext;
      this.audioCtx = new Ctx();
      const src = this.audioCtx.createMediaStreamSource(audioOnly);
      const analyser = this.audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      const sample = () => {
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const rms = Math.sqrt(sum / buf.length);
        this.lastSampleAt = performance.now();
        if (rms > this.peakLevel) this.peakLevel = rms;
        this.cb.onLevel?.(Math.min(1, rms * 8));
        this.onRms(rms);
      };
      this.sampleLevel = sample;
      const tick = () => {
        if (this.stopped) return;
        sample();
        this.raf = requestAnimationFrame(tick);
      };
      this.raf = requestAnimationFrame(tick);
    } catch {
      this.audioCtx = null;
    }

    // Periodic end-of-turn evaluation (rAF pauses in background tabs).
    this.timer = window.setInterval(() => this.evaluateEnd(), this.opts.earlyTranscript ? 100 : 200);
  }

  private markSpeech() {
    this.speechStartedAt = new Date();
    this.cb.onSpeechStart?.(this.speechStartedAt);
  }

  private onRms(rms: number) {
    const now = performance.now();
    // First ~400ms calibrate the room's noise floor.
    if (this.calibrationSamples.length < 24) {
      this.calibrationSamples.push(rms);
      if (this.calibrationSamples.length === 24) {
        const sorted = [...this.calibrationSamples].sort((a, b) => a - b);
        this.noiseFloor = Math.max(0.004, sorted[Math.floor(sorted.length / 2)]);
        this.calibratedFloor = this.noiseFloor;
      }
      return;
    }
    // startThreshold (0-1, Cartesia speech probability) scales how far above
    // the floor counts as voice: 0.8 → ~3.4× floor.
    const threshold = Math.max(0.015, this.noiseFloor * (1 + 3 * this.cfg.startThreshold));
    if (rms > threshold) {
      this.lastAboveAt = now;
      if (!this.aboveSince) this.aboveSince = now;
      if (now - this.aboveSince > 150) {
        this.lastVoiceAt = now;
        if (this.lastVoicedTick) this.voicedMs += now - this.lastVoicedTick;
        this.lastVoicedTick = now;
        if (!this.speechStartedAt) this.markSpeech();
      }
    } else {
      this.aboveSince = 0;
      this.lastVoicedTick = 0;
      // The noise floor stays as calibrated. A floor that followed the room during
      // the answer was tried and removed: in the live room test it was the only
      // capture difference between the two rules, and it brought no measured gain.
    }
  }

  /** The early transcript still covers everything heard: no sound since it was sent. */
  private earlyCurrent(): boolean {
    const s = this.earlySent;
    return s !== null && this.lastVoiceAt === s.voiceAt && this.lastAboveAt <= s.at;
  }

  private maybeTranscribeEarly(quiet: number, whileTalking = false) {
    const ask = this.opts.earlyTranscript;
    if (!ask || this.earlyRunning >= EARLY_MAX_RUNNING || this.earlyCurrent()) return;
    if (whileTalking && quiet < EARLY_AFTER_QUIET_MS) {
      const since = this.earlySent?.at ?? this.startedPerf + (this.speechStartedAt.getTime() - this.startedAt.getTime());
      if (performance.now() - since < EARLY_WHILE_TALKING_MS) return;
    } else {
      if (quiet < EARLY_AFTER_QUIET_MS) return;
      // The last recorded piece must reach past the end of the speech.
      if (this.lastChunkAt < Math.max(this.lastVoiceAt, this.lastAboveAt) + 150) return;
    }
    const blob = new Blob(this.chunks, { type: this.mimeType || 'audio/webm' });
    if (blob.size > EARLY_MAX_BYTES) return;
    const sent = { seq: ++this.earlySeq, voiceAt: this.lastVoiceAt, at: this.lastChunkAt };
    this.earlySent = sent;
    this.earlyText = null;
    this.earlyRunning += 1;
    ask(blob, this.mimeType || 'audio/webm', this.captureId, sent.seq)
      .then((text) => {
        if (this.stopped || text === null) return;
        if (sent.seq > this.earlyShown) {
          this.earlyShown = sent.seq;
          this.cb.onTranscript?.(text, '');
        }
        if (this.earlySent === sent) {
          this.earlyText = text;
          this.evaluateEnd();
        }
      })
      .catch(() => undefined) // the submitted answer is transcribed in full instead
      .finally(() => {
        this.earlyRunning -= 1;
      });
  }

  private evaluateEnd() {
    if (this.stopped || this.autoEndFired) return;
    const now = performance.now();
    // Animation frames stop in a hidden tab; without a level reading the
    // candidate's voice would look like silence and the turn would end
    // mid-sentence. This timer still runs there, so take the reading here.
    if (this.sampleLevel && now - this.lastSampleAt > 400) this.sampleLevel();
    const quiet = now - this.lastVoiceAt;
    if (this.opts.onlyListen?.()) {
      if (this.speechStartedAt && !this.recognizerActive) this.maybeTranscribeEarly(quiet, true);
      return;
    }
    if (!this.speechStartedAt) {
      const nst = this.opts.noSpeechTimeoutMs;
      if (nst && now - this.startedPerf > nst) {
        this.autoEndFired = true;
        this.noSpeechFired = true;
        this.cb.onNoSpeech?.();
      }
      return;
    }
    // Wait for the recognizer only while it can still be expected to answer.
    // Local-only speech has no transcript to settle on; a real answer (well over
    // a second of voice) still ends on a short pause, and answer continuation
    // catches a candidate who resumes while Buddy is thinking.
    const recognizerActive = this.recognizerActive;
    if (!recognizerActive) this.maybeTranscribeEarly(quiet);
    const state = {
      recognizerActive,
      recognizerSettled: this.finals.length > 0 && !this.interim,
      transcript: this.transcript,
      serverText: this.earlyCurrent() ? this.earlyText : null,
      voicedMs: this.voicedMs,
      eagerEndMs: this.eagerEndMs,
      responsiveEnd: Boolean(this.opts.responsiveEnd),
    };
    const decision = this.opts.adaptiveEnd && this.opts.responsiveEnd
      ? adaptiveQuietNeeded(state, this.opts.adaptiveEnd)
      : { ...originalQuietNeeded(state), kind: 'unsure' as EndKind };
    // Test hook (evaluation/latency/live_endpointing.py): defined only by a test
    // page; reports the decision once per silence that passes one second.
    const debug = (window as any).__buddyCaptureDebug;
    if (typeof debug === 'function' && quiet >= 1000 && this.debugGapAt !== this.lastVoiceAt) {
      this.debugGapAt = this.lastVoiceAt;
      debug({ kind: decision.kind, quietMs: decision.quietMs, voicedMs: Math.round(this.voicedMs),
              noiseFloor: this.noiseFloor, at: now, lastVoiceAt: this.lastVoiceAt });
    }
    // Found in the live room test: a candidate who resumes softly ("then compare…")
    // goes over the voice threshold in short bursts, and the 150 ms onset can take
    // 400 ms or more to confirm it, so the turn ended while they were talking. A
    // sound above the threshold in the last 300 ms, after the last confirmed voice,
    // holds the end until it is either confirmed as voice or dies away.
    const onsetPending = this.lastAboveAt > this.lastVoiceAt && now - this.lastAboveAt < RESUME_HOLD_MS;
    if ((decision.settled && quiet >= decision.quietMs && !onsetPending) || quiet >= this.cfg.endTimeoutMs) {
      this.autoEndFired = true;
      this.endKind = decision.settled && quiet >= decision.quietMs ? decision.kind : 'timeout';
      this.cb.onAutoEnd?.();
    }
  }

  /**
   * Was the microphone working? Judged once, when the capture ends and nobody was
   * heard, so a candidate who thinks first and then answers is never reported.
   * Skipped where silence is expected (coding: no no-speech timeout).
   */
  private judgeMicrophone() {
    if (this.speechStartedAt || !this.opts.noSpeechTimeoutMs) return;
    const ms = performance.now() - this.startedPerf;
    if (ms < MIN_JUDGED_MS) return;
    const listened = `listened for ${Math.round(ms / 1000)} s`;
    if (!this.audioCtx || this.audioCtx.state !== 'running') {
      this.cb.onProblem?.('mic_unreadable', `audio ${this.audioCtx?.state ?? 'unavailable'}, ${listened}`);
    } else if (this.peakLevel < FLAT_LEVEL) {
      this.cb.onProblem?.('mic_silent', listened);
    } else if (this.noSpeechFired) {
      this.cb.onProblem?.('no_speech', listened);
    }
  }

  /** Stops everything and resolves with the recorded answer. */
  stop(): Promise<CaptureResult> {
    if (this.stopped) {
      return Promise.resolve(this.result());
    }
    this.stopped = true;
    this.stoppedAt = new Date();
    this.judgeMicrophone();
    if (this.timer) window.clearInterval(this.timer);
    if (this.raf) cancelAnimationFrame(this.raf);
    try {
      this.recognition?.stop();
    } catch {
      /* ignore */
    }
    // Fold any pending interim text in: the recognizer may not finalize it.
    if (this.interim) {
      this.finals.push(this.interim);
      this.interim = '';
    }
    const closeCtx = () => {
      this.audioCtx?.close().catch(() => undefined);
    };
    return new Promise((resolve) => {
      const rec = this.recorder;
      if (!rec || rec.state === 'inactive') {
        closeCtx();
        resolve(this.result());
        return;
      }
      rec.onstop = () => {
        closeCtx();
        resolve(this.result());
      };
      try {
        rec.requestData();
      } catch {
        /* ignore */
      }
      rec.stop();
    });
  }

  /** Abort without producing a result. */
  cancel(): void {
    void this.stop();
  }

  private result(): CaptureResult {
    return {
      blob: new Blob(this.chunks, { type: this.mimeType || 'audio/webm' }),
      mimeType: this.mimeType || 'audio/webm',
      transcript: this.transcript,
      startedAt: this.startedAt,
      // B7: the answer ended when the candidate stopped talking, not when the
      // silence timer fired — so Human → AI latency excludes the wait.
      endedAt: this.lastSpeechAtMs !== null ? new Date(this.lastSpeechAtMs) : new Date(),
      speechStartedAt: this.speechStartedAt,
      lastSpeechAt: this.lastSpeechAtMs !== null ? new Date(this.lastSpeechAtMs) : null,
      stoppedAt: this.stoppedAt ?? new Date(),
      endKind: this.endKind,
      noiseFloor: this.calibratedFloor,
      ...(this.earlySeq ? { captureId: this.captureId } : {}),
      ...(this.earlySent && this.earlyCurrent() ? { earlySeq: this.earlySent.seq } : {}),
    };
  }
}
