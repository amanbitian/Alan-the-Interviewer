/** Sending an answer, what is heard while Buddy thinks, and what happens with the reply. */
import { useCallback } from 'react';
import { api } from '@/api/client';
import type { SubmitBuddyUtteranceResponse } from '@/api/types';
import { AnswerCapture } from '@/lib/answerCapture';
import { CUT_IN_LINE } from '@/lib/longAnswer';
import { blobToDataUrl } from '@/lib/media';
import { playTurn, speakWithBrowser } from '@/lib/tts';
import type { StartListening } from './listening';
import {
  CONTINUATION_MIN_SPEECH_MS, FILLER_AFTER_MS, FILLERS, HOLDING_AFTER_MS, HOLDING_LINE, INSTANT_FILLERS,
  isInterviewerUnavailable, type PendingSubmit, UNAVAILABLE_RETRY_DELAYS_MS, UNRECOGNISED_AFTER_MS,
} from './shared';
import type { PresentTurn } from './speaking';
import type { Room } from './state';

export function useAnswering(
  room: Room,
  { finish, handleApiError, presentTurn, refreshTech, refreshWorkspace, startListening }: {
    finish: () => void;
    handleApiError: (e: unknown, payload: PendingSubmit | null) => void;
    presentTurn: PresentTurn;
    refreshTech: () => Promise<void>;
    refreshWorkspace: () => Promise<void>;
    startListening: StartListening;
  },
) {
  const {
    sessionId, setPhase, setFinalText, setInterim, setLevel, setError, setContinuingNote, setHistory,
    setCanContinuePrev, codePanel, td, continuationEnabled, mimeType, fillerPlayback, capture, contCapture,
    currentTurn, ttsTimes, lastAnswered, supersedeTarget, submitting, unmounted, replyTiming, techRef, phaseRef,
    fillerIdx, browserRecognition, thinkingFiller, micStream, submitAnswerRef, contDoneRef, reportProblem, resumedRef,
    pausedTalk, heardOfTurn, roomNoise,
  } = room;

  const send = useCallback(
    async (p: PendingSubmit): Promise<SubmitBuddyUtteranceResponse> => {
      const { result, tts, supersedes } = p;
      // The question this answers, so a resubmit (reload, retry, double send)
      // gets the current question back instead of advancing twice. A
      // continuation names its question through `supersedes` instead.
      const answers = {
        ...(supersedes ? {} : { answersTurnId: p.answeredTurn.turnId }),
        ...(p.instantAck ? { clientAcknowledged: true } : {}),
        ...(typeof p.heard === 'string' ? { heardText: p.heard.slice(0, 2000) } : {}),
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
      pausedTalk.current?.stop();       // interrupted, and this is the answer: the rest is not said
      pausedTalk.current = null;
      if (p.heard === undefined && !p.supersedes) p = { ...p, heard: heardOfTurn.current };
      heardOfTurn.current = null;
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
      if (continuationEnabled.current && !p.typed && !p.finishAfterSubmit && !p.cutIn) startCont();

      // Buddy Tech: if the reply is slow (a model turn), say a short neutral
      // filler so the candidate isn't left in silence. The "wasn't finished"
      // listener is paused while it plays so Buddy's own voice can't be
      // mistaken for the candidate resuming; it restarts right after.
      let settled = false;
      let fillerTimer: number | null = null;
      let holdingTimer: number | null = null;
      const stopFiller = () => {
        if (fillerTimer !== null) window.clearTimeout(fillerTimer);
        if (holdingTimer !== null) window.clearTimeout(holdingTimer);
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
      // Cutting in on a long answer is said at once, whatever the filler settings are.
      p = { ...p, instantAck: instantAck || Boolean(p.cutIn) };
      let cutInSaid: Promise<unknown> | null = null;
      if (p.cutIn && !p.unavailableRetries) {
        const clip = thinkingFiller.current.clips?.[CUT_IN_LINE];
        const line = clip ? playTurn({ ttsAudioUrl: clip, contentText: CUT_IN_LINE }) : speakWithBrowser(CUT_IN_LINE);
        fillerPlayback.current = line;
        setHistory((h) => [...h, { role: 'buddy', text: CUT_IN_LINE }]);
        cutInSaid = line.done.then(() => {
          if (fillerPlayback.current === line) fillerPlayback.current = null;
        });
      }
      const fillerAfterMs = techRef.current ? FILLER_AFTER_MS
        : instantAck ? thinkingFiller.current.instantAfterMs : thinkingFiller.current.afterMs;
      if (fillerOn && !p.supersedes && !p.cutIn) {
        const say = (pool: string[]) => {
          if (settled || resumed || unmounted.current) return;
          const hadCont = Boolean(contCapture.current);
          contCapture.current?.cancel();
          contCapture.current = null;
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
        };
        fillerTimer = window.setTimeout(() => say(p.instantAck ? INSTANT_FILLERS : FILLERS), fillerAfterMs);
        if (!techRef.current) {
          holdingTimer = window.setTimeout(() => say([HOLDING_LINE]), Math.max(HOLDING_AFTER_MS, fillerAfterMs + 1500));
        }
      }

      let res: SubmitBuddyUtteranceResponse;
      let receivedAt = new Date();
      try {
        res = await send(p);
        receivedAt = new Date();
        await cutInSaid;                // Buddy finishes its own sentence before the question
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

  const submitAnswer = useCallback(async (finishAfterSubmit = false, cutIn = false) => {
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
    if (result.speechStartedAt) roomNoise.current = result.noiseFloor;
    const target = supersedeTarget.current;
    supersedeTarget.current = null;
    if (!target) setCanContinuePrev(false);
    await submitPayload(
      target
        ? { result, answeredTurn: target.turn, tts: {}, supersedes: target.turn.turnId, finishAfterSubmit }
        : { result, answeredTurn: t, tts: { ...ttsTimes.current }, finishAfterSubmit, cutIn }
    );
  }, [submitPayload]);
  submitAnswerRef.current = submitAnswer;

  return { submitPayload, submitAnswer };
}
