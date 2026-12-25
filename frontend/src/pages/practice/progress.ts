/**
 * Practice progress of coding, SQL and design, kept in the person's profile.
 *
 * One record per question: status, bookmark, notes and the last code draft.
 * The profile's copy on the server is the truth. Each profile also has a copy
 * in this browser, so pages open at once and work without the server; `waiting`
 * and `old` list what the server has not confirmed yet, and survive a reload.
 *
 * Before profiles, everything was in one browser record (OLD_KEY). It is copied
 * once into the first profile that is not a guest, and never read again.
 *
 * Changes notify every mounted `usePracticeProgress` through a window event,
 * so the dashboard, topic list and question page stay in step.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, getAuth } from '@/api/client';
import { coachApi, type ProgressItem } from '@/api/coach';
import { candidateQuietly, chosenProfile, isOwnProfile, LEAVING_PROFILE, PROFILE_DATA } from '@/pages/local/practiceCandidate';
import type { Status } from './types';

const OLD_KEY = 'alan.practice.v1';
/** Whose profile got the old record. Once this is there, the old record is history. */
const COPIED_KEY = 'alan.practice.copied';
const profileKey = (userId: number) => `alan.practice.v2.${userId}`;
const EVENT = 'buddy-practice-changed';
const SEND_AFTER_MS = 1500;
const RETRY_AFTER_MS = 60_000;
const BATCH = 50;

export interface QuestionRecord {
  status: Status;
  bookmarked?: boolean;
  notes?: string;
  /** Last code draft per language. */
  code?: Record<string, string>;
  language?: string;
  /** Total seconds spent on the question page. */
  seconds?: number;
  /** Help that was used. Missing in records from before the skill map. */
  hints?: number;
  solutionOpened?: boolean;
  /** Forgotten by the person: an empty record that tells the profile's copy to forget it too. */
  deleted?: boolean;
  firstSolvedAt?: string;
  updatedAt: string;
}

export type ProgressMap = Record<string, QuestionRecord>;

interface Saved {
  records: ProgressMap;
  /** Changed here, and not confirmed by the server yet. */
  waiting: string[];
  /** From the old record, and not copied to the server yet. The key goes away when the copy is finished. */
  old?: string[];
}

function parse<T>(key: string): T | null {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? 'null');
    return value && typeof value === 'object' ? (value as T) : null;
  } catch {
    return null;
  }
}

/** What did not fit into the browser's storage. It lasts as long as this tab. */
const unsaved = new Map<string, unknown>();

function put(key: string, value: unknown): boolean {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    unsaved.delete(key);
    return true;
  } catch {
    unsaved.set(key, value);
    return false;
  }
}

const load = <T,>(key: string) => (unsaved.get(key) as T | undefined) ?? parse<T>(key);

/** Whose progress is shown; null = nobody has signed in or taken over the old record yet. */
function owner(): number | null {
  const copied = parse<{ userId: number }>(COPIED_KEY)?.userId;
  const chosen = chosenProfile();
  // While an expired sign-in is renewed there is no candidate for a moment: it is still the same person.
  const userId = getAuth('candidate')?.userId ?? chosen?.userId ?? copied ?? null;
  if (userId === null || copied !== undefined || load(profileKey(userId))) return userId;
  // A guest is deleted after a day, so the old record waits for a real profile. The same for a candidate from an invite.
  if (chosen?.guest && chosen.userId === userId) return userId;
  return isOwnProfile(userId) ? takeOver(userId) : null;
}

/** The copy starts with one write that names every record still to be sent: an interruption loses nothing. */
function takeOver(userId: number): number {
  const records = parse<ProgressMap>(OLD_KEY) ?? {};
  // No room for a second copy: this tab sends it from memory, and `sync` notes when it has arrived.
  if (put(profileKey(userId), { records, waiting: [], old: Object.keys(records) } satisfies Saved)) markCopied(userId);
  return userId;
}

const markCopied = (userId: number) => put(COPIED_KEY, { userId, at: new Date().toISOString() });

function readSaved(userId: number): Saved {
  const saved = load<Partial<Saved>>(profileKey(userId));
  return { records: saved?.records ?? {}, waiting: saved?.waiting ?? [], old: saved?.old };
}

function read(): ProgressMap {
  const userId = owner();
  return userId === null ? load<ProgressMap>(OLD_KEY) ?? {} : readSaved(userId).records;
}

/** Change these records in this browser, and send them to the profile soon. */
function change(ids: string[], edit: (map: ProgressMap) => void) {
  const userId = owner();
  if (userId === null) {
    const map = load<ProgressMap>(OLD_KEY) ?? {};
    edit(map);
    put(OLD_KEY, map);
  } else {
    const saved = readSaved(userId);
    edit(saved.records);
    saved.waiting = [...new Set([...saved.waiting, ...ids])];
    saved.old = saved.old?.filter((id) => !ids.includes(id));
    put(profileKey(userId), saved);
    sendSoon();
  }
  window.dispatchEvent(new Event(EVENT));
}

// ── the profile's copy ──────────────────────────────────────────────────────
let timer: number | undefined;
let running = false;
/** Something changed, or another profile was picked, while a request was on its way. */
let again = false;
/** Profiles whose records were fetched since the page was opened. */
const fetched = new Set<number>();
/** Records the server does not accept. They stay in this browser and must not hold up the others. */
const refused = new Set<string>();

function sendSoon(ms = SEND_AFTER_MS) {
  window.clearTimeout(timer);
  timer = window.setTimeout(() => void sync(), ms);
}

/** The server's records are the truth, except for what it has not got yet and is not older. */
function merge(saved: Saved, items: ProgressItem[]): Saved {
  const records: ProgressMap = {};
  const open = new Set([...saved.waiting, ...(saved.old ?? [])]);
  for (const { id, ...theirs } of items) records[id] = theirs;
  for (const id of open) {
    const mine = saved.records[id];
    if (!mine || (records[id] && (mine.updatedAt ?? '') < (records[id].updatedAt ?? ''))) open.delete(id);
    else records[id] = mine;
  }
  return { records, waiting: saved.waiting.filter((id) => open.has(id)), old: saved.old?.filter((id) => open.has(id)) };
}

const texts = (r?: QuestionRecord) => JSON.stringify([r?.code ?? {}, r?.notes ?? '']);
const textsDiffer = (a: ProgressMap, b: ProgressMap) => Object.keys(b).some((id) => texts(a[id]) !== texts(b[id]));

/** Send the records of one list in small parts. A record that changed on the way stays in the list. */
async function send(userId: number, list: 'waiting' | 'old') {
  let size = BATCH;
  for (;;) {
    const { records, [list]: ids } = readSaved(userId);
    const batch = (ids ?? []).filter((id) => !refused.has(`${userId}:${id}`)).slice(0, size);
    if (!batch.length) return;
    const items = batch.filter((id) => records[id]).map((id) => ({ id, ...records[id] }));
    try {
      if (items.length) await coachApi.saveProgress(items, userId, list === 'old');
    } catch (e) {
      if (!(e instanceof ApiError) || ![400, 413, 422].includes(e.status)) throw e;
      // One of them is the problem: go on one by one.
      if (batch.length === 1) refused.add(`${userId}:${batch[0]}`);
      size = 1;
      continue;
    }
    const now = readSaved(userId);
    const same = (id: string) => JSON.stringify(now.records[id]) === JSON.stringify(records[id]);
    now[list] = (now[list] ?? []).filter((id) => !batch.includes(id) || !same(id));
    put(profileKey(userId), now);
  }
}

/** The one copy of the old record. A profile takes it only once, so what was erased there does not come back. */
async function copyOld(userId: number) {
  const waitingToCopy = readSaved(userId).old;
  if (!waitingToCopy) return;
  if (waitingToCopy.length && (await coachApi.settings(userId)).browserCopied) {
    const saved = readSaved(userId);
    for (const id of saved.old ?? []) delete saved.records[id];
    put(profileKey(userId), { records: saved.records, waiting: saved.waiting } satisfies Saved);
    fetched.delete(userId); // the profile may have its own version of these
  } else {
    await send(userId, 'old');
    // A browser with nothing to copy leaves the one copy to the browser that has something.
    if (waitingToCopy.length) await coachApi.progressCopied(userId);
    const { records, waiting, old } = readSaved(userId);
    put(profileKey(userId), { records, waiting: [...new Set([...waiting, ...(old ?? [])])] } satisfies Saved);
  }
  markCopied(userId);
}

async function fetchRecords(userId: number) {
  if (fetched.has(userId)) return;
  const { items } = await coachApi.progress(userId);
  // Read again: the person may have typed while the request was on its way.
  const before = readSaved(userId);
  const after = merge(before, items ?? []);
  put(profileKey(userId), after);
  fetched.add(userId);
  window.dispatchEvent(new Event(EVENT));
  // An open question page holds its own text. Without this it would save an old draft over a newer one.
  if (textsDiffer(before.records, after.records)) window.dispatchEvent(new Event(PROFILE_DATA));
}

async function sync() {
  if (running) {
    again = true;
    return;
  }
  running = true;
  again = false;
  try {
    const userId = (await candidateQuietly())?.userId;
    if (userId === undefined || owner() !== userId) return;
    await copyOld(userId);
    await fetchRecords(userId);
    await send(userId, 'waiting');
  } catch {
    // Not reachable, or another profile was picked: everything is still waiting in this browser.
    sendSoon(RETRY_AFTER_MS);
  } finally {
    running = false;
    if (again) sendSoon();
  }
}

/** After "Erase everything" or a deleted profile: forget this browser's copy too. */
export function forgetProgress(userId: number) {
  const key = profileKey(userId);
  put(key, { records: {}, waiting: [] } satisfies Saved);
  fetched.delete(userId);
  window.dispatchEvent(new Event(EVENT));
}

const known = (r?: QuestionRecord) => (r && !r.deleted ? r : undefined);
/** A question that starts now: from here on, Buddy knows whether there was help. */
const fresh = (): QuestionRecord => ({ status: 'todo', hints: 0, solutionOpened: false, updatedAt: new Date().toISOString() });

export function usePracticeProgress() {
  const [map, setMap] = useState<ProgressMap>(read);

  useEffect(() => {
    const show = () => setMap(read());
    const other = () => {
      show();
      sendSoon(0);
    };
    const leave = () => {
      if (document.visibilityState === 'hidden') sendSoon(0);
    };
    other();
    window.addEventListener(EVENT, show);
    window.addEventListener('storage', show);
    window.addEventListener('buddy-auth-changed', other);
    document.addEventListener('visibilitychange', leave);
    return () => {
      window.removeEventListener(EVENT, show);
      window.removeEventListener('storage', show);
      window.removeEventListener('buddy-auth-changed', other);
      document.removeEventListener('visibilitychange', leave);
    };
  }, []);

  const update = useCallback((id: string, patch: Partial<QuestionRecord>) => {
    change([id], (all) => {
      const prev = known(all[id]) ?? fresh();
      const next: QuestionRecord = { ...prev, ...patch, updatedAt: new Date().toISOString() };
      if (next.status === 'solved' && !next.firstSolvedAt) next.firstSolvedAt = next.updatedAt;
      all[id] = next;
    });
  }, []);

  const addSeconds = useCallback((id: string, seconds: number) => {
    if (seconds <= 0) return;
    change([id], (all) => {
      const prev = known(all[id]) ?? fresh();
      all[id] = { ...prev, seconds: (prev.seconds ?? 0) + seconds };
    });
  }, []);

  /**
   * Forget these questions only: Coding practice and SQL practice share the store.
   * An empty record takes their place, so that the profile's copy forgets them too.
   */
  const reset = useCallback((ids: string[]) => {
    const map = read();
    const there = ids.filter((id) => known(map[id]));
    if (!there.length) return;
    change(there, (all) => there.forEach((id) => {
      all[id] = { status: 'todo', deleted: true, updatedAt: new Date().toISOString() };
    }));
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
    window.addEventListener(LEAVING_PROFILE, flush);
    return () => {
      window.clearInterval(tick);
      window.removeEventListener(LEAVING_PROFILE, flush);
      flush();
    };
  }, [id, addSeconds]);
  return unsaved;
}

/**
 * Save a draft shortly after the last keystroke. What is still waiting is
 * saved at once when `key` changes, the page unmounts, the tab closes or
 * somebody picks another profile.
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
    window.addEventListener(LEAVING_PROFILE, flush);
    return () => {
      window.removeEventListener('pagehide', flush);
      window.removeEventListener(LEAVING_PROFILE, flush);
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
