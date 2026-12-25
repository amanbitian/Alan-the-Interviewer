/** The coding parts: the state of a technical interview, and the code editor of a full interview. */
import { useCallback, useEffect } from 'react';
import { ApiError } from '@/api/client';
import type { BuddyTurn } from '@/api/types';
import { blueprintApi } from '@/api/blueprint';
import { techApi } from '@/api/tech';
import { type PendingSubmit, TECH_TICK_MS } from './shared';
import type { PresentTurn } from './speaking';
import type { Room } from './state';

export function useCodeState(room: Room) {
  const {
    sessionId, practice, setTech, setWorkspace, workspaceRef, unmounted, techRef,
    sectionRef,
  } = room;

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
        sectionRef.current = (ws as { section?: string | null }).section ?? null;
        workspaceRef.current = ws.active && ws.problem ? ws : null;
        setWorkspace(workspaceRef.current);
        return;
      } catch (e) {
        if (e instanceof ApiError && e.status >= 400 && e.status < 500) return;
        await new Promise((r) => window.setTimeout(r, 500));   // keep the last state meanwhile
      }
    }
  }, [practice?.kind, sessionId]);

  return { refreshTech, refreshWorkspace };
}

/** Buddy Tech: hints, "I'm done", and the tick that lets the server speak first. */
export function useTechLoop(
  room: Room,
  { handleApiError, presentTurn }: {
    handleApiError: (e: unknown, payload: PendingSubmit | null) => void;
    presentTurn: PresentTurn;
  },
) {
  const {
    sessionId, tech, setTech, setHintBusy, setDoneBusy, capture, supersedeTarget, submitting, unmounted, techRef,
    phaseRef, lastTypingAt,
  } = room;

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

  return { askHint, finishProblem };
}
