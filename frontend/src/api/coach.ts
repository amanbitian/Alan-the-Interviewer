/** Profiles, memory, the skill map (/coach) and Pre Buddy (/prep). Every call is made as the signed-in candidate. */
import type { QuestionRecord } from '@/pages/practice/progress';
import { ensureCandidate } from '@/pages/local/practiceCandidate';
import type { BlueprintSetup, Difficulty, Level, SectionKey } from './blueprint';
import { ApiError, errorMessage, fetchAuthDisabled, getAuth, request, setAuth, type RequestOptions } from './client';

export type Family = 'explain' | 'build' | 'fix' | 'choose' | 'run' | 'story';
export type Shown = 'good' | 'partly' | 'miss';
export type SkillState = 'new' | 'learning' | 'solid' | 'job_ready';
export type SkillMark = 'due' | 'check_again' | 'not_shown';

export interface Focus {
  concept: string;
  family: string;
  reason: string;
  /** Its name, for the start page. */
  label?: string;
}

/** What the start page is opened with: some fields of an interview setup, the rest stays as it is there. */
export type StartSetup = Partial<Omit<BlueprintSetup, 'focus' | 'interviewMode' | 'prepTask'>> & {
  focus?: Focus[];
  interviewMode?: 'learn' | 'coach' | 'real';
  prepTask?: string;
};

// ── profiles and settings ───────────────────────────────────────────────────
export interface Profile {
  userId: number;
  name: string;
  guest: boolean;
  current: boolean;
  email?: string | null;
}

export interface CoachSettings {
  memory: boolean;
  smallTalk: boolean;
  style: string;
  /** Names and terms Buddy should hear correctly. */
  words: string[];
  browserCopied: string | null;
}

// ── skill map ───────────────────────────────────────────────────────────────
export interface SkillConcept {
  id: string;
  label: string;
  /** Does the job need it? */
  must: boolean;
  state: SkillState;
  marks: SkillMark[];
  due: string | null;
  families: Partial<Record<Family, Shown>>;
  /** What the job still needs. */
  openFamilies: Family[];
  mistakes: { text: string; question?: string; at?: string }[];
  last: string | null;
  questions: number;
  hardest: Difficulty | null;
  lessons: { page: string; path: string }[];
}

export interface SkillArea {
  id: string;
  label: string;
  first: number | null;
  latest: number | null;
  concepts: SkillConcept[];
}

export interface SkillMap {
  areas: SkillArea[];
  job: { must: number; jobReady: number; solid: number; familiesNeeded?: number; familiesShown?: number; new?: number } | null;
  advice: string;
}

// ── memory ──────────────────────────────────────────────────────────────────
export type MemoryKind = 'facts' | 'goals' | 'stories' | 'preferences';

export interface MemoryItem {
  id: string;
  kind?: string;
  text: string;
  source?: string;
  /** The exact line it comes from. */
  sourceLine?: string;
  status?: string;
  at?: string | null;
  /** The goal of the running Pre Buddy plan: it is changed there. */
  fromPlan?: boolean;
}

export type Memory = Record<MemoryKind, MemoryItem[]> & { events: number };

// ── Pre Buddy ───────────────────────────────────────────────────────────────
export type Standing = 'new' | 'some' | 'strong';

export interface PrepAim {
  role: string;
  roleTitle: string;
  level: Level;
  company: string | null;
  companyName: string;
  companyGroup: string;
  resumeText: string;
  jdText: string;
  /** YYYY-MM-DD; null = no date yet. */
  interviewOn: string | null;
  minutesPerDay: number;
  /** Free days, 0 = Monday ... 6 = Sunday. */
  daysOff: number[];
  /** Per area of the skill map. */
  areas: Record<string, Standing>;
  special: string;
  /** The person's own list; null = Buddy's. */
  rounds: { name: string; section: SectionKey; kind?: string }[] | null;
  /** At most this many must-haves ("a smaller aim"); null = all of them. */
  size: number | null;
  /** The person's own must-haves (concepts), most important first; null = the usual ones for the job. */
  mustHaves: string[] | null;
}

/** What the server says about the aim of a running plan. The texts themselves are not sent back. */
export type SavedAim = Partial<PrepAim> & { hasResume?: boolean; hasJobDescription?: boolean };

export type TaskKind = 'review' | 'lesson' | 'practice' | 'coding' | 'sql' | 'design' | 'case' | 'story' | 'checkpoint' | 'rehearsal'
  | 'gaps' | 'project';

export interface PrepTask {
  id: string;
  kind: TaskKind;
  title: string;
  minutes: number;
  concept?: string | null;
  family?: string | null;
  level?: string | null;
  reason: string;
  /** e.g. how long to stay in the room. */
  note?: string;
  status: 'open' | 'done' | 'missed' | 'moved';
  /** Left out by the person; the status is then `missed`. */
  skipped?: boolean;
  start?: { path?: string; setup?: StartSetup } | null;
}

export type DayKind = 'normal' | 'gaps' | 'checkpoint' | 'rehearsal' | 'light' | 'off';

export interface PrepDay {
  date: string;
  kind: DayKind;
  theme: string;
  minutes: number;
  tasks: PrepTask[];
}

export interface PrepPlan {
  aim: SavedAim;
  days: PrepDay[];
  notEnoughTimeFor: { concept: string; label: string; why: string }[];
  rounds: { name: string; section: SectionKey; kind?: string; label: 'official' | 'reports' | 'estimate' | 'yours'; days: string[] }[];
  changes: { at: string; why: string }[];
  messages: string[];
  mustHaves?: { concept: string; label: string }[];
  /** `missed` = after three missed days; `asked` = the interview is over, how did it go? */
  question?: { id: 'missed' | 'asked' | string; text: string; choices: PrepChoice[] } | null;
  /** When the plan doesn't fit the time. */
  choices?: PrepChoice[];
}

export interface PrepChoice {
  key: 'more' | 'later' | 'less' | string;
  label: string;
}

/** One of the six readiness measures. `ok` is null when it could not be measured. */
export interface ReadyMeasure {
  id: string;
  label: string;
  /** What was measured, in words. */
  text: string;
  /** When it is fine. */
  need: string;
  ok: boolean | null;
}

/** For the last day: what to remember, and nothing new. */
export interface ReadyReport {
  strong: { concept: string; label: string; text: string }[];
  avoid: { concept: string; label: string; tip: string }[];
  sentences: { text: string; about: string; from: string }[];
  stories: { text: string; about: string }[];
  message: string;
}

export interface Readiness {
  assessment: string;
  note: string;
  measures: ReadyMeasure[];
  next: { text: string; minutes: number; concepts: string[] } | null;
  report?: ReadyReport | null;
}

/** Today's part of the plan. On the day itself, or after it, there are no tasks. */
export type PrepToday = PrepDay & {
  daysLeft: number | null;
  /** What to say when nothing is open. */
  message: string;
  /** What changed in the plan today, and why. */
  change?: string;
  /** The last day: time for the readiness report. */
  report: boolean;
};

export interface Prep {
  plan: PrepPlan;
  today: PrepToday | null;
  progress: { done: number; planned: number; minutes: number; daysLeft: number | null } | null;
}

/** After "What did they ask?". A closed plan can come with the start of a new one. */
export interface AskedAnswer {
  closed: boolean;
  suggestion: SavedAim | null;
  message: string;
}

export interface TodayInfo {
  items: { concept: string; label: string; family: string; reason: string; due: string | null }[];
  prep: Partial<PrepToday> | null;
}

// ── question check (admin) ──────────────────────────────────────────────────
export interface CheckedQuestion {
  id: string;
  kind: string;
  concept: string | null;
  conceptLabel?: string;
  family: string | null;
  level: string;
  label: string;
  /** Why it has this label. */
  why?: string[] | string;
  question: string;
  points: { point: string; probe?: string; core?: boolean }[];
  results: unknown;
  reviews: unknown;
  /** How it went in real interviews; empty when nobody has answered it yet. */
  used?: { answers: number; average: number; withHint: number } | null;
}

export interface CoverageRow {
  id: string;
  label: string;
  area: string;
  /** family -> level -> how many questions Buddy may use. Places without a question are left out. */
  families: Record<string, Record<string, { usable: number; labels: Record<string, number> }>>;
}

export interface Coverage {
  concepts: CoverageRow[];
  gaps: Record<string, { concept: string; label: string; family: string; level: string; count: number; kind: string }[]>;
  total: Record<string, number>;
  /** Topics people were asked about that Buddy's map does not have. */
  newTopics?: { topic: string; count: number }[];
}

/** How far two people, or a person and Buddy, are from each other. Without answers there is nothing to compare. */
export interface Distance {
  answers: number;
  /** Points between the two scores, on average. */
  distance?: number;
  /** 1 = the same, 0 = no better than luck. */
  kappa?: number;
}

/** 40 answers that two people score without seeing Buddy's score. `score` is the one of this rater. */
export interface RatingSheet {
  items: { id: string; question: string; answer: string; points: string[]; score: number | null }[];
  raters: { name: string; done: number }[];
  /** Only when two people have scored everything. `discuss` = answers where they are more than 1 point apart. */
  result: { people: Distance; buddy: Record<string, Distance>; discuss: string[] } | null;
}

/** The person picked another profile while something was being saved for the first one. */
export class OtherProfileError extends Error {}

/** `onlyAs` = give up instead of writing this into another person's profile. An expired sign-in is renewed once. */
async function call<R>(method: string, url: string, opts: RequestOptions = {}, onlyAs?: number): Promise<R> {
  const send = async () => {
    if (onlyAs !== undefined && getAuth('candidate')?.userId !== onlyAs) throw new OtherProfileError();
    const data = await request<R>(method, url, { ...opts, role: 'candidate' });
    // A server without this route can answer with the page of the app itself.
    if (typeof data === 'string' && /^\s*<!doctype/i.test(data)) throw new ApiError(404, 'Not Found', null, null);
    return data;
  };
  await ensureCandidate();
  try {
    return await send();
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 401) throw e;
    setAuth(null, 'candidate');
    await ensureCandidate();
    return send();
  }
}

let passwords: Promise<boolean> | undefined;

/** On a server with passwords only the admin may open other profiles, so there the admin asks. */
async function callForProfiles<R>(method: string, url: string, opts: RequestOptions = {}): Promise<R> {
  passwords ??= fetchAuthDisabled().then((off) => off === false);
  return getAuth('admin') && (await passwords) ? request<R>(method, url, { ...opts, role: 'admin' }) : call<R>(method, url, opts);
}

const COACH = '/api/buddy/coach';
const PREP = '/api/buddy/prep';
const QUESTIONS = '/api/buddy/questions';
const enc = encodeURIComponent;
const task = (id: string) => `${PREP}/task/${enc(id)}`;

export const coachApi = {
  profiles: () => callForProfiles<Profile[]>('GET', `${COACH}/profiles`),
  addProfile: (name: string) => callForProfiles<Profile>('POST', `${COACH}/profiles`, { body: { name } }),
  guest: () => callForProfiles<Profile>('POST', `${COACH}/profiles/guest`),
  deleteProfile: (userId: number) => callForProfiles<unknown>('DELETE', `${COACH}/profiles/${userId}`),
  settings: (onlyAs?: number) => call<CoachSettings>('GET', `${COACH}/settings`, {}, onlyAs),
  saveSettings: (body: Partial<CoachSettings>, onlyAs?: number) => call<CoachSettings>('PUT', `${COACH}/settings`, { body }, onlyAs),
  skills: (role: string, level: Level) => call<SkillMap>('GET', `${COACH}/skills`, { query: { role, level } }),
  today: () => call<TodayInfo>('GET', `${COACH}/today`),
  memory: () => call<Memory>('GET', `${COACH}/memory`),
  correctMemory: (body: { kind: string; id: string; text: string }) => call<unknown>('POST', `${COACH}/memory/correct`, { body }),
  deleteMemory: (kind: string, id: string) => call<unknown>('DELETE', `${COACH}/memory/${enc(kind)}/${enc(id)}`),
  eraseMemory: () => call<unknown>('DELETE', `${COACH}/memory`),
  exportMemory: () => call<unknown>('GET', `${COACH}/memory/export`),
  progress: (onlyAs: number) => call<{ items: ProgressItem[] }>('GET', `${COACH}/progress`, {}, onlyAs),
  /** `fromBrowser` = the one copy of what this browser had before there were profiles. */
  saveProgress: (items: ProgressItem[], onlyAs: number, fromBrowser: boolean) =>
    call<unknown>('POST', `${COACH}/progress`, { body: { items, fromBrowser } }, onlyAs),
  /** That copy is finished: the server takes nothing old any more. */
  progressCopied: (onlyAs: number) => call<unknown>('POST', `${COACH}/progress`, { body: { items: [], fromBrowser: true, done: true } }, onlyAs),
  lessonRead: (page: string, minutes: number) => call<unknown>('POST', `${COACH}/lesson`, { body: { page, minutes } }),
};

export type ProgressItem = QuestionRecord & { id: string };

export const prepApi = {
  get: () => call<Prep | null>('GET', PREP),
  create: (aim: Partial<PrepAim>) => call<Prep>('POST', PREP, { body: { aim } }),
  preview: (aim: Partial<PrepAim>, signal?: AbortSignal) => call<PrepPlan | { plan: PrepPlan }>('POST', `${PREP}/preview`, { body: { aim }, signal }),
  done: (id: string) => call<unknown>('POST', `${task(id)}/done`),
  skip: (id: string) => call<unknown>('POST', `${task(id)}/skip`),
  /** Without `option`: up to two other tasks that fit. With one of them: the two change places. */
  swap: (id: string, option?: string) =>
    call<{ options?: PrepTask[]; message?: string } | null>('POST', `${task(id)}/swap`, { body: option ? { option } : {} }),
  changeAim: (aim: Partial<PrepAim>) => call<Prep>('POST', `${PREP}/aim`, { body: { aim } }),
  answer: (choice: string) => call<unknown>('POST', `${PREP}/answer`, { body: { choice } }),
  ready: () => call<Readiness>('GET', `${PREP}/ready`),
  asked: (body: { text: string; outcome: string }) => call<AskedAnswer>('POST', `${PREP}/asked`, { body }),
  quick: () => call<unknown>('POST', `${PREP}/quick`),
  remove: () => call<unknown>('DELETE', PREP),
};

/** These belong to the admin, not to the person who practises. */
export const questionApi = {
  coverage: () => request<Coverage>('GET', `${QUESTIONS}/coverage`, { role: 'admin' }),
  list: (query: { label?: string; area?: string; q?: string }) =>
    request<CheckedQuestion[] | { items: CheckedQuestion[] }>('GET', `${QUESTIONS}/list`, { query, role: 'admin' }),
  review: (id: string, body: { verdict: 'would_ask' | 'would_not_ask'; note: string }) =>
    request<unknown>('POST', `${QUESTIONS}/${enc(id)}/review`, { body, role: 'admin' }),
  ratings: (rater: string) => request<RatingSheet>('GET', `${QUESTIONS}/ratings`, { query: { rater }, role: 'admin' }),
  rate: (id: string, body: { rater: string; score: number; note: string }) =>
    request<RatingSheet>('POST', `${QUESTIONS}/ratings/${enc(id)}`, { body, role: 'admin' }),
};

/** An error in words for the person. A part of the server that is not there yet is not their problem. */
export function friendly(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 404 || e.status === 405 || e.status === 501) return 'This part of Buddy is not ready yet. Please try again later.';
    if (e.status === 0) return 'Buddy can’t be reached right now. Check that it is running, then try again.';
    if (e.status >= 500) return 'Something went wrong on Buddy’s side. Please try again.';
  }
  return errorMessage(e);
}
