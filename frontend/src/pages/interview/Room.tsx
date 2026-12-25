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
import React, { useCallback, useEffect } from 'react';
import { errorMessage } from '@/api/client';
import { useAnswering } from './room/answering';
import { useBoot } from './room/boot';
import { useCodeState, useTechLoop } from './room/coding';
import { useInterrupting } from './room/interrupting';
import { useListening } from './room/listening';
import { RoomScreen } from './room/RoomScreen';
import { isInterviewerUnavailable, isSessionNotInProgress, type PendingSubmit, type RoomProps } from './room/shared';
import { useSpeaking } from './room/speaking';
import { useRoomState } from './room/state';
import { useTypedAnswers } from './room/typing';

export { isInterviewerUnavailable } from './room/shared';

export const InterviewRoom: React.FC<RoomProps> = (props) => {
  const room = useRoomState(props);
  const {
    cameraStream, videoRef, practice, phase, setPhase, setTurn, setError, setContinuingNote, setHistory, now, setNow,
    setFullscreen, setCanContinuePrev, playback, fillerPlayback, capture, contCapture, currentTurn, lastAnswered,
    supersedeTarget, submitting, retryPayload, unmounted, phaseRef, micStream, micLost, micGen, setMicGen, cbs,
    reportProblem,
    pausedTalk, watching,
  } = room;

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
    pausedTalk.current?.stop();
    pausedTalk.current = null;
    watching.current?.cap.cancel();
    watching.current = null;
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

  const { refreshTech, refreshWorkspace } = useCodeState(room);
  const { startListening, makeCapture } = useListening(room);
  const { listenWhileTalking, takeOver, stopTalking } = useInterrupting(room, makeCapture);
  const presentTurn = useSpeaking(room, {
    finish, refreshTech, refreshWorkspace, startListening, listenWhileTalking, takeOver,
  });
  const { submitPayload, submitAnswer } = useAnswering(room, {
    finish, handleApiError, presentTurn, refreshTech, refreshWorkspace, startListening,
  });
  const { typing, startTyping, markTyping, finishCode, typedPanel } = useTypedAnswers(room, {
    startListening, submitAnswer, submitPayload,
  });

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

  const { askHint, finishProblem } = useTechLoop(room, { handleApiError, presentTurn });
  useBoot(room, { finish, handleApiError, presentTurn, stopAll });

  return (
    <RoomScreen
      room={room} finish={finish} stopAll={stopAll} submitAnswer={submitAnswer} stopTalking={stopTalking}
      typing={typing} startTyping={startTyping} markTyping={markTyping} finishCode={finishCode} typedPanel={typedPanel}
      continuePrevious={continuePrevious} replayQuestion={replayQuestion} retry={retry}
      askHint={askHint} finishProblem={finishProblem}
    />
  );
};
