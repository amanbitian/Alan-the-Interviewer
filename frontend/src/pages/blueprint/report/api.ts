/** Question by question after an interview (backend/buddy/api/coach_review.py). */
import { ApiError, api, request, setAuth } from '@/api/client';
import type { BlueprintReport, Difficulty, SectionKey } from '@/api/blueprint';
import { ensureCandidate } from '@/pages/local/practiceCandidate';

export interface StudyLink {
  label: string;
  path: string;
}

export interface FourAnswer {
  key: 'know' | 'think' | 'learn' | 'new';
  question: string;
  text: string;
  items: { label: string; text: string; quote: string; questionId: string | null; links: StudyLink[] }[];
}

export interface Sign {
  level: 'green' | 'yellow' | 'red' | 'grey';
  value: number | null;
  text: string;
  offer: string;
  /** Transcript only: answers to check first, and whether the result waits for that. */
  check?: number[];
  provisional?: boolean;
  /** Agreement only: the answer the two looks differ on. */
  questionId?: string | null;
}

export type Signs = Partial<Record<'coverage' | 'agreement' | 'transcript', Sign>>;
export type FirstResult = { performance: number | null; label: string; verdict: string } | null;

/** The report with what newer interviews add. Older saved reports have none of it. */
export type FullReport = BlueprintReport & {
  mode?: 'learn' | 'coach' | 'real';
  answers?: FourAnswer[];
  indicators?: Signs;
  first?: FirstResult;
};

export interface Marks {
  score: number;
  items: { label: string; score: number | null; quote: string; reason: string }[];
  right: { point: string; quote: string }[];
  missing: string[];
  wrong: { quote: string; why: string; core: boolean }[];
  lessons: StudyLink[];
}

export interface Retry extends Marks {
  key: string;
  at: string;
  answer: string;
  changes: { scoreBefore: number | null; nowSaid: string[]; leftOut: string[] };
}

export interface Transfer {
  ref: string;
  question: string;
  conceptLabel: string;
  familyLabel: string;
  difficulty: Difficulty;
  answer: string | null;
  result: Marks | null;
  counted: boolean | null;
}

export interface Stronger {
  kind: 'answer' | 'outline';
  text: string;
}

export type ReplayLine =
  | { who: 'buddy'; text: string; move: string; why: string; point: string }
  | {
    who: 'you'; answerId: number; text: string; original: string | null; audio: string | null; seconds: number | null; unclear: boolean;
    heard: { wrote: string; heard: string }[];
  };

export interface ReplayQuestion extends Omit<Marks, 'score'> {
  id: string;
  ref: string;
  section: SectionKey;
  difficulty: Difficulty;
  question: string;
  score: number | null;
  firstScore: number | null;
  corrected: boolean;
  hints: number;
  explanations: number;
  reason: string;
  conceptLabel: string;
  familyLabel: string;
  code: string | null;
  lines: ReplayLine[];
  stronger: Stronger | null;
  retries: Retry[];
  transfers: Transfer[];
  can: { stronger: boolean; retry: boolean; transfer: boolean };
}

export interface Replay {
  mode: 'learn' | 'coach' | 'real';
  questions: ReplayQuestion[];
  indicators: Signs;
  first: FirstResult;
}

/** As the candidate, also when the sign-in has run out while the report was open. */
async function call<R>(method: string, url: string, body?: unknown): Promise<R> {
  await ensureCandidate();
  try {
    return await request<R>(method, url, { body, role: 'candidate' });
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 401) throw e;
    setAuth(null, 'candidate');
    await ensureCandidate();
    return request<R>(method, url, { body, role: 'candidate' });
  }
}

const base = (sessionId: string) => `/api/buddy/coach/interviews/${encodeURIComponent(sessionId)}`;

export const reviewApi = {
  replay: (sessionId: string) => call<Replay>('GET', `${base(sessionId)}/replay`),
  stronger: (sessionId: string, questionId: string) => call<Stronger>('POST', `${base(sessionId)}/stronger`, { questionId }),
  retry: (sessionId: string, questionId: string, answer: string) =>
    call<Retry>('POST', `${base(sessionId)}/retry`, { questionId, answer }),
  transfer: (sessionId: string, questionId: string) => call<Transfer>('POST', `${base(sessionId)}/transfer`, { questionId }),
  answerTransfer: (sessionId: string, ref: string, answer: string) =>
    call<Transfer>('POST', `${base(sessionId)}/transfer/answer`, { ref, answer }),
  correct: (sessionId: string, answerId: number, text: string) =>
    call<{ scoreBefore: number | null; scoreAfter: number | null }>('POST', `${base(sessionId)}/correct`, { answerId, text }),
  reportQuestion: (ref: string, note: string) =>
    call<unknown>('POST', `/api/buddy/questions/${encodeURIComponent(ref)}/report`, { note }),
  /** The saved report, after a correction changed it. */
  report: async (sessionId: string) => (await api.mockInterview(sessionId)).feedback as unknown as FullReport,
};

export const replayKey = (sessionId: string) => ['blueprint-replay', sessionId];

export const isScore = (score: number | null | undefined): score is number => typeof score === 'number';
/** At most two decimals, without trailing zeros: 3.42, 3.5, 4. */
export const num = (score: number) => String(Math.round(score * 100) / 100);
