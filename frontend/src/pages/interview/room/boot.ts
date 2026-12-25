/** Entering the room: the settings from the server, then the first (or the open) question. */
import { useEffect } from 'react';
import { api, ApiError } from '@/api/client';
import { techApi } from '@/api/tech';
import { DEFAULT_TURN_DETECTION } from '@/lib/answerCapture';
import { DEFAULT_ADAPTIVE_END } from '@/lib/endOfTurn';
import { CONVERSATION_FILLER_AFTER_MS, type PendingSubmit } from './shared';
import type { PresentTurn } from './speaking';
import type { Room } from './state';

export function useBoot(
  room: Room,
  { finish, handleApiError, presentTurn, stopAll }: {
    finish: () => void;
    handleApiError: (e: unknown, payload: PendingSubmit | null) => void;
    presentTurn: PresentTurn;
    stopAll: () => void;
  },
) {
  const {
    sessionId, firstTurn, practice, setPhase, setError, setTdCfg, setTech, td, continuationEnabled, unmounted,
    techRef, browserRecognition, thinkingFiller, adaptiveEnd, earlyTranscript,
  } = room;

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
}
