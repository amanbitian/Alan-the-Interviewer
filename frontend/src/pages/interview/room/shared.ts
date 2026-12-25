/** What the parts of the interview room share: its phases, waiting times and small checks. */
import type { RefObject } from 'react';
import { ApiError } from '@/api/client';
import type { BuddyTurn } from '@/api/types';
import type { CaptureResult } from '@/lib/answerCapture';

export type Phase = 'loading' | 'speaking' | 'listening' | 'thinking' | 'error' | 'done';

export const NO_SPEECH_TIMEOUT_MS = 90_000;
// This much sound with no words recognised is a failure, not a cough or a chair.
export const UNRECOGNISED_AFTER_MS = 2_000;
// After the candidate asked for a moment ("give me a second") Buddy waits: the silence check-in is
// spaced out, and a silent stretch never ends the interview (see the hold branch in submitPayload).
export const WAIT_NO_SPEECH_TIMEOUT_MS = 300_000;
// When the evaluator is unavailable the server stores nothing for that answer, so the same answer
// can be sent again. Two more tries before the interview is stopped: a short one for a blip, and one
// past the LLM client's 30-second circuit-breaker window.
export const UNAVAILABLE_RETRY_DELAYS_MS = [5_000, 30_000];
/** Shortest voice that counts as the candidate continuing their answer. */
export const CONTINUATION_MIN_SPEECH_MS = 600;
export const TECH_TICK_MS = 5_000;
// Blueprint coding: someone who spoke and then went on typing is not waiting for a
// reply. Their answer ends only after this long without a keystroke.
export const CODING_PAUSE_MS = 15_000;
/** A sound this soon after a keystroke may be the keyboard itself, not speech. */
export const KEYBOARD_NOISE_MS = 1_500;
// Buddy Tech: a reply slower than this gets a short neutral filler first.
export const FILLER_AFTER_MS = 900;
// General and domain tracks: their replies always need a model call, so only a
// noticeably slow one gets the filler.
export const CONVERSATION_FILLER_AFTER_MS = 1800;
export const FILLERS = ['Okay.', 'Mm-hm.', 'Right.'];
// A reply that is still missing after this long gets one honest line, so a slow model never means silence.
export const HOLDING_AFTER_MS = 2500;
export const HOLDING_LINE = 'Let me think about that for a second.';
// Said before Buddy has judged the answer, so never anything that sounds like
// agreement ("Right."): only a neutral backchannel.
export const INSTANT_FILLERS = ['Mm-hm.', 'Okay.'];

export function isInterviewerUnavailable(e: unknown): boolean {
  return (
    e instanceof ApiError &&
    (e.status === 503 ||
      e.code === 'alan_interviewer_unavailable' ||
      /technical issue on our side/i.test(e.message))
  );
}

export function isSessionNotInProgress(e: unknown): boolean {
  return e instanceof ApiError && e.status === 422 && /Cannot submit a turn while session is/i.test(e.message);
}

export interface PendingSubmit {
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
  /** Buddy cut in on a long answer: its line plays at once, and nothing is recorded meanwhile. */
  cutIn?: boolean;
  /** The part of Buddy's turn that was heard, when it was cut short. */
  heard?: string | null;
}

export interface RoomProps {
  sessionId: string;
  firstTurn: BuddyTurn | null;
  /** The conversation before `firstTurn`, when coming back to a session. */
  earlierTurns?: { role: 'buddy' | 'you'; text: string }[];
  cameraStream: MediaStream;
  videoRef: RefObject<HTMLVideoElement>;
  durationSec?: number;
  /** Interview time already used (returning after a disconnect). */
  elapsedSec?: number;
  practice?: { topic: string; endsAt: number; durationMinutes: number; kind?: string;
    lessons?: { label: string; path: string }[] };
  proctorNote?: string | null;
  onComplete: () => void;
  onLeave: () => void;
  onUnavailable: () => void;
  onEnded: (reason: string) => void;
}

/** Interrupting turned itself off in this interview; remembered in the tab, so a reload does not try again. */
export const interruptingOffKey = (sessionId: string) => `buddy-no-interrupting:${sessionId}`;
export function interruptingOffBefore(sessionId: string): boolean {
  try {
    return window.sessionStorage.getItem(interruptingOffKey(sessionId)) === '1';
  } catch {
    return false;
  }
}
