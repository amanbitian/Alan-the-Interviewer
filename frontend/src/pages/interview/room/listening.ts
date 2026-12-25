/** Listening: one capture per answer, with the end-of-turn rule that fits the moment. */
import { useCallback } from 'react';
import { api } from '@/api/client';
import type { BuddyTurn } from '@/api/types';
import { AnswerCapture } from '@/lib/answerCapture';
import { afterInterruption } from '@/lib/endOfTurn';
import { isTalkSection, shouldCutIn } from '@/lib/longAnswer';
import { blobToDataUrl } from '@/lib/media';
import { CODING_PAUSE_MS, KEYBOARD_NOISE_MS, NO_SPEECH_TIMEOUT_MS, WAIT_NO_SPEECH_TIMEOUT_MS } from './shared';
import type { Room } from './state';

/** A recording that began while Buddy was still talking, and what was recognised so far. */
export interface AlreadyListening {
  cap: AnswerCapture;
  heard: string;
}

export function useListening(room: Room) {
  const {
    sessionId, setPhase, setFinalText, setInterim, setLevel, workspaceRef, td, continuationEnabled, mimeType, capture,
    currentTurn, supersedeTarget, unmounted, techRef, lastTypingAt, browserRecognition, adaptiveEnd, earlyTranscript,
    micStream, submitAnswerRef, reportProblem,
    practice, watching, startListeningRef, sectionRef, cutInDone, roomNoise,
  } = room;

  /** `meanwhile`: Buddy is still talking (interrupting.ts). The recording is not the answer until it is `capture`. */
  const makeCapture = useCallback(
    (
      supersedes?: { turn: BuddyTurn; tts: { startedAt?: Date; endedAt?: Date } },
      meanwhile?: { onHeard: (text: string) => void; onEnd: () => void },
    ) => {
      // Coding / testing: silence is thinking, not a missing answer.
      const quiet = Boolean(techRef.current?.current.quiet || workspaceRef.current);
      const notYet = () => Boolean(meanwhile) && capture.current !== cap;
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
            meanwhile?.onHeard(`${f} ${i}`.trim());
            if (notYet()) return;
            setFinalText(f);
            setInterim(i);
          },
          onLevel: (level) => (notYet() ? undefined : setLevel(level)),
          onAutoEnd: () => (meanwhile ? meanwhile.onEnd() : workspaceRef.current ? endWhenNotTyping() : void submitAnswerRef.current()),
          onNoSpeech: () => void submitAnswerRef.current(),
          onProblem: (kind, detail) => {
            if (notYet()) return;     // reported when it is their turn to speak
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
          adaptiveEnd: quiet ? null : meanwhile ? afterInterruption(adaptiveEnd.current) : adaptiveEnd.current,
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
          ...(meanwhile ? { onlyListen: notYet, knownNoiseFloor: roomNoise.current } : {}),
        }
      );
      return cap;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  /** After about two and a half minutes of a spoken answer Buddy cuts in, once in an interview (lib/longAnswer.ts). */
  const watchLength = useCallback((cap: AnswerCapture) => {
    if (!practice || cutInDone.current) return;
    const timer = window.setInterval(() => {
      if (capture.current !== cap || unmounted.current) {
        window.clearInterval(timer);
        return;
      }
      const talk = isTalkSection({ kind: practice.kind, section: sectionRef.current,
        design: Boolean(practice.designQuestionId), coding: Boolean(techRef.current || workspaceRef.current) });
      const { ms, quietMs } = cap.talking;
      if (!shouldCutIn({ talk, alreadyDone: cutInDone.current, talkedMs: ms, quietMs })) return;
      cutInDone.current = true;
      window.clearInterval(timer);
      void submitAnswerRef.current(false, true);
    }, 100);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startListening = useCallback(
    (supersedes?: { turn: BuddyTurn; tts: { startedAt?: Date; endedAt?: Date } }, already?: AlreadyListening) => {
      if (unmounted.current) return;
      if (!already) watching.current?.cap.cancel();
      watching.current = null;
      supersedeTarget.current = supersedes ?? null;
      setFinalText(already?.heard ?? '');
      setInterim('');
      setPhase('listening');
      const cap = already?.cap ?? makeCapture(supersedes);
      capture.current = cap;
      if (!already) cap.start();
      if (!supersedes) watchLength(cap);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );
  startListeningRef.current = startListening;

  return { startListening, makeCapture };
}

export type StartListening = ReturnType<typeof useListening>['startListening'];
export type MakeCapture = ReturnType<typeof useListening>['makeCapture'];
