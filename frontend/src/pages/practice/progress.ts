/**
 * Practice progress, kept in this browser's localStorage.
 *
 * One record per question: status, bookmark, notes and the last code draft.
 * Changes notify every mounted `usePracticeProgress` through a window event,
 * so the dashboard, topic list and question page stay in step.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Status } from './types';

const KEY = 'alan.practice.v1';
const EVENT = 'buddy-practice-changed';

export interface QuestionRecord {
  status: Status;
  bookmarked?: boolean;
  notes?: string;
  /** Last code draft per language. */
  code?: Record<string, string>;
  language?: string;
  /** Total seconds spent on the question page. */
  seconds?: number;
  firstSolvedAt?: string;
  updatedAt: string;
}

export type ProgressMap = Record<string, QuestionRecord>;

function read(): ProgressMap {
  try {
    const raw = localStorage.getItem(KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === 'object' ? (parsed as ProgressMap) : {};
  } catch {
    return {};
  }
}

function write(map: ProgressMap) {
  try {
    localStorage.setItem(KEY, JSON.stringify(map));
  } catch {
    /* storage full or blocked: progress stays in memory for this tab only */
  }
  window.dispatchEvent(new Event(EVENT));
}

export function usePracticeProgress() {
  const [map, setMap] = useState<ProgressMap>(read);

  useEffect(() => {
    const sync = () => setMap(read());
    window.addEventListener(EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);

  const update = useCallback((id: string, patch: Partial<QuestionRecord>) => {
    const all = read();
    const prev: QuestionRecord = all[id] ?? { status: 'todo', updatedAt: new Date().toISOString() };
    const next: QuestionRecord = { ...prev, ...patch, updatedAt: new Date().toISOString() };
    if (next.status === 'solved' && !next.firstSolvedAt) next.firstSolvedAt = next.updatedAt;
    all[id] = next;
    write(all);
  }, []);

  const addSeconds = useCallback((id: string, seconds: number) => {
    if (seconds <= 0) return;
    const all = read();
    const prev: QuestionRecord = all[id] ?? { status: 'todo', updatedAt: new Date().toISOString() };
    all[id] = { ...prev, seconds: (prev.seconds ?? 0) + seconds };
    write(all);
  }, []);

  /** Forget these questions only: Coding practice and SQL practice share the store. */
  const reset = useCallback((ids: string[]) => {
    const all = read();
    ids.forEach((id) => delete all[id]);
    write(all);
  }, []);

  const statusOf = useCallback((id: string): Status => map[id]?.status ?? 'todo', [map]);

  return { map, update, addSeconds, reset, statusOf };
}

/**
 * Seconds on a question that are not in its record yet. Counts while the tab
 * is visible, and moves them into the record every 15 s and on leaving.
 */
export function useQuestionTimer(id: string | undefined, addSeconds: (id: string, seconds: number) => void): number {
  const [unsaved, setUnsaved] = useState(0);
  useEffect(() => {
    if (!id) return;
    let pending = 0;
    const flush = () => {
      if (pending > 0) addSeconds(id, pending);
      pending = 0;
      setUnsaved(0);
    };
    const tick = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      pending += 1;
      if (pending >= 15) flush();
      else setUnsaved(pending);
    }, 1000);
    return () => {
      window.clearInterval(tick);
      flush();
    };
  }, [id, addSeconds]);
  return unsaved;
}

/**
 * Save a draft shortly after the last keystroke. What is still waiting is
 * saved at once when `key` changes, the page unmounts or the tab closes.
 */
export function useDeferredSave(key: string | undefined, ms = 600) {
  const job = useRef<{ timer: number; save: () => void } | null>(null);
  const flush = useCallback(() => {
    const waiting = job.current;
    job.current = null;
    if (!waiting) return;
    window.clearTimeout(waiting.timer);
    waiting.save();
  }, []);
  const defer = useCallback(
    (save: () => void) => {
      if (job.current) window.clearTimeout(job.current.timer);
      job.current = { save, timer: window.setTimeout(flush, ms) };
    },
    [flush, ms]
  );
  useEffect(() => {
    window.addEventListener('pagehide', flush);
    return () => {
      window.removeEventListener('pagehide', flush);
      flush();
    };
  }, [key, flush]);
  return { defer, flush };
}

export const fmtClock = (s: number) => {
  const h = Math.floor(s / 3600);
  const pad = (n: number) => String(n).padStart(2, '0');
  const rest = `${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
  return h ? `${h}:${rest}` : rest;
};

/** Calendar date of an ISO timestamp (local time). */
function dayKey(iso: string) {
  const d = new Date(iso);
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
}

/** Consecutive days, ending today or yesterday, on which at least one of these questions was solved. */
export function solveStreak(records: QuestionRecord[]): number {
  const days = new Set(
    records
      .filter((r) => r.firstSolvedAt)
      .map((r) => dayKey(r.firstSolvedAt as string))
  );
  if (!days.size) return 0;
  const cursor = new Date();
  if (!days.has(dayKey(cursor.toISOString()))) cursor.setDate(cursor.getDate() - 1);
  let n = 0;
  while (days.has(dayKey(cursor.toISOString()))) {
    n += 1;
    cursor.setDate(cursor.getDate() - 1);
  }
  return n;
}
