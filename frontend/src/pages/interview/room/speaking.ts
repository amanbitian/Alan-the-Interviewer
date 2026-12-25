/** Speaking: play one of Buddy's turns, then listen. */
import { useCallback } from 'react';
import { api } from '@/api/client';
import type { BuddyTurn } from '@/api/types';
import { currentVoice, playTurn } from '@/lib/tts';
import type { useInterrupting } from './interrupting';
import type { StartListening } from './listening';
import type { Room } from './state';

export function useSpeaking(
  room: Room,
  { finish, refreshTech, refreshWorkspace, startListening, listenWhileTalking, takeOver }: {
    finish: () => void;
    refreshTech: () => Promise<void>;
    refreshWorkspace: () => Promise<void>;
    startListening: StartListening;
  } & Pick<ReturnType<typeof useInterrupting>, 'listenWhileTalking' | 'takeOver'>,
) {
  const {
    sessionId, setPhase, setTurn, setHistory, playback, currentTurn, ttsTimes, unmounted, replyTiming, reportProblem,
    pausedTalk, heardOfTurn,
  } = room;

  const presentTurn = useCallback(
    async (t: BuddyTurn) => {
      if (unmounted.current) return;
      pausedTalk.current?.stop();
      pausedTalk.current = null;
      heardOfTurn.current = null;
      currentTurn.current = t;
      setTurn(t);
      if (t.contentText) setHistory((h) => [...h, { role: 'buddy', text: t.contentText as string }]);
      setPhase('speaking');
      ttsTimes.current = {};
      const techRefresh = t.awaiting === 'interview_complete' ? undefined : Promise.all([refreshTech(), refreshWorkspace()]);
      const h = playTurn(t);
      playback.current = h;
      void techRefresh?.then(() => listenWhileTalking(t, h));     // it needs to know whether an editor is open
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
      startListening(undefined, takeOver());
    },
    [finish, listenWhileTalking, refreshTech, refreshWorkspace, sessionId, startListening, takeOver]
  );

  return presentTurn;
}

export type PresentTurn = ReturnType<typeof useSpeaking>;
