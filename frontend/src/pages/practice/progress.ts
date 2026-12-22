/**
 * Practice progress, kept in this browser's localStorage.
 *
 * One record per question: status, bookmark, notes and the last code draft.
 * Changes notify every mounted `usePracticeProgress` through a window event,
 * so the dashboard, topic list and question page stay in step.
 */
import { useCallback, useEffect, useState } from 'react';
import type { Status } from './types';

const KEY = 'alan.practice.v1';
const EVENT = 'alan-practice-changed';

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

  const reset = useCallback(() => write({}), []);

  const statusOf = useCallback((id: string): Status => map[id]?.status ?? 'todo', [map]);

  return { map, update, addSeconds, reset, statusOf };
}

/** Whole days between two ISO timestamps' calendar dates (local time). */
function dayKey(iso: string) {
  const d = new Date(iso);
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
}

/** Consecutive days, ending today or yesterday, on which at least one question was solved. */
export function solveStreak(map: ProgressMap): number {
  const days = new Set(
    Object.values(map)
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
