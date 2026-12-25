/**
 * Interrupting Buddy. The microphone stays open while a turn is played; lib/interrupt.ts decides what a sound means.
 * When the person wants to speak, the same recording goes on as their answer, so their first words are not lost, and
 * Buddy is only paused: if it was nothing after all, it says the rest.
 */
import { useCallback, useRef } from 'react';
import type { BuddyTurn } from '@/api/types';
import { type AnswerCapture, speechRecognitionSupported } from '@/lib/answerCapture';
import {
  charsSaid, heardPart, isEcho, isInterruption, NOTHING_HEARD, QUIET_VOLUME, step, turnsItselfOff,
} from '@/lib/interrupt';
import type { PlaybackHandle } from '@/lib/tts';
import type { MakeCapture } from './listening';
import { interruptingOffKey } from './shared';
import type { Room } from './state';

const CHECK_EVERY_MS = 100;
/** Nothing is being said: start the recording again now and then, so an answer does not begin with a long silence. */
const FRESH_AFTER_MS = 10_000;
const FRESH_AFTER_QUIET_MS = 1_500;

export function useInterrupting(room: Room, makeCapture: MakeCapture) {
  const {
    sessionId, setPhase, setFinalText, setInterim, workspaceRef, playback, capture, currentTurn, ttsTimes,
    unmounted, techRef, browserRecognition, earlyTranscript, submitAnswerRef, interruptOn, setInterruptOff,
    interruptOffRef, falseTriggers, pausedTalk, watching, heardOfTurn, roomNoise, startListeningRef,
  } = room;
  const timer = useRef<number | null>(null);

  const falseTrigger = useCallback(() => {
    falseTriggers.current += 1;
    if (!turnsItselfOff(falseTriggers.current) || interruptOffRef.current) return;
    interruptOffRef.current = true;
    setInterruptOff(true);
    try {
      window.sessionStorage.setItem(interruptingOffKey(sessionId), '1');     // also after a reload
    } catch {
      /* private window: only until the page is reloaded */
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  /** Listen for the person while `buddy` plays turn `t`. */
  const listenWhileTalking = useCallback((t: BuddyTurn, buddy: PlaybackHandle) => {
    const words = (browserRecognition.current !== false && speechRecognitionSupported()) || earlyTranscript.current;
    // Not while an editor is open: there silence and typing are normal, and the Stop button is enough.
    if (!interruptOn.current || interruptOffRef.current || !words || techRef.current || workspaceRef.current) return;
    if (t.awaiting === 'interview_complete' || playback.current !== buddy || unmounted.current) return;

    const text = t.contentText ?? '';
    let watch = NOTHING_HEARD;
    let heard = '';
    let cap: AnswerCapture | null = null;
    let since = 0;
    let stoppedAt = text.length;         // how far Buddy was when it stopped
    let startedAt: Date | undefined;
    void buddy.started.then((at) => { startedAt = at ?? undefined; });

    const listen = () => {
      heard = '';
      since = performance.now();
      cap = makeCapture(undefined, { onHeard: (said) => { heard = said; }, onEnd: () => ended() });
      watching.current = { cap, wantsToSpeak: () => watch.voice && cap.speakingNow && !isEcho(heard, text, text.length), heard: () => heard };
      cap.start();
    };
    const endWatch = () => {
      if (timer.current !== null) window.clearInterval(timer.current);
      timer.current = null;
      if (cap && capture.current !== cap) {
        cap.cancel();
        if (watching.current?.cap === cap) watching.current = null;
      }
    };
    /** The person was quiet long enough: their answer, or nothing at all. */
    const ended = () => {
      if (!cap || capture.current !== cap || unmounted.current) return;
      const paused = pausedTalk.current;
      if (paused ? isInterruption(heard, text, stoppedAt) : !isEcho(heard, text, text.length)) {
        void submitAnswerRef.current();
        return;
      }
      capture.current = null;
      cap.cancel();
      falseTrigger();
      if (!paused) {
        startListeningRef.current();     // Buddy had finished, and only its own voice was heard
        return;
      }
      pausedTalk.current = null;
      heardOfTurn.current = null;
      setFinalText('');
      setInterim('');
      setPhase('speaking');
      playback.current = buddy;          // `presentTurn` still waits for the end of this turn
      buddy.setVolume(1);
      buddy.resume();
      listenWhileTalking(t, buddy);
    };
    const check = () => {
      if (playback.current !== buddy || unmounted.current || interruptOffRef.current || !cap) {
        buddy.setVolume(1);
        endWatch();
        return;
      }
      const now = performance.now();
      const voice = cap.lastVoice;
      const at = buddy.position();
      roomNoise.current = roomNoise.current ?? cap.roomNoise;
      const r = step(watch, {
        now, lastVoiceAt: voice?.at ?? null, voiceBeganAt: voice?.beganAt, heard, buddyText: text, chars: charsSaid(text, at),
      });
      watch = r.watch;
      if (r.echo) falseTrigger();
      if (r.action === 'quieter') buddy.setVolume(QUIET_VOLUME);
      if (r.action === 'louder') buddy.setVolume(1);
      if (r.action === 'stop') {
        buddy.pause();
        playback.current = null;
        stoppedAt = charsSaid(text, at);
        heardOfTurn.current = heardPart(text, at);
        pausedTalk.current = buddy;
        ttsTimes.current = { startedAt, endedAt: new Date() };
        startListeningRef.current(undefined, { cap, heard });
        endWatch();
        return;
      }
      const quiet = voice ? now - voice.at : now - since;
      if (!watch.voice && quiet > FRESH_AFTER_QUIET_MS && (cap.hasSpeech || now - since > FRESH_AFTER_MS)) {
        cap.cancel();
        listen();
      }
    };
    listen();
    if (timer.current !== null) window.clearInterval(timer.current);
    timer.current = window.setInterval(check, CHECK_EVERY_MS);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [falseTrigger, makeCapture]);

  /** Buddy has finished while the person was already speaking: go on with that recording. */
  const takeOver = useCallback((): { cap: AnswerCapture; heard: string } | undefined => {
    const w = watching.current;
    if (!w || !w.wantsToSpeak()) return undefined;
    watching.current = null;
    return { cap: w.cap, heard: w.heard() };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** The Stop button. */
  const stopTalking = useCallback(() => {
    const buddy = playback.current;
    if (!buddy) return;
    if (interruptOn.current) heardOfTurn.current = heardPart(currentTurn.current?.contentText ?? '', buddy.position());
    buddy.stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { listenWhileTalking, takeOver, stopTalking };
}
