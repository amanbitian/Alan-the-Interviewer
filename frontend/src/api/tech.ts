/** Buddy Tech API (backend/buddy/api/buddy_tech.py). */
import { request } from './client';
import type { BuddyTurn } from './types';

export type TechLanguage = 'python' | 'javascript' | 'sql';

export interface TechVisibleTest {
  idx: number;
  args: unknown[];
  expected: unknown;
}

export interface TechPublicProblem {
  id: string;
  kind: 'coding' | 'design' | 'behavioral' | 'discussion';
  title: string;
  statement: string;
  constraints: string[];
  examples: { input: string; output: string }[];
  functionName: string | null;
  params: string[];
  starterCode: Partial<Record<TechLanguage, string>>;
  visibleTests: TechVisibleTest[];
  /** Languages this problem accepts (SQL problems: ['sql']). */
  languages?: TechLanguage[];
  /** SQL problems: the tables (CREATE TABLE statements). */
  schema?: string | null;
}

export interface TechRunSummary {
  passed: number;
  failed: number;
  total: number;
  errorKind: string | null;
}

export interface TechState {
  sessionId: string;
  started: boolean;
  done: boolean;
  targetLevel: string;
  format: string;
  languages: TechLanguage[];
  /** Speak a short neutral filler when a reply takes longer than ~0.9 s. */
  fillerAck?: boolean;
  interviewMinutesLeft: number;
  sections: { sectionId: string; type: string; minutes: number; title: string | null }[];
  current: {
    index: number;
    sectionId: string;
    type: string;
    phase: string;
    quiet: boolean;
    minutes: number;
    minutesLeft: number;
    editor: boolean;
    problem: TechPublicProblem | null;
    /** Editor languages for this section's problem. */
    languages?: TechLanguage[];
    language: TechLanguage | null;
    code: string | null;
    hintsUsed: number;
    lastRun: TechRunSummary | null;
  };
}

export interface TechCaseResult {
  idx: number;
  passed: boolean;
  category: string;
  visible: boolean;
  runtimeMs: number;
  error: string | null;
  args: unknown[] | null;
  expected: unknown;
  actual: unknown;
  stdout: string;
}

export interface TechRunResult {
  passed: number;
  failed: number;
  total: number;
  errorKind: string | null;
  error: string | null;
  runtimeMs: number;
  results: TechCaseResult[];
}

export interface TechTickResponse {
  turn: BuddyTurn | null;
  state: TechState;
}

export const techApi = {
  state: (sessionId: string) => request<TechState>('GET', `/api/buddy/sessions/${sessionId}/tech/state`, { role: 'candidate' }),
  tick: (
    sessionId: string,
    body: { typing: boolean; speaking: boolean; alanSpeaking: boolean; lastTypingAt?: number; lastSpeechAt?: number }
  ) => request<TechTickResponse>('POST', `/api/buddy/sessions/${sessionId}/tech/tick`, { body, role: 'candidate' }),
  snapshot: (
    sessionId: string,
    body: { sectionId: string; language: TechLanguage; code: string; pasteChars: number; keystrokes: number; reason?: string }
  ) => request<{ seq: number; stored: boolean }>('POST', `/api/buddy/sessions/${sessionId}/tech/snapshot`, { body, role: 'candidate' }),
  run: (sessionId: string, body: { sectionId: string; language: TechLanguage; code: string }) =>
    request<TechRunResult>('POST', `/api/buddy/sessions/${sessionId}/tech/run`, { body, role: 'candidate' }),
  hint: (sessionId: string) => request<TechTickResponse>('POST', `/api/buddy/sessions/${sessionId}/tech/hint`, { role: 'candidate' }),
  /** "I'm finished" while coding (same as saying it). */
  done: (sessionId: string) => request<TechTickResponse>('POST', `/api/buddy/sessions/${sessionId}/tech/done`, { role: 'candidate' }),

  // reviewer / admin
  review: (sessionId: string) => request<TechReview>('GET', `/api/buddy/review/sessions/${sessionId}/tech`, { role: 'admin' }),
  problems: () => request<TechBankProblem[]>('GET', '/api/admin/tech/problems', { role: 'admin' }),
  problem: (id: string) => request<TechBankProblem & { tests: TechBankTest[] }>('GET', `/api/admin/tech/problems/${id}`, { role: 'admin' }),
  saveProblem: (id: string, body: Record<string, unknown>) =>
    request<TechBankProblem>('PUT', `/api/admin/tech/problems/${id}`, { body, role: 'admin' }),
  verifyProblem: (id: string) =>
    request<{ ok: boolean; note?: string; results?: Record<string, { passed: number; total: number; errorKind: string | null; error: string | null; runtimeMs: number }> }>(
      'POST',
      `/api/admin/tech/problems/${id}/verify`,
      { role: 'admin' }
    ),
  setProblemStatus: (id: string, status: 'draft' | 'approved' | 'retired') =>
    request<{ id: string; status: string }>('POST', `/api/admin/tech/problems/${id}/status`, { body: { status }, role: 'admin' }),
  config: () => request<TechConfigReference>('GET', '/api/admin/tech/config', { role: 'admin' }),
};

export interface TechBankTest {
  idx: number;
  args: unknown;
  expected: unknown;
  visible: boolean;
  category: string;
  weight: number;
}

export interface TechBankProblem {
  id: string;
  kind: string;
  title: string;
  statement: string;
  constraints: string[];
  examples: { input: string; output: string }[];
  difficulty: number;
  topics: string[];
  levels: string[];
  expectedMinutes: number;
  optimalComplexity: { time?: string; space?: string };
  clarifications: { q: string; a: string; keywords?: string[] }[];
  hintLadder: string[];
  followUps: { id?: string; spoken: string; escalation: number; expectedAnswer?: string }[];
  rubricAnchors: Record<string, Record<string, string>>;
  pitfalls: string[];
  signature: Record<string, unknown>;
  starterCode: Record<string, string>;
  referenceSolution?: Record<string, string>;
  extra: Record<string, unknown>;
  status: string;
  exposureCount: number;
  visibleTests?: number;
  hiddenTests?: number;
}

export interface TechConfigReference {
  levels: { id: string; label: string; difficulty: number }[];
  formats: Record<string, { type: string; minutes: number; count?: number }[]>;
  languages: string[];
  sectionKinds: string[];
  hintPenalty: Record<string, number>;
  barTable: Record<string, [number, string][]>;
  example: Record<string, unknown>;
}

export interface TechEvidence {
  ref: string;
  quote: string;
}

export interface TechReviewSection {
  sectionId: string;
  type: string;
  minutes: number;
  problemId: string;
  problemTitle: string;
  language: string | null;
  ratings: Record<string, number>;
  final: Record<string, number>;
  weighted: number | null;
  evidence: Record<string, TechEvidence[]>;
  rationale: Record<string, string>;
  rules: { rule: string; dimension?: string; from?: number; to?: number; penalty?: number }[];
  hints: { level: number; trigger: string; at: string }[];
  hiddenPassRate: number | null;
  largeFailed: boolean;
  visibleRuns: number;
  phaseTimes: Record<string, number>;
  strengths: string[];
  concerns: string[];
  finalCode: string;
  keyPoints?: { covered: string[]; missed: string[] };
}

export interface TechReview {
  plan: { targetLevel: string; format: string; durationMinutes: number; llmPolished: boolean; sections: Record<string, unknown>[] };
  decision: {
    hireLevel: string;
    hireLevelLabel: string;
    targetLevel: string;
    weightedScore: number;
    dimensionScores: Record<string, number>;
    rulesApplied: Record<string, unknown>[];
    feedback: {
      reviewerSummary?: string;
      dimensionNotes?: Record<string, string>;
      candidateFeedback?: { strengths: string[]; growthAreas: string[] } | null;
      source?: string;
    };
    provenance: { llm: boolean; fallbacks: string[]; incomplete?: string[] };
  } | null;
  report: {
    sections: TechReviewSection[];
    integrityObservations: { type: string; evidence: string; reviewerOnly?: boolean }[];
    redFlags: string[];
    gradingStatus?: 'graded' | 'ungraded';
    gradingProvenance?: { missingRatings?: string[]; runnerUnavailable?: string[]; incomplete?: string[] };
  } | null;
  snapshots: {
    sectionId: string;
    seq: number;
    language: string;
    code: string;
    reason: string;
    charsChanged: number;
    pasteChars: number;
    observer: Record<string, unknown> | null;
    at: string;
  }[];
  runs: { sectionId: string; kind: string; passed: number; failed: number; total: number; passRate: number; errorKind: string | null; error: string | null; runtimeMs: number; at: string }[];
  hints: { sectionId: string; level: number; trigger: string; utterance: string; penalty: number; verbatim: boolean; at: string }[];
  timeline: { event: string; payload: Record<string, unknown> | null; at: string }[];
}
