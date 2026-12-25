/** Bigger rooms (backend/buddy/api/rooms.py): project deep dive, company rounds and the Quality tab. */
import { ApiError, request, setAuth, type RequestOptions } from './client';
import type { Level, SectionKey } from './blueprint';
import { ensureCandidate } from '@/pages/local/practiceCandidate';

export interface TextFile {
  name: string;
  text: string;
}

export interface ProjectFact {
  kind: 'heading' | 'name' | 'tool' | 'number' | 'decision' | 'problem' | 'detail';
  text: string;
  file: string;
  line: number;
  /** A question can be built on this sentence. */
  asked: boolean;
}

export interface ProjectInput {
  files: TextFile[];
  notes: string;
  name: string;
}

export interface ProjectFound {
  name: string;
  facts: ProjectFact[];
  allFacts: number;
  skipped: { file: string; reason: string }[];
  hidden: { file: string; line: number; reason: string }[];
  ready: boolean;
  problem: string;
}

export interface ProjectStart extends ProjectInput {
  leaveOut: string[];
  launchId: string;
  consentSigned: boolean;
  role: string;
  level: Level;
  minutes: number;
  mode: 'coach' | 'real';
  startAt: string | null;
}

export interface Basis {
  key: 'official' | 'reports' | 'estimate' | 'own';
  label: string;
  sources: string[];
}

export interface RoundChoice {
  name: string;
  section: SectionKey;
  kind: string;
  minutes: number;
}

export interface RoundsOffer {
  company: string;
  rounds: (RoundChoice & { basis: Basis })[];
  note: string;
  checked: string | null;
}

export type RoundState = 'open' | 'scheduled' | 'ready' | 'missed' | 'running' | 'scoring' | 'failed' | 'done' | 'unclear';

export interface OpenRound {
  number: number;
  name: string;
  section: SectionKey;
  sectionLabel: string;
  minutes: number;
  basis: Basis;
  mark: number;
  state: RoundState;
  sessionId: string | null;
  startAt: string | null;
  /** Only there when every round has ended. */
  result: { performance: number | null; verdict: string; label: string } | null;
  passed: boolean | null;
}

export interface OpenRounds {
  company: string;
  role: string;
  roleLabel: string;
  level: Level;
  levelLabel: string;
  note: string;
  rounds: OpenRound[];
  done: number;
  count: number;
  total: {
    verdict: 'pass' | 'borderline' | 'not_yet' | 'not_enough_evidence';
    label: string;
    average: number | null;
    text: string;
    weakest: { number: number; name: string; performance: number; mark: number } | null;
  } | null;
}

export interface RoundsCreate {
  company: string;
  role: string;
  roleTitle: string;
  level: Level;
  resumeText: string;
  jdText: string;
  rounds: RoundChoice[];
}

/** null everywhere means: not measured in this period. */
export interface QualityNumbers {
  days: number;
  interviews: number;
  scoredAnswers: number | null;
  secondLook: { answers: number | null; share: number | null; differed: number | null; differedShare: number | null };
  transcript: { doubt: number | null; interviews: number; listenedAgain: number | null; differed: number | null; differedShare: number | null };
  backup: { turns: number | null; allTurns: number | null; share: number | null; smallModel: number | null };
  /** Points Buddy noticed while talking, against those the scorer found afterwards. */
  live: { points: number | null; share: number | null };
  repeated: { interviews: number | null; share: number | null };
  /** How far Buddy is from people, in points; empty until two people have scored the 40 answers. */
  people: { buddy: number | null; eachOther: number | null };
  silence: {
    replies: number | null;
    typicalMs: number | null;
    slowMs: number | null;
    worstMs: number | null;
    level: 'good' | 'slow' | 'too_slow' | null;
  };
  failed: { interviews: number | null; allInterviews: number | null; answers: number | null };
  badQuestions: { reports: number | null; questions: number | null; most: { question: string; reports: number }[] };
  labels: { bank: string; title: string; usable: number; total: number; labels: { key: string; label: string; count: number }[] }[];
}

/** Every call is made as the candidate, like in blueprint.ts. An expired sign-in is renewed once. */
async function call<R>(method: string, url: string, opts: RequestOptions = {}): Promise<R> {
  await ensureCandidate();
  try {
    return await request<R>(method, url, { ...opts, role: 'candidate' });
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 401) throw e;
    setAuth(null, 'candidate');
    await ensureCandidate();
    return request<R>(method, url, { ...opts, role: 'candidate' });
  }
}

const BASE = '/api/buddy/rooms';

export const roomsApi = {
  readProject: (body: ProjectInput) => call<ProjectFound>('POST', `${BASE}/project/read`, { body }),
  startProject: (body: ProjectStart) =>
    call<{ sessionId: string; warning: string | null }>('POST', `${BASE}/project/start`, { body }),
  offer: (company: string, role: string) => call<RoundsOffer>('GET', `${BASE}/rounds/offer`, { query: { company, role } }),
  rounds: () => call<OpenRounds | null>('GET', `${BASE}/rounds`),
  createRounds: (body: RoundsCreate) => call<OpenRounds>('POST', `${BASE}/rounds`, { body }),
  startRound: (number: number, startAt: string | null) =>
    call<{ sessionId: string; warning: string | null }>('POST', `${BASE}/rounds/${number}/start`, { body: { consentSigned: true, startAt } }),
  stopRounds: () => call<null>('DELETE', `${BASE}/rounds`),
  /** The monitoring page belongs to the admin. */
  quality: (days: number) => request<QualityNumbers>('GET', `${BASE}/quality`, { query: { days }, role: 'admin' }),
};
