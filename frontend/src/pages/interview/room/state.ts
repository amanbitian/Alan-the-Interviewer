/** Everything the room remembers. One object, handed to the listening, speaking and screen parts. */
import { useRef, useState } from 'react';
import { api, ApiError } from '@/api/client';
import type { BuddyTurn } from '@/api/types';
import { AnswerCapture, DEFAULT_TURN_DETECTION, type TurnDetectionConfig } from '@/lib/answerCapture';
import type { PlaybackHandle } from '@/lib/tts';
import { createProblemReporter } from '@/lib/problemReporter';
import type { AdaptiveEndConfig } from '@/lib/endOfTurn';
import { pickAudioMimeType } from '@/lib/media';
import type { TechState } from '@/api/tech';
import type { CodeWorkspace } from '@/api/blueprint';
import { useFeature } from '@/lib/features';
import { useFaceTrackerStatus } from '@/lib/faceTracker';
import type { CodePanelHandle } from '@/pages/blueprint/CodePanel';
import type { AlreadyListening } from './listening';
import { CONVERSATION_FILLER_AFTER_MS, interruptingOffBefore, type PendingSubmit, type Phase, type RoomProps } from './shared';

export function useRoomState(props: RoomProps) {
  const { sessionId, earlierTurns, cameraStream, elapsedSec = 0, onComplete, onLeave, onUnavailable, onEnded } = props;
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
  const submitAnswerRef = useRef<(finishAfterSubmit?: boolean, cutIn?: boolean) => Promise<void>>(async () => undefined);
  const contDoneRef = useRef<(() => void) | null>(null);
  // Local addition: microphone and voice failures, reported for the reviewer.
  const [reportProblem] = useState(() =>
    createProblemReporter((r) => api.technicalProblem(sessionId, r), {
      // Refused for good (an ended session, an older server): do not keep trying.
      worthRetrying: (e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500),
    }));
  const resumedRef = useRef(false);

  // Interrupting (interrupting.ts): only in practice interviews, and only while its switch is on.
  const canInterrupt = Boolean(useFeature('interrupting') && props.practice);
  const interruptOn = useRef(false);
  interruptOn.current = canInterrupt;
  /** It triggered falsely too often and turned itself off for this interview. */
  const [interruptOff, setInterruptOff] = useState(() => interruptingOffBefore(sessionId));
  const interruptOffRef = useRef(interruptOff);
  const falseTriggers = useRef(0);
  /** Buddy, stopped in the middle of a turn, until it is clear that the person really wanted to speak. */
  const pausedTalk = useRef<PlaybackHandle | null>(null);
  /** The recording that runs while Buddy talks. */
  const watching = useRef<{ cap: AnswerCapture; wantsToSpeak: () => boolean; heard: () => string } | null>(null);
  /** What was heard of the open turn; null when all of it was. */
  const heardOfTurn = useRef<string | null>(null);
  const roomNoise = useRef<number | undefined>(undefined);
  const startListeningRef = useRef<(supersedes?: undefined, already?: AlreadyListening) => void>(() => undefined);
  /** Section of the open question of a full interview (long answers). */
  const sectionRef = useRef<string | null>(null);
  const cutInDone = useRef(false);

  return {
    ...props,
    phase, setPhase, turn, setTurn, finalText, setFinalText,
    interim, setInterim, level, setLevel, error, setError,
    continuingNote, setContinuingNote, history, setHistory, startedAt, now,
    setNow, fullscreen, setFullscreen, canContinuePrev, setCanContinuePrev, tdCfg,
    setTdCfg, tech, setTech, workspace, setWorkspace, workspaceRef,
    codePanel, hintBusy, setHintBusy, doneBusy, setDoneBusy, tracker,
    td, continuationEnabled, mimeType, playback, fillerPlayback, capture,
    contCapture, currentTurn, ttsTimes, lastAnswered, supersedeTarget, submitting,
    retryPayload, unmounted, replyTiming, techRef, phaseRef, lastTypingAt,
    fillerIdx, browserRecognition, thinkingFiller, adaptiveEnd, earlyTranscript, micStream,
    micLost, micGen, setMicGen, cbs,
    canInterrupt, interruptOn, interruptOff, setInterruptOff, interruptOffRef, falseTriggers,
    pausedTalk, watching, heardOfTurn, roomNoise, startListeningRef, sectionRef, cutInDone,
    submitAnswerRef, contDoneRef,
    reportProblem, resumedRef,
  };
}

export type Room = ReturnType<typeof useRoomState>;
