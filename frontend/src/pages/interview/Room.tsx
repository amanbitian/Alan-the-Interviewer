/**
 * Interview room — the candidate side of the turn loop:
 *
 *   interviewer turn → speak it (ttsAudioUrl or speechSynthesis)
 *     → listen (MediaRecorder + SpeechRecognition + silence detection)
 *     → POST utterance {audio, mimeType, clientTranscript, timing…}
 *     → "Buddy is thinking…" → next turn | null (complete)
 *
 * Answer continuation (AnswerContinuation.ts): while Buddy is thinking the
 * browser keeps listening; if the candidate resumes, the in-flight response's
 * next question is NOT played — the continuation is submitted with
 * `supersedesAnswerToTurnId` = the question being answered and the server
 * rolls the half-answer back. The candidate can also trigger this manually
 * ("I wasn't finished") until they submit an answer to the new question.
 *
 * Buddy Tech (technical_interview sessions, detected from /tech/state):
 *   - the shared editor and problem panel replace the orb layout;
 *   - a `silent` reply means "nothing to say" — keep listening, don't speak;
 *   - in quiet phases (coding / testing) there is no no-speech timeout, and a
 *     tick every 5 s lets the server's policy engine speak first (hint, time
 *     check, check-in) — never while the candidate is talking.
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Col, Input, Modal, Progress, Row, Space, Tag, Tooltip, Typography } from 'antd';
import {
  CheckOutlined,
  EditOutlined,
  ExpandOutlined,
  LogoutOutlined,
  RedoOutlined,
  SoundOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import { api, ApiError, errorMessage } from '@/api/client';
import type { BuddyTurn, SubmitBuddyUtteranceResponse } from '@/api/types';
import {
  AnswerCapture,
  type CaptureResult,
  DEFAULT_TURN_DETECTION,
  type TurnDetectionConfig,
} from '@/lib/answerCapture';
import { currentVoice, playTurn, speakWithBrowser, type PlaybackHandle } from '@/lib/tts';
import { createProblemReporter } from '@/lib/problemReporter';
import { DEFAULT_ADAPTIVE_END, type AdaptiveEndConfig } from '@/lib/endOfTurn';
import { blobToDataUrl, formatDuration, pickAudioMimeType } from '@/lib/media';
import { techApi, type TechState } from '@/api/tech';
import { blueprintApi, type CodeWorkspace } from '@/api/blueprint';
import { useFaceTrackerStatus } from '@/lib/faceTracker';
import { CodePanel, type CodePanelHandle } from '@/pages/blueprint/CodePanel';
import { TechEditor, TechProblemPanel } from './TechWorkspace';

const { Text, Title } = Typography;

type Phase = 'loading' | 'speaking' | 'listening' | 'thinking' | 'error' | 'done';

const NO_SPEECH_TIMEOUT_MS = 90_000;
// This much sound with no words recognised is a failure, not a cough or a chair.
const UNRECOGNISED_AFTER_MS = 2_000;
// After the candidate asked for a moment ("give me a second") Buddy waits: the silence check-in is
// spaced out, and a silent stretch never ends the interview (see the hold branch in submitPayload).
const WAIT_NO_SPEECH_TIMEOUT_MS = 300_000;
// When the evaluator is unavailable the server stores nothing for that answer, so the same answer
// can be sent again. Two more tries before the interview is stopped: a short one for a blip, and one
// past the LLM client's 30-second circuit-breaker window.
const UNAVAILABLE_RETRY_DELAYS_MS = [5_000, 30_000];
/** Shortest voice that counts as the candidate continuing their answer. */
const CONTINUATION_MIN_SPEECH_MS = 600;
const TECH_TICK_MS = 5_000;
// Blueprint coding: someone who spoke and then went on typing is not waiting for a
// reply. Their answer ends only after this long without a keystroke.
const CODING_PAUSE_MS = 15_000;
/** A sound this soon after a keystroke may be the keyboard itself, not speech. */
const KEYBOARD_NOISE_MS = 1_500;
// Buddy Tech: a reply slower than this gets a short neutral filler first.
const FILLER_AFTER_MS = 900;
// General and domain tracks: their replies always need a model call, so only a
// noticeably slow one gets the filler.
const CONVERSATION_FILLER_AFTER_MS = 1800;
const FILLERS = ['Okay.', 'Mm-hm.', 'Right.'];
// Said before Buddy has judged the answer, so never anything that sounds like
// agreement ("Right."): only a neutral backchannel.
const INSTANT_FILLERS = ['Mm-hm.', 'Okay.'];

export function isInterviewerUnavailable(e: unknown): boolean {
  return (
    e instanceof ApiError &&
    (e.status === 503 ||
      e.code === 'alan_interviewer_unavailable' ||
      /technical issue on our side/i.test(e.message))
  );
}

function isSessionNotInProgress(e: unknown): boolean {
  return e instanceof ApiError && e.status === 422 && /Cannot submit a turn while session is/i.test(e.message);
}

interface PendingSubmit {
  result: CaptureResult;
  answeredTurn: BuddyTurn;
  tts: { startedAt?: Date; endedAt?: Date };
  supersedes?: string;
  /** How many times this answer has been re-sent after an "interviewer unavailable" reply. */
  unavailableRetries?: number;
  /** An instant neutral acknowledgement is played for this answer (the server then adds none). */
  instantAck?: boolean;
  /** The candidate typed this answer (no audio; no continuation listening). */
  typed?: boolean;
  finishAfterSubmit?: boolean;
}

export const InterviewRoom: React.FC<{
  sessionId: string;
  firstTurn: BuddyTurn | null;
  /** The conversation before `firstTurn`, when coming back to a session. */
  earlierTurns?: { role: 'buddy' | 'you'; text: string }[];
  cameraStream: MediaStream;
  videoRef: React.RefObject<HTMLVideoElement>;
  durationSec?: number;
  /** Interview time already used (returning after a disconnect). */
  elapsedSec?: number;
  practice?: { topic: string; endsAt: number; durationMinutes: number; kind?: string };
  proctorNote?: string | null;
  onComplete: () => void;
  onLeave: () => void;
  onUnavailable: () => void;
  onEnded: (reason: string) => void;
}> = ({
  sessionId,
  firstTurn,
  earlierTurns,
  cameraStream,
  videoRef,
  durationSec,
  elapsedSec = 0,
  practice,
  proctorNote,
  onComplete,
  onLeave,
  onUnavailable,
  onEnded,
}) => {
  const [phase, setPhase] = useState<Phase>('loading');
  const [turn, setTurn] = useState<BuddyTurn | null>(null);
  const [finalText, setFinalText] = useState('');
  const [interim, setInterim] = useState('');
  const [level, setLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [continuingNote, setContinuingNote] = useState<string | null>(null);
  const [history, setHistory] = useState<{ role: 'buddy' | 'you'; text: string }[]>(() => earlierTurns ?? []);
  const [startedAt] = useState(() => Date.now() - elapsedSec * 1000);
  const [now, setNow] = useState(Date.now());
  const [fullscreen, setFullscreen] = useState(Boolean(document.fullscreenElement));
  const [canContinuePrev, setCanContinuePrev] = useState(false);
  const [tdCfg, setTdCfg] = useState<TurnDetectionConfig>(DEFAULT_TURN_DETECTION);
  const [tech, setTech] = useState<TechState | null>(null);
  /** Blueprint interviews: the coding problem, while one is being solved. */
  const [workspace, setWorkspace] = useState<CodeWorkspace | null>(null);
  const workspaceRef = useRef<CodeWorkspace | null>(null);
  const codePanel = useRef<CodePanelHandle>(null);
  const [hintBusy, setHintBusy] = useState(false);
  const [doneBusy, setDoneBusy] = useState(false);
  const tracker = useFaceTrackerStatus();

  const td = useRef<TurnDetectionConfig>(DEFAULT_TURN_DETECTION);
  const continuationEnabled = useRef(true);
  const mimeType = useRef(pickAudioMimeType());
  const playback = useRef<PlaybackHandle | null>(null);
  const fillerPlayback = useRef<PlaybackHandle | null>(null);
  const capture = useRef<AnswerCapture | null>(null);
  const contCapture = useRef<AnswerCapture | null>(null);
  const currentTurn = useRef<BuddyTurn | null>(null);
  const ttsTimes = useRef<{ startedAt?: Date; endedAt?: Date }>({});
  const lastAnswered = useRef<{ turn: BuddyTurn; tts: { startedAt?: Date; endedAt?: Date } } | null>(null);
  const supersedeTarget = useRef<{ turn: BuddyTurn; tts: { startedAt?: Date; endedAt?: Date } } | null>(null);
  const submitting = useRef(false);
  const retryPayload = useRef<PendingSubmit | null>(null);
  const unmounted = useRef(false);
  // Local-only telemetry: the moments around the answer just sent, reported
  // once the reply to it starts playing (see api.turnTiming).
  const replyTiming = useRef<{ lastSpeechAt: Date | null; submittedAt: Date; receivedAt: Date } | null>(null);
  const techRef = useRef<TechState | null>(null);
  const phaseRef = useRef<Phase>('loading');
  const lastTypingAt = useRef<number>(0);
  const fillerIdx = useRef(0);
  // undefined until the token says: captures then follow the status poll's value.
  const browserRecognition = useRef<boolean | undefined>(undefined);
  const thinkingFiller = useRef<{ enabled: boolean; afterMs: number; instant: boolean; instantAfterMs: number; clips?: Record<string, string> }>(
    { enabled: true, afterMs: CONVERSATION_FILLER_AFTER_MS, instant: false, instantAfterMs: 150 });
  const adaptiveEnd = useRef<AdaptiveEndConfig | null>(null);
  const earlyTranscript = useRef(false);
  phaseRef.current = phase;

  const micStream = useRef(new MediaStream(cameraStream.getAudioTracks()));
  // offline_plan 1.8: the microphone was unplugged or revoked mid-interview.
  const micLost = useRef(false);
  const [micGen, setMicGen] = useState(0);
  // Latest parent callbacks / own handlers, so long-lived async closures never
  // call a stale version.
  const cbs = useRef({ onComplete, onLeave, onUnavailable, onEnded });
  cbs.current = { onComplete, onLeave, onUnavailable, onEnded };
  const submitAnswerRef = useRef<() => Promise<void>>(async () => undefined);
  const contDoneRef = useRef<(() => void) | null>(null);
  // Local addition: microphone and voice failures, reported for the reviewer.
  const [reportProblem] = useState(() =>
    createProblemReporter((r) => api.technicalProblem(sessionId, r), {
      // Refused for good (an ended session, an older server): do not keep trying.
      worthRetrying: (e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500),
    }));
  const resumedRef = useRef(false);

  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    const onFs = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFs);
    return () => {
      window.clearInterval(t);
      document.removeEventListener('fullscreenchange', onFs);
    };
  }, []);

  useEffect(() => {
    if (videoRef.current) videoRef.current.srcObject = cameraStream;
  }, [cameraStream, videoRef]);

  const stopAll = useCallback(() => {
    playback.current?.stop();
    playback.current = null;
    fillerPlayback.current?.stop();
    fillerPlayback.current = null;
    capture.current?.cancel();
    contCapture.current?.cancel();
    capture.current = null;
    contCapture.current = null;
  }, []);

  // ── turn loop ───────────────────────────────────────────────────────────

  const finish = useCallback(() => {
    if (phaseRef.current === 'done') return;
    phaseRef.current = 'done';
    setPhase('done');
    stopAll();
    cbs.current.onComplete();
  }, [stopAll]);

  useEffect(() => {
    if (practice && performance.now() >= practice.endsAt && phase !== 'thinking') finish();
  }, [practice, now, phase, finish]);

  const handleApiError = useCallback(
    (e: unknown, payload: PendingSubmit | null) => {
      if (isInterviewerUnavailable(e)) {
        // offline_plan 1.4: the model being down for a moment must not end the
        // interview. Keep the answer (it is re-sent with its question id, so a
        // retry never advances twice) and offer Retry here in the room.
        capture.current?.cancel();
        capture.current = null;
        retryPayload.current = payload;
        setError(
          'Buddy could not reply just now. Your answer has been kept. Wait a moment, then press Retry.'
        );
        setPhase('error');
        return;
      }
      if (isSessionNotInProgress(e)) {
        stopAll();
        cbs.current.onEnded(errorMessage(e));
        return;
      }
      retryPayload.current = payload;
      setError(errorMessage(e));
      setPhase('error');
    },
    [stopAll]
  );

  const refreshTech = useCallback(async () => {
    if (!techRef.current) return;
    try {
      const st = await techApi.state(sessionId);
      techRef.current = st;
      setTech(st);
    } catch {
      /* keep the last state */
    }
  }, [sessionId]);

  const refreshWorkspace = useCallback(async () => {
    if (practice?.kind !== 'blueprint') return;
    for (let attempt = 0; attempt < 3 && !unmounted.current; attempt += 1) {
      try {
        const ws = await blueprintApi.workspace(sessionId);
        workspaceRef.current = ws.active && ws.problem ? ws : null;
        setWorkspace(workspaceRef.current);
        return;
      } catch (e) {
        if (e instanceof ApiError && e.status >= 400 && e.status < 500) return;
        await new Promise((r) => window.setTimeout(r, 500));   // keep the last state meanwhile
      }
    }
  }, [practice?.kind, sessionId]);

  const startListening = useCallback(
    (supersedes?: { turn: BuddyTurn; tts: { startedAt?: Date; endedAt?: Date } }) => {
      if (unmounted.current) return;
      // Coding / testing: silence is thinking, not a missing answer.
      const quiet = Boolean(techRef.current?.current.quiet || workspaceRef.current);
      supersedeTarget.current = supersedes ?? null;
      setFinalText('');
      setInterim('');
      setPhase('listening');
      // The capture keeps recording until it is stopped, so words said meanwhile are kept.
      const endWhenNotTyping = () => {
        if (capture.current !== cap || unmounted.current) return;
        const spokeAt = cap.lastSpeechAtMs ?? 0;
        const typedAt = lastTypingAt.current;
        const wait = (typedAt + KEYBOARD_NOISE_MS > spokeAt ? typedAt + CODING_PAUSE_MS : spokeAt + cap.eagerEndMs) - Date.now();
        if (wait > 0) window.setTimeout(endWhenNotTyping, wait + 50);
        else void submitAnswerRef.current();
      };
      const cap = new AnswerCapture(
        micStream.current,
        td.current,
        {
          onTranscript: (f, i) => {
            setFinalText(f);
            setInterim(i);
          },
          onLevel: setLevel,
          onAutoEnd: () => (workspaceRef.current ? endWhenNotTyping() : void submitAnswerRef.current()),
          onNoSpeech: () => void submitAnswerRef.current(),
          onProblem: (kind, detail) => {
            // Silence is expected after "give me a moment" and after reopening an answer.
            if (kind === 'no_speech' && (supersedes || currentTurn.current?.isWait)) return;
            reportProblem(kind, detail, currentTurn.current?.turnId);
          },
        },
        {
          mimeType: mimeType.current,
          browserRecognition: browserRecognition.current,
          responsiveEnd: continuationEnabled.current && !quiet && !supersedes && !currentTurn.current?.isWait,
          // Pause-aware end of turn (server switch; never while coding, where silence is thinking).
          adaptiveEnd: quiet ? null : adaptiveEnd.current,
          // The server listens during pauses, so its transcript is ready when the answer ends.
          earlyTranscript: quiet || supersedes || !earlyTranscript.current ? null
            : async (blob, mime, captureId, seq) =>
                (await api.earlyTranscript(sessionId, { audio: await blobToDataUrl(blob), mimeType: mime, captureId, seq })).text,
          noSpeechTimeoutMs: supersedes
            ? 20_000
            : quiet
              ? undefined
              : currentTurn.current?.isWait
                ? WAIT_NO_SPEECH_TIMEOUT_MS
                : NO_SPEECH_TIMEOUT_MS,
        }
      );
      capture.current = cap;
      cap.start();
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  const presentTurn = useCallback(
    async (t: BuddyTurn) => {
      if (unmounted.current) return;
      currentTurn.current = t;
      setTurn(t);
      if (t.contentText) setHistory((h) => [...h, { role: 'buddy', text: t.contentText as string }]);
      setPhase('speaking');
      ttsTimes.current = {};
      const techRefresh = t.awaiting === 'interview_complete' ? undefined : Promise.all([refreshTech(), refreshWorkspace()]);
      const h = playTurn(t);
      playback.current = h;
      const waited = replyTiming.current;
      replyTiming.current = null;
      if (waited) {
        void h.started.then((at) => {
          if (!at) return;
          const voice = t.ttsAudioUrl ? null : currentVoice();
          api
            .turnTiming(sessionId, {
              interviewerTurnId: t.turnId,
              ...(waited.lastSpeechAt ? { lastSpeechAt: waited.lastSpeechAt.toISOString() } : {}),
              answerSubmittedAt: waited.submittedAt.toISOString(),
              responseReceivedAt: waited.receivedAt.toISOString(),
              playbackStartedAt: at.toISOString(),
              playbackVia: t.ttsAudioUrl ? 'audio' : 'speech',
              ...(voice ? { voiceName: voice.name.slice(0, 200), voiceLocal: voice.local } : {}),
            })
            .catch(() => undefined);
        });
      }
      const res = await h.done;
      if (res.problem) reportProblem(res.problem.kind, res.problem.detail, t.turnId);
      if (playback.current !== h || unmounted.current) return; // superseded by a manual action
      playback.current = null;
      ttsTimes.current = { startedAt: res.startedAt, endedAt: res.endedAt };
      if (t.awaiting === 'interview_complete') {
        finish();
        return;
      }
      await techRefresh;
      if (unmounted.current || currentTurn.current?.turnId !== t.turnId) return;
      if (playback.current !== null || unmounted.current) return;
      startListening();
    },
    [finish, refreshTech, refreshWorkspace, sessionId, startListening]
  );

  const send = useCallback(
    async (p: PendingSubmit): Promise<SubmitBuddyUtteranceResponse> => {
      const { result, tts, supersedes } = p;
      // The question this answers, so a resubmit (reload, retry, double send)
      // gets the current question back instead of advancing twice. A
      // continuation names its question through `supersedes` instead.
      const answers = {
        ...(supersedes ? {} : { answersTurnId: p.answeredTurn.turnId }),
        ...(p.instantAck ? { clientAcknowledged: true } : {}),
      };
      const timing = {
        startedAt: result.startedAt.toISOString(),
        endedAt: result.endedAt.toISOString(),
        ...(tts.startedAt ? { ttsPlaybackStartedAt: tts.startedAt.toISOString() } : {}),
        ...(tts.endedAt ? { ttsPlaybackEndedAt: tts.endedAt.toISOString() } : {}),
        ...(result.speechStartedAt ? { candidateResponseStartedAt: result.speechStartedAt.toISOString() } : {}),
      };
      if (result.blob.size === 0) {
        // No audio captured (recorder unsupported, or a typed answer) — the
        // transcript-only turn route.
        const r = await api.turns(sessionId, {
          ...timing, ...answers, transcriptText: result.transcript, ...(p.typed ? { inputMode: 'typed' as const } : {}),
        });
        return { ...r, transcript: result.transcript };
      }
      const audio = await blobToDataUrl(result.blob);
      return api.utterance(sessionId, {
        audio,
        mimeType: result.mimeType,
        clientTranscript: result.transcript.slice(0, 4000),
        ...(result.captureId ? { captureId: result.captureId } : {}),
        ...(result.earlySeq ? { earlySeq: result.earlySeq } : {}),
        ...timing,
        ...answers,
        ...(supersedes ? { supersedesAnswerToTurnId: supersedes } : {}),
      });
    },
    [sessionId]
  );

  const submitPayload = useCallback(
    async (p: PendingSubmit) => {
      submitting.current = true;
      setPhase('thinking');
      setError(null);
      if (p.result.transcript && !p.unavailableRetries) {
        setHistory((h) => [...h, { role: 'you', text: (p.supersedes ? '… ' : '') + p.result.transcript }]);
      }

      // Keep listening while Buddy thinks (answer continuation).
      let resumed = false;
      resumedRef.current = false;
      let contDone: (() => void) | null = null;
      const contFinished = new Promise<void>((r) => (contDone = r));
      contDoneRef.current = () => contDone?.();
      const startCont = () => {
        const cont = new AnswerCapture(
          micStream.current,
          td.current,
          {
            onSpeechStart: () => {
              resumed = true;
              resumedRef.current = true;
              setContinuingNote("Keep going — we'll add this to your previous answer.");
              setPhase('listening');
            },
            onTranscript: (f, i) => {
              setFinalText(f);
              setInterim(i);
            },
            onLevel: setLevel,
            onAutoEnd: () => contDone?.(),
          },
          // The room was measured during the answer: a continuation that starts
          // after the filler, when the candidate may already be talking, must not
          // calibrate on their voice and then miss it.
          { mimeType: mimeType.current, browserRecognition: browserRecognition.current,
            knownNoiseFloor: p.result.noiseFloor }
        );
        contCapture.current = cont;
        setFinalText('');
        setInterim('');
        cont.start();
      };
      if (continuationEnabled.current && !p.typed && !p.finishAfterSubmit) startCont();

      // Buddy Tech: if the reply is slow (a model turn), say a short neutral
      // filler so the candidate isn't left in silence. The "wasn't finished"
      // listener is paused while it plays so Buddy's own voice can't be
      // mistaken for the candidate resuming; it restarts right after.
      let settled = false;
      let fillerTimer: number | null = null;
      const stopFiller = () => {
        if (fillerTimer !== null) window.clearTimeout(fillerTimer);
        fillerPlayback.current?.stop();
        fillerPlayback.current = null;
      };
      // Every track: a technical interview uses its own setting and the short
      // delay; the general and domain tracks fill only a noticeably slow reply.
      const fillerOn = techRef.current ? Boolean(techRef.current.fillerAck) : thinkingFiller.current.enabled;
      // Instant acknowledgement (local addition): when the answer clearly ended,
      // a neutral "Okay." plays at once instead of after a noticeably slow reply,
      // and the server is told so Buddy does not add a second acknowledgement.
      // Never after a trailing answer (the candidate may go on) or a timeout.
      // Only when the browser can say it: the flag makes Buddy drop its own one.
      const instantAck = !techRef.current && fillerOn && thinkingFiller.current.instant && !p.supersedes
        && typeof window !== 'undefined' && Boolean(window.speechSynthesis)
        && (p.result.endKind === 'complete' || p.result.endKind === 'micOnly');
      p = { ...p, instantAck };
      const fillerAfterMs = techRef.current ? FILLER_AFTER_MS
        : instantAck ? thinkingFiller.current.instantAfterMs : thinkingFiller.current.afterMs;
      if (fillerOn && !p.supersedes) {
        fillerTimer = window.setTimeout(() => {
          if (settled || resumed || unmounted.current) return;
          const hadCont = Boolean(contCapture.current);
          contCapture.current?.cancel();
          contCapture.current = null;
          const pool = p.instantAck ? INSTANT_FILLERS : FILLERS;
          const fillerText = pool[fillerIdx.current++ % pool.length];
          // In Buddy's recorded voice when one is active (falls back to the browser voice).
          const clip = !techRef.current ? thinkingFiller.current.clips?.[fillerText] : undefined;
          const filler = clip ? playTurn({ ttsAudioUrl: clip, contentText: fillerText }) : speakWithBrowser(fillerText);
          fillerPlayback.current = filler;
          void filler.done.then(() => {
            if (fillerPlayback.current !== filler) return;
            fillerPlayback.current = null;
            if (!settled && !resumed && hadCont && !unmounted.current) startCont();
          });
        }, fillerAfterMs);
      }

      let res: SubmitBuddyUtteranceResponse;
      let receivedAt = new Date();
      try {
        res = await send(p);
        receivedAt = new Date();
      } catch (e) {
        settled = true;
        stopFiller();
        contCapture.current?.cancel();
        contCapture.current = null;
        submitting.current = false;
        const attempt = p.unavailableRetries ?? 0;
        if (isInterviewerUnavailable(e) && attempt < UNAVAILABLE_RETRY_DELAYS_MS.length && !unmounted.current) {
          // A short outage (the model reloading, a tripped circuit breaker) should not end the
          // interview. Nothing was stored for this answer, so send it again after a pause.
          setPhase('thinking');
          setContinuingNote('Buddy is taking longer than usual. One moment, please.');
          await new Promise((resolve) => window.setTimeout(resolve, UNAVAILABLE_RETRY_DELAYS_MS[attempt]));
          if (unmounted.current) return;
          setContinuingNote(null);
          await submitPayload({ ...p, unavailableRetries: attempt + 1 });
          return;
        }
        handleApiError(e, p);
        return;
      }
      settled = true;
      stopFiller();
      submitting.current = false;
      if (unmounted.current) return;
      if (p.finishAfterSubmit) {
        finish();
        return;
      }

      if (resumed && contCapture.current) {
        // The candidate kept talking: discard this response's question and
        // re-submit the rest of the answer as a continuation.
        await contFinished;
        contDoneRef.current = null;
        resumedRef.current = false;
        const cont = contCapture.current;
        contCapture.current = null;
        if (!cont) return;
        const r2 = await cont.stop();
        setContinuingNote(null);
        // offline_plan 1.13: a cough, a keyboard or a chair is not "kept
        // talking". Only real speech (words heard, or over ~0.6 s of voice)
        // replaces Buddy's finished reply; otherwise the reply is played.
        const voicedFor = r2.speechStartedAt && r2.lastSpeechAt
          ? r2.lastSpeechAt.getTime() - r2.speechStartedAt.getTime() : 0;
        if (r2.transcript.trim() || voicedFor >= CONTINUATION_MIN_SPEECH_MS) {
          await submitPayload({
            result: r2,
            answeredTurn: p.answeredTurn,
            tts: {},
            supersedes: p.answeredTurn.turnId,
          });
          return;
        }
      }
      contCapture.current?.cancel();
      contCapture.current = null;
      contDoneRef.current = null;
      setContinuingNote(null);

      const heardMs = p.result.speechStartedAt && p.result.lastSpeechAt
        ? p.result.lastSpeechAt.getTime() - p.result.speechStartedAt.getTime() : 0;
      if (!p.typed && !p.result.transcript.trim() && !res.transcript?.trim() && heardMs >= UNRECOGNISED_AFTER_MS) {
        reportProblem('speech_not_recognised', `${Math.round(heardMs / 1000)} s of sound`, p.answeredTurn.turnId);
      }

      lastAnswered.current = { turn: p.answeredTurn, tts: p.tts };
      // Local speech: with the browser recognizer off there is no live
      // transcript, so show what the server's Whisper heard instead.
      if (!p.result.transcript && res.transcript && !resumed) {
        setHistory((h) => [...h, { role: 'you', text: (p.supersedes ? '… ' : '') + res.transcript }]);
      }
      if (!res.nextTurn) {
        if (res.completeAvailable === false) {
          // A hold, not the end: the candidate asked for a moment and this turn was silence. Buddy has
          // nothing new to say, so keep listening on the same turn until they speak.
          ttsTimes.current = {};
          startListening();
          return;
        }
        finish();
        return;
      }
      if (res.nextTurn.silent) {
        // Buddy Tech: nothing to say while the candidate codes — keep listening
        // on the same question.
        await Promise.all([refreshTech(), refreshWorkspace()]);
        startListening();
        return;
      }
      setCanContinuePrev(Boolean(continuationEnabled.current));
      replyTiming.current = {
        lastSpeechAt: p.result.lastSpeechAt,
        submittedAt: p.result.stoppedAt,
        receivedAt,
      };
      void presentTurn(res.nextTurn);
    },
    [finish, handleApiError, presentTurn, refreshTech, refreshWorkspace, send, startListening]
  );

  const submitAnswer = useCallback(async (finishAfterSubmit = false) => {
    const cap = capture.current;
    const t = currentTurn.current;
    if (!cap || !t || submitting.current) return;
    capture.current = null;
    if (finishAfterSubmit) {
      phaseRef.current = 'thinking';
      setPhase('thinking');
    }
    // Buddy answers about the saved code, so save what is on screen first.
    const [result] = await Promise.all([cap.stop(), codePanel.current?.flush()]);
    const target = supersedeTarget.current;
    supersedeTarget.current = null;
    if (!target) setCanContinuePrev(false);
    await submitPayload(
      target
        ? { result, answeredTurn: target.turn, tts: {}, supersedes: target.turn.turnId, finishAfterSubmit }
        : { result, answeredTurn: t, tts: { ...ttsTimes.current }, finishAfterSubmit }
    );
  }, [submitPayload]);
  submitAnswerRef.current = submitAnswer;

  // ── typed answers (local addition) ─────────────────────────────────────────
  // When speaking is not possible (no microphone, a noisy room, a speech
  // difficulty) the candidate can type an answer. It goes through the same
  // route and is scored by the same standard; the report notes typed answers.
  const [typing, setTyping] = useState(false);
  const [typedText, setTypedText] = useState('');
  const typingStartedAt = useRef<Date>(new Date());

  const startTyping = useCallback(() => {
    if (phase !== 'listening' || submitting.current) return;
    capture.current?.cancel();     // stop listening so speech cannot end the turn meanwhile
    capture.current = null;
    typingStartedAt.current = new Date();
    setTyping(true);
  }, [phase]);

  const stopTyping = useCallback(() => {
    setTyping(false);
    setTypedText('');
    if (phase === 'listening' && !submitting.current) startListening();
  }, [phase, startListening]);

  // Buddy started speaking (a time limit, a re-ask): close the box; the answer was not sent.
  useEffect(() => {
    if (phase !== 'listening' && phase !== 'thinking') setTyping(false);
  }, [phase]);

  const sendTyped = useCallback(async (message?: string) => {
    const t = currentTurn.current;
    const text = (message ?? typedText).trim();
    if (!t || !text || submitting.current) return;
    const now = new Date();
    setTyping(false);
    setTypedText('');
    supersedeTarget.current = null;
    setCanContinuePrev(false);
    await submitPayload({
      result: {
        blob: new Blob([]), mimeType: '', transcript: text.slice(0, 4000),
        startedAt: typingStartedAt.current, endedAt: now, speechStartedAt: null, lastSpeechAt: null,
        stoppedAt: now, endKind: 'manual', noiseFloor: 0,
      },
      answeredTurn: t,
      tts: { ...ttsTimes.current },
      typed: true,
    });
  }, [submitPayload, typedText]);

  // Stable, so the microphone level (many updates a second) does not redraw the editor.
  const markTyping = useCallback((at: number) => { lastTypingAt.current = at; }, []);

  /** Blueprint coding: "I'm finished". Words said after the last keystroke are the answer itself. */
  const finishCode = useCallback(() => {
    const cap = capture.current;
    if (phase !== 'listening' || !cap || submitting.current) return;
    if ((cap.lastSpeechAtMs ?? 0) > lastTypingAt.current + KEYBOARD_NOISE_MS) {
      void submitAnswer();
      return;
    }
    const said = cap.transcript;
    cap.cancel();
    capture.current = null;
    typingStartedAt.current = new Date();
    void sendTyped(`${said} I have finished my code.`);
  }, [phase, sendTyped, submitAnswer]);

  const typedPanel = typing ? (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Input.TextArea autoFocus rows={4} maxLength={4000} showCount value={typedText}
        onChange={(e) => setTypedText(e.target.value)} placeholder="Type your answer here"
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void sendTyped(); }} />
      <Space wrap>
        <Button type="primary" icon={<CheckOutlined />} disabled={!typedText.trim()} onClick={() => void sendTyped()}>
          Send answer
        </Button>
        <Button onClick={stopTyping}>Speak instead</Button>
        <Text type="secondary" style={{ fontSize: 12 }}>Ctrl+Enter sends. Typed answers are scored the same way.</Text>
      </Space>
    </Space>
  ) : null;

  /** Manual "I wasn't finished" — re-open the previous answer. */
  const continuePrevious = useCallback(() => {
    const prev = lastAnswered.current;
    if (!prev || submitting.current) return;
    playback.current?.stop();
    playback.current = null;
    capture.current?.cancel();
    capture.current = null;
    setCanContinuePrev(false);
    setContinuingNote('Continue your previous answer — the last question will be replaced.');
    setTurn(prev.turn);
    currentTurn.current = prev.turn;
    startListening(prev);
  }, [startListening]);

  const replayQuestion = useCallback(() => {
    const t = currentTurn.current;
    if (!t || phase !== 'listening' || supersedeTarget.current) return;
    capture.current?.cancel();
    capture.current = null;
    setHistory((h) => h.slice(0, -1));
    void presentTurn(t);
  }, [phase, presentTurn]);

  const retry = useCallback(async () => {
    if (micLost.current) {
      try {
        const fresh = await navigator.mediaDevices.getUserMedia({ audio: true });
        micStream.current = new MediaStream(fresh.getAudioTracks());
        micLost.current = false;
        setMicGen((g) => g + 1);
        setError(null);
      } catch (e) {
        setError(`The microphone is still not available: ${errorMessage(e)}. Plug it in or allow access, then press Retry.`);
        return;
      }
    }
    const p = retryPayload.current;
    retryPayload.current = null;
    if (p) {
      setHistory((h) => (p.result.transcript ? h.slice(0, -1) : h));
      void submitPayload(p);
    } else if (currentTurn.current) {
      startListening();
    }
  }, [startListening, submitPayload]);

  useEffect(() => {
    const tracks = micStream.current.getAudioTracks();
    const onEnded = () => {
      if (unmounted.current || micLost.current) return;
      micLost.current = true;
      // The first microphone is watched by the integrity hooks; a replacement is not.
      if (micGen > 0) reportProblem('mic_lost', undefined, `${currentTurn.current?.turnId}:${micGen}`);
      capture.current?.cancel();
      capture.current = null;
      setError('Your microphone was disconnected. Reconnect it (or allow access again), then press Retry to carry on from the current question.');
      setPhase('error');
    };
    tracks.forEach((t) => t.addEventListener('ended', onEnded));
    return () => tracks.forEach((t) => t.removeEventListener('ended', onEnded));
  }, [micGen]);

  /** A turn the server produced without an answer (policy tick / hint button). */
  const interjectTurn = useCallback(
    (t: BuddyTurn) => {
      if (submitting.current || unmounted.current) return;
      capture.current?.cancel();
      capture.current = null;
      void presentTurn(t);
    },
    [presentTurn]
  );

  const askHint = useCallback(async () => {
    if (submitting.current || phaseRef.current === 'speaking') return;
    setHintBusy(true);
    try {
      const r = await techApi.hint(sessionId);
      techRef.current = r.state;
      setTech(r.state);
      if (r.turn) interjectTurn(r.turn);
    } catch (e) {
      handleApiError(e, null);
    } finally {
      setHintBusy(false);
    }
  }, [handleApiError, interjectTurn, sessionId]);

  const finishProblem = useCallback(async () => {
    if (submitting.current || phaseRef.current === 'speaking') return;
    setDoneBusy(true);
    try {
      const r = await techApi.done(sessionId);
      techRef.current = r.state;
      setTech(r.state);
      if (r.turn) interjectTurn(r.turn);
    } catch (e) {
      handleApiError(e, null);
    } finally {
      setDoneBusy(false);
    }
  }, [handleApiError, interjectTurn, sessionId]);

  // Buddy Tech code loop.
  useEffect(() => {
    if (!tech || tech.done) return;
    // One tick in flight at a time: a slow reply must not let the next tick start
    // behind it (the two answers could arrive out of order and the older one win),
    // and a reply that lands after this loop was torn down is dropped.
    let inFlight = false;
    let stale = false;
    const id = window.setInterval(async () => {
      if (inFlight || phaseRef.current !== 'listening' || submitting.current || supersedeTarget.current) return;
      const cap = capture.current;
      const now = Date.now();
      inFlight = true;
      try {
        const r = await techApi.tick(sessionId, {
          typing: now - lastTypingAt.current < TECH_TICK_MS,
          speaking: Boolean(cap?.hasSpeech),
          alanSpeaking: false,
          lastTypingAt: lastTypingAt.current || undefined,
          lastSpeechAt: cap?.lastSpeechAtMs ?? undefined,
        });
        if (unmounted.current || stale) return;
        techRef.current = r.state;
        setTech(r.state);
        if (r.turn && phaseRef.current === 'listening' && !capture.current?.hasSpeech) interjectTurn(r.turn);
      } catch {
        /* transient — next tick retries */
      } finally {
        inFlight = false;
      }
    }, TECH_TICK_MS);
    return () => {
      stale = true;
      window.clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [Boolean(tech), tech?.done, sessionId]);

  // ── boot ────────────────────────────────────────────────────────────────

  useEffect(() => {
    unmounted.current = false;
    (async () => {
      // realtime_token: turn-detection thresholds + continuation switch (and
      // marks "room entered" server-side).
      try {
        const tok = await api.realtimeToken(sessionId);
        if (tok?.turnDetection) {
          td.current = { ...DEFAULT_TURN_DETECTION, ...tok.turnDetection };
          setTdCfg(td.current);
        }
        if (tok?.continuation) continuationEnabled.current = Boolean(tok.continuation.enabled);
        // Local-only speech: the server says whether the browser's own
        // recognizer (an online service in Chrome) may be used at all.
        if (typeof tok?.browserRecognition === 'boolean') browserRecognition.current = tok.browserRecognition;
        if (tok?.thinkingFiller) {
          thinkingFiller.current = {
            enabled: Boolean(tok.thinkingFiller.enabled),
            afterMs: Number(tok.thinkingFiller.afterMs) || CONVERSATION_FILLER_AFTER_MS,
            instant: Boolean(tok.thinkingFiller.instant),
            instantAfterMs: Number(tok.thinkingFiller.instantAfterMs) || 150,
            clips: tok.thinkingFiller.clips,
          };
        }
        earlyTranscript.current = Boolean(tok?.endpointing?.earlyTranscript);
        if (tok?.endpointing?.adaptive) {
          adaptiveEnd.current = {
            completeQuietMs: Number(tok.endpointing.completeQuietMs) || DEFAULT_ADAPTIVE_END.completeQuietMs,
            trailingQuietMs: Number(tok.endpointing.trailingQuietMs) || DEFAULT_ADAPTIVE_END.trailingQuietMs,
            micOnlyQuietMs: Number(tok.endpointing.micOnlyQuietMs) || DEFAULT_ADAPTIVE_END.micOnlyQuietMs,
            transcribedQuietMs: Number(tok.endpointing.transcribedQuietMs) || DEFAULT_ADAPTIVE_END.transcribedQuietMs,
          };
        }
      } catch {
        /* keep defaults */
      }
      // offline_plan 5.4: a 4xx means "not a technical interview"; anything else
      // (network blip, 5xx, server busy) is retried, or a coding interview
      // would run with no editor at all.
      if (!practice) for (let attempt = 0; attempt < 4; attempt += 1) {
        try {
          const st = await techApi.state(sessionId);
          techRef.current = st;
          setTech(st);
          break;
        } catch (e) {
          const status = e instanceof ApiError ? e.status : 0;
          if (status >= 400 && status < 500) break;
          if (attempt === 3) {
            setError('Could not load the code editor. Check the connection and reload the page.');
            setPhase('error');
            return;
          }
          await new Promise((r) => window.setTimeout(r, 500 * 2 ** attempt));
        }
      }
      if (firstTurn) {
        void presentTurn(firstTurn);
        return;
      }
      // Resume: recover the latest interviewer prompt.
      try {
        const cur = await api.currentTurn(sessionId);
        if (cur.awaiting === 'interview_complete') {
          finish();
          return;
        }
        if (!cur.turnId) {
          setError('Could not find the current question for this interview.');
          setPhase('error');
          return;
        }
        void presentTurn({
          turnId: cur.turnId,
          sequenceNum: cur.sequenceNum ?? 0,
          role: 'interviewer',
          promptId: null,
          contentText: cur.contentText,
          ttsAudioUrl: cur.ttsAudioUrl,
          ttsAudioStream: cur.ttsAudioStream,
          ttsGeneratedMs: null,
          awaiting: cur.awaiting,
        });
      } catch (e) {
        handleApiError(e, null);
      }
    })();
    return () => {
      unmounted.current = true;
      stopAll();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── UI ──────────────────────────────────────────────────────────────────

  const practiceRemaining = practice ? practice.endsAt - performance.now() : null;
  const elapsed = practice && practiceRemaining !== null
    ? Math.max(0, practice.durationMinutes * 60_000 - practiceRemaining)
    : now - startedAt;
  const remaining = practice ? practiceRemaining : tech
    ? Math.max(0, tech.interviewMinutesLeft * 60_000)
    : durationSec
      ? durationSec * 1000 - elapsed
      : null;
  const techEditor = Boolean(tech?.current.editor && tech.current.problem);
  const [leaveOpen, setLeaveOpen] = useState(false);

  const statusTag =
    phase === 'speaking' ? (
      <Tag color="blue" icon={<SoundOutlined />}>
        Buddy is speaking
      </Tag>
    ) : phase === 'listening' ? (
      <Tag color="green">Listening…</Tag>
    ) : phase === 'thinking' ? (
      <Tag color="purple">Buddy is thinking…</Tag>
    ) : phase === 'loading' ? (
      <Tag>Connecting…</Tag>
    ) : phase === 'error' ? (
      <Tag color="red">Problem</Tag>
    ) : (
      <Tag color="green">Done</Tag>
    );

  return (
    <div style={{ maxWidth: 1280, margin: '0 auto', padding: 16 }}>
      <Space style={{ justifyContent: 'space-between', width: '100%', marginBottom: 12 }} wrap>
        <Space>
          <div className="buddy-brand-mark">B</div>
          <Title level={5} style={{ margin: 0 }}>
            {practice ? 'Mock Interview with Buddy' : 'Interview with Buddy'}
          </Title>
          {practice && <Tag>{practice.topic}</Tag>}
          {statusTag}
        </Space>
        <Space wrap>
          <Text type="secondary">Elapsed {formatDuration(elapsed)}</Text>
          {remaining !== null && (
            <Tag color={remaining < 60_000 ? 'red' : 'default'}>
              {remaining > 0 ? `${formatDuration(remaining)} left` : 'time is up'}
            </Tag>
          )}
          {!practice && !fullscreen && (
            <Button
              size="small"
              icon={<ExpandOutlined />}
              onClick={() => document.documentElement.requestFullscreen?.().catch(() => undefined)}
            >
              Fullscreen
            </Button>
          )}
          {practice ? (
            <Button size="small" disabled={phase === 'thinking' || phase === 'done'}
              onClick={() => setLeaveOpen(true)}>
              Finish practice
            </Button>
          ) : (
            <Button size="small" danger icon={<LogoutOutlined />} onClick={() => setLeaveOpen(true)}>
              Leave
            </Button>
          )}
        </Space>
      </Space>
      {/* Practice has no fullscreen requirement (and no button to enter it). */}
      {!practice && !fullscreen && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="Please stay in fullscreen for the whole interview — exiting is recorded."
        />
      )}
      {proctorNote && <Alert type="info" showIcon style={{ marginBottom: 12 }} message={proctorNote} />}
      {tracker.status === 'unavailable' && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="Face check unavailable — please keep your face visible to the camera. This has been recorded."
        />
      )}
      {tech && (
        <Space wrap style={{ marginBottom: 12 }}>
          <Tag color="geekblue">{tech.current.type.replace('_', ' ')}</Tag>
          <Tag>{tech.current.phase}</Tag>
          {tech.current.minutesLeft > 0 && tech.current.type !== 'intro' && (
            <Tag color={tech.current.minutesLeft < 3 ? 'red' : 'default'}>
              {formatDuration(tech.current.minutesLeft * 60_000)} left in this section
            </Tag>
          )}
          {tech.current.quiet && <Text type="secondary">Buddy stays quiet while you code — just talk when you want to.</Text>}
        </Space>
      )}
      {techEditor && tech ? (
        <Row gutter={[16, 16]}>
          <Col xs={24} lg={9}>
            <Card size="small">
              <Space direction="vertical" style={{ width: '100%' }}>
                <Space>
                  <div
                    className={`buddy-orb small ${phase === 'speaking' ? 'speaking' : phase === 'thinking' ? 'thinking' : ''}`}
                  />
                  <Text strong>Buddy</Text>
                </Space>
                <div className="buddy-question" style={{ fontSize: 15 }}>
                  {phase === 'loading' ? 'Connecting to Buddy…' : turn?.contentText ?? ''}
                </div>
                {phase === 'error' && (
                  <Alert type="error" showIcon message="Something went wrong" description={error}
                    action={<Button size="small" icon={<RedoOutlined />} onClick={retry}>Retry</Button>} />
                )}
                <Space wrap>
                  {phase === 'listening' && !typing && !tech.current.quiet && (
                    <Button type="primary" size="small" icon={<CheckOutlined />}
                      onClick={() => {
                        if (resumedRef.current && contDoneRef.current) contDoneRef.current();
                        else void submitAnswer();
                      }}>
                      Done answering
                    </Button>
                  )}
                  {phase === 'speaking' && <Button size="small" onClick={() => playback.current?.stop()}>Skip</Button>}
                  {phase === 'listening' && !supersedeTarget.current && (
                    <Button size="small" icon={<RedoOutlined />} onClick={replayQuestion}>Repeat</Button>
                  )}
                  {phase === 'listening' && !typing && !supersedeTarget.current && (
                    <Button size="small" icon={<EditOutlined />} onClick={startTyping}>Type instead</Button>
                  )}
                </Space>
                {typedPanel}
                <div style={{ minHeight: 24 }}>
                  <span>{finalText} </span>
                  <span className="buddy-transcript-interim">{interim}</span>
                </div>
                <Progress percent={Math.round(level * 100)} showInfo={false} size="small" strokeColor={level > 0.08 ? '#52c41a' : undefined} />
              </Space>
            </Card>
            <div style={{ marginTop: 16 }}>
              <TechProblemPanel state={tech} />
            </div>
            <Card size="small" title="You" style={{ marginTop: 16 }}>
              <video ref={videoRef} autoPlay muted playsInline className="buddy-video" />
            </Card>
          </Col>
          <Col xs={24} lg={15}>
            <TechEditor
              sessionId={sessionId}
              state={tech}
              disabled={phase === 'done'}
              onTyping={(at) => (lastTypingAt.current = at)}
              onHint={askHint}
              hintBusy={hintBusy}
              onDone={['approach', 'code', 'test'].includes(tech.current.phase) ? finishProblem : undefined}
              doneBusy={doneBusy}
              hintDisabled={phase !== 'listening'}
            />
            <Card size="small" title="Conversation" style={{ marginTop: 16 }}>
              <div style={{ maxHeight: 220, overflow: 'auto' }}>
                {history.map((m, i) => (
                  <div key={i} style={{ marginBottom: 6 }}>
                    <Tag color={m.role === 'buddy' ? 'blue' : 'green'}>{m.role === 'buddy' ? 'Buddy' : 'You'}</Tag>
                    <Text>{m.text}</Text>
                  </div>
                ))}
              </div>
            </Card>
          </Col>
        </Row>
      ) : (
      <Row gutter={[16, 16]}>
        <Col xs={24} lg={workspace ? 9 : 15}>
          {tech?.current.problem && (
            <div style={{ marginBottom: 16 }}>
              <TechProblemPanel state={tech} />
            </div>
          )}
          <Card style={{ minHeight: workspace ? undefined : 360 }}>
            <Space direction="vertical" size="large" style={{ width: '100%' }}>
              <div
                className={`buddy-orb ${phase === 'speaking' ? 'speaking' : phase === 'thinking' ? 'thinking' : ''}`}
              />
              <div className="buddy-question" style={{ textAlign: 'center', minHeight: 64 }}>
                {phase === 'loading' ? 'Connecting to Buddy…' : turn?.contentText ?? ''}
              </div>
              {workspace && <Text type="secondary">Buddy stays quiet while you code. Talk when you want to.</Text>}
              {turn?.isWait && <Text type="secondary">Take your time — Buddy is waiting for you.</Text>}
              {phase === 'thinking' && (
                <Text type="secondary" style={{ textAlign: 'center', display: 'block' }}>
                  Buddy is thinking…
                </Text>
              )}
              {continuingNote && <Alert type="info" showIcon message={continuingNote} />}
              {phase === 'error' && (
                <Alert
                  type="error"
                  showIcon
                  message="Something went wrong"
                  description={error}
                  action={
                    <Button size="small" icon={<RedoOutlined />} onClick={retry}>
                      Retry
                    </Button>
                  }
                />
              )}
              <Space wrap style={{ justifyContent: 'center', width: '100%' }}>
                {phase === 'listening' && !typing && (
                  <Button
                    type="primary"
                    size="large"
                    icon={<CheckOutlined />}
                    onClick={() => {
                      if (resumedRef.current && contDoneRef.current) contDoneRef.current();
                      else void submitAnswer();
                    }}
                  >
                    Done answering
                  </Button>
                )}
                {phase === 'speaking' && (
                  <Button
                    onClick={() => {
                      playback.current?.stop();
                    }}
                  >
                    Skip to answer
                  </Button>
                )}
                {phase === 'listening' && !supersedeTarget.current && (
                  <Button icon={<RedoOutlined />} onClick={replayQuestion}>
                    Repeat question
                  </Button>
                )}
                {!practice && phase === 'listening' && !typing && !supersedeTarget.current && (
                  <Tooltip title="Can't speak right now? Type your answer instead.">
                    <Button icon={<EditOutlined />} onClick={startTyping}>
                      Type instead
                    </Button>
                  </Tooltip>
                )}
                {canContinuePrev && (phase === 'speaking' || phase === 'listening') && !supersedeTarget.current && (
                  <Tooltip title="Resume your previous answer — Buddy will discard this question and consider your full answer.">
                    <Button icon={<UndoOutlined />} onClick={continuePrevious}>
                      I wasn&apos;t finished
                    </Button>
                  </Tooltip>
                )}
              </Space>
              {typedPanel}
            </Space>
          </Card>
          <Card size="small" title="Live transcript" style={{ marginTop: 16 }}>
            <div style={{ minHeight: 48 }}>
              {phase === 'listening' || finalText || interim ? (
                <>
                  <span>{finalText} </span>
                  <span className="buddy-transcript-interim">{interim}</span>
                  {!finalText && !interim && <Text type="secondary">Start speaking when you are ready…</Text>}
                </>
              ) : (
                <Text type="secondary">Your answer will appear here as you speak.</Text>
              )}
            </div>
            <Progress
              percent={Math.round(level * 100)}
              showInfo={false}
              size="small"
              strokeColor={level > 0.08 ? '#52c41a' : undefined}
            />
            <Text type="secondary" style={{ fontSize: 11 }}>
              End of turn after ~{(Math.max(1200, tdCfg.endTimeoutMs * tdCfg.eagerEndThreshold) / 1000).toFixed(1)}s
              of silence (max {(tdCfg.endTimeoutMs / 1000).toFixed(1)}s) · profile {tdCfg.profile ?? '—'}
            </Text>
          </Card>
        </Col>
        <Col xs={24} lg={workspace ? 15 : 9}>
          {workspace && (
            <CodePanel key={workspace.problem.id} ref={codePanel} sessionId={sessionId} workspace={workspace}
              disabled={phase === 'done'} onTyping={markTyping} onDone={finishCode}
              doneDisabled={phase !== 'listening'} />
          )}
          {!practice && (
            <Card size="small" title="You">
              <video ref={videoRef} autoPlay muted playsInline className="buddy-video" />
            </Card>
          )}
          <Card size="small" title="Conversation" style={{ marginTop: 16 }}>
            <div style={{ maxHeight: 340, overflow: 'auto' }}>
              {history.length === 0 ? (
                <Text type="secondary">—</Text>
              ) : (
                history.map((m, i) => (
                  <div key={i} style={{ marginBottom: 8 }}>
                    <Tag color={m.role === 'buddy' ? 'blue' : 'green'}>{m.role === 'buddy' ? 'Buddy' : 'You'}</Tag>
                    <Text>{m.text}</Text>
                  </div>
                ))
              )}
            </div>
          </Card>
        </Col>
      </Row>
      )}
      <Modal
        open={leaveOpen}
        title={practice ? 'Finish this practice interview?' : 'Leave the interview?'}
        okText={practice ? 'Get feedback' : 'Leave interview'}
        okButtonProps={{ danger: !practice }}
        onCancel={() => setLeaveOpen(false)}
        onOk={() => {
          setLeaveOpen(false);
          if (practice) {
            if (phaseRef.current === 'thinking') return;
            if (capture.current?.hasSpeech || capture.current?.transcript) void submitAnswer(true);
            else finish();
          }
          else {
            stopAll();
            cbs.current.onLeave();
          }
        }}
      >
        {practice
          ? 'Buddy will save any answer in progress, then prepare your feedback.'
          : 'If you leave now the interview ends and cannot be resumed.'}
      </Modal>
    </div>
  );
};
