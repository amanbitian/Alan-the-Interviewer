/** Blueprint interviews (backend/buddy/services/buddy/blueprint): setup, scheduling, code workspace and report. */
import { ApiError, request, setAuth, type RequestOptions } from './client';
import { ensureCandidate } from '@/pages/local/practiceCandidate';

export type SectionKey = 'coding' | 'design' | 'case_study' | 'projects' | 'skills' | 'behaviour';
export type Difficulty = 'easy' | 'medium' | 'hard';
export type Level = 'junior' | 'mid' | 'senior';
export type InputCase = 'resume' | 'resume_jd' | 'role' | 'jd';
export type QuestionSource = 'company' | 'random' | 'blind75' | 'blind150' | 'topics';

/** Learn teaches one idea without a score, Coach helps and uses the skill map, Real is like the real thing. */
export type InterviewMode = 'learn' | 'coach' | 'real';
/** Empty: the usual style of the profile. */
export type InterviewerStyle = '' | 'mentor' | 'senior' | 'sceptic' | 'manager';

/** Something the skill map or Pre Buddy wants asked. */
export interface FocusTopic {
  concept: string;
  family?: string;
  reason?: string;
  /** Only for the screen. */
  label?: string;
}

export interface SectionChoice {
  section: SectionKey;
  difficulty: Difficulty;
  /** Case type or design topic; null means Buddy picks one. */
  choice: string | null;
}

export interface BlueprintSetup {
  mode: 'practice' | 'hiring';
  inputCase: InputCase;
  resumeText: string;
  jdText: string;
  role: string;
  roleTitle: string;
  topic: string;
  level: Level;
  company: string | null;
  companyName: string;
  companyGroup: string;
  durationMinutes: number;
  questionSource: QuestionSource;
  codingTopics: string[];
  difficulty: Difficulty;
  /** Only the sections that are on; empty lets the company or role decide. */
  sections: SectionChoice[];
  interviewMode: InterviewMode;
  interviewerStyle: InterviewerStyle;
  /** Nothing about this interview is used from or written to the memory. */
  noMemory: boolean;
  focus: FocusTopic[];
  /** The Pre Buddy task this interview belongs to. */
  prepTask: string;
}

export interface Option {
  key: string;
  label: string;
}

export type TopicCounts = Record<string, Record<Difficulty, number>>;

export interface BlueprintOptions {
  roles: Option[];
  companies: (Option & { group: string; style: string; aiRule: string })[];
  groups: Option[];
  sections: { key: SectionKey; label: string; minMinutes: number; help: string }[];
  topics: Option[];
  counts: Partial<Record<QuestionSource, TopicCounts>>;
  caseTypes: Option[];
  designTopics: { id: string; label: string }[];
  durations: number[];
  /** The hiring feature switch; off unless an admin turned it on. */
  hiring?: boolean;
}

export interface BlueprintPreview {
  errors: { field: string; message: string }[];
  warnings: string[];
  sections: { section: SectionKey; label: string; difficulty: Difficulty; minutes: number; questions: number }[];
  suggested: SectionChoice[];
  dropped: { section: SectionKey; label: string; reason: string }[];
  basis: { label: string; sources: string[] } | null;
  style: string;
  totalMinutes: number;
  roleGuess: { role: string; label: string } | null;
  levelNeeded: Difficulty;
}

export interface UpcomingInterview {
  sessionId: string;
  title: string;
  startAt: string;
  durationMinutes: number;
  state: 'scheduled' | 'open' | 'missed';
}

export interface ProgressPoint {
  sessionId: string;
  at: string;
  title: string;
  performance: number | null;
  difficulty: Difficulty;
  sections: Partial<Record<SectionKey, number | null>>;
}

export interface Preflight {
  ready: boolean;
  checks: { name: string; ok: boolean; message: string }[];
}

export interface CodeRunResult {
  passed: number;
  total: number;
  error: string | null;
  cases: { name: string; passed: boolean; input: unknown; expected: unknown; actual: unknown; error: string | null }[];
}

export interface CodeProblem {
  id: string;
  title: string;
  statement: string;
  constraints: string[];
  examples: { input: string; output: string }[];
  functionName: string | null;
  params: string[];
  languages: string[];
  starterCode: Record<string, string>;
  schema: string | null;
}

export interface CodeWorkspace {
  active: boolean;
  /** Section of the open question. */
  section?: SectionKey | 'closing' | null;
  problem: CodeProblem | null;
  language: string;
  code: string;
  lastRun: CodeRunResult | null;
}

export interface ReportPoint {
  feedback: string;
  question: string;
  answer: string;
}

/** The report of a Learn interview: `mode` is "learn", and there is no result. */
export interface LearnReport {
  kind: 'blueprint';
  mode: 'learn';
  title: string;
  answerCount: number;
  lessons: {
    concept: string;
    label: string;
    question: string;
    idea: string;
    explained: string[];
    stillOpen: string[];
    problem: { question: string; solved: string[]; missing: string[]; answered: boolean } | null;
    hints: number;
    explanations: number;
    finished: boolean;
    pages: { page: string; path: string }[];
  }[];
  nextStep: string;
}

export interface BlueprintReport {
  kind: 'blueprint';
  difficulty?: Difficulty;
  answerCount: number;
  result: {
    verdict: 'pass' | 'borderline' | 'not_yet' | 'not_enough_evidence' | 'feedback_only';
    label: string;
    performance: number | null;
    maxScore: number;
    levelShown: Difficulty | null;
    levelNeeded: Difficulty;
    readiness: 'ready' | 'nearly' | 'not_yet' | 'unknown';
    early: boolean;
    why: string[];
  };
  parts: { key: string; label: string; score: number | null; weight: number }[];
  sections: {
    section: SectionKey;
    label: string;
    difficulty: Difficulty;
    score: number | null;
    answered: boolean;
    hints: number;
    explanations: number;
    items: { label: string; score: number | null; quote: string; reason: string; asked?: boolean }[];
  }[];
  skills: {
    skill: string;
    mustHave: boolean;
    status: 'not_assessed' | 'missing' | 'claimed' | 'partial' | 'demonstrated' | 'contradicted' | 'uncertain';
    quote: string;
    score: number | null;
  }[];
  strengths: ReportPoint[];
  improvements: ReportPoint[];
  fixes: {
    title: string;
    why: string;
    question: string;
    quote: string;
    missing: string;
    better: string;
    study: { label: string; path: string }[];
  }[];
  speaking: {
    answers: number;
    averageWords: number | null;
    wordsPerMinute: number | null;
    fillers: number | null;
    notes: string[];
  } | null;
  next: { label: string; setup: Partial<BlueprintSetup> } | null;
  extraRound: { available: boolean; skill: string | null; done: boolean } | null;
  notAssessed: string[];
  truthNotes: string[];
  nextStep: string;
}

/**
 * Every call is made as the candidate, also from the start screen, which sits
 * among the admin pages. An expired sign-in is renewed once.
 */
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

const BASE = '/api/buddy/blueprint';
const interview = (id: string) => `${BASE}/interviews/${encodeURIComponent(id)}`;
const workspace = (id: string) => `/api/buddy/mock-interviews/${encodeURIComponent(id)}/workspace`;

export const blueprintApi = {
  options: () => call<BlueprintOptions>('GET', `${BASE}/options`),
  counts: (company: string) => call<TopicCounts>('GET', `${BASE}/counts`, { query: { company } }),
  preview: (setup: BlueprintSetup, signal?: AbortSignal) =>
    call<BlueprintPreview>('POST', `${BASE}/preview`, { body: { setup }, signal }),
  create: (body: { launchId: string; consentSigned: boolean; setup: BlueprintSetup; startAt: string | null }) =>
    call<{ sessionId: string; warning?: string | null }>('POST', `${BASE}/interviews`, { body }),
  upcoming: () => call<UpcomingInterview[]>('GET', `${BASE}/upcoming`),
  reschedule: (sessionId: string, startAt: string | null) =>
    call<unknown>('POST', `${interview(sessionId)}/reschedule`, { body: { startAt } }),
  cancel: (sessionId: string) => call<unknown>('POST', `${interview(sessionId)}/cancel`),
  extraRound: (sessionId: string, launchId: string) =>
    call<{ sessionId: string }>('POST', `${interview(sessionId)}/extra-round`, { body: { launchId } }),
  progress: () => call<ProgressPoint[]>('GET', `${BASE}/progress`),
  preflight: () => call<Preflight>('GET', `${BASE}/preflight`),
  /** Text of a PDF, .docx, .txt or .md file. The file is not stored. */
  documentText: (file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return call<{ filename: string; text: string; chars: number }>('POST', '/api/local/documents/extract_text', { formData });
  },
  workspace: (sessionId: string) => call<CodeWorkspace>('GET', workspace(sessionId)),
  runCode: (sessionId: string, body: { language: string; code: string; problemId?: string }) =>
    call<CodeRunResult>('POST', `${workspace(sessionId)}/run`, { body }),
  saveCode: (sessionId: string, body: { language: string; code: string; problemId?: string }) =>
    call<{ ok: boolean }>('POST', `${workspace(sessionId)}/save`, { body }),
};
