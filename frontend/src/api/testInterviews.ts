/** The interviews Buddy had with made-up candidates in its own tests. */
import { request } from './client';

export interface TestInterview {
  name: string;
  title: string;
  candidate: string;
  sections: string[];
  level: string;
  mode: string;
  answers: number;
  minutes: number | null;
  verdict: string | null;
  result: string | null;
  score: number | null;
  finishedAt: string;
}

export interface TestRun {
  run: string;
  about: string;
  date: string;
  interviews: TestInterview[];
}

export interface TestLine {
  buddy: string;
  candidate: string;
  section: string;
  skill: string;
  /** Set where a new prepared question starts. */
  question: string | null;
  points: string[];
  /** The points Buddy saw in this answer. */
  shown: string[];
  seconds: number | null;
}

export interface TestInterviewDetail extends TestInterview {
  run: string;
  lines: TestLine[];
  goodbye: string;
  why: string[];
  scores: { section: string; score: number | null; items: { label: string; score: number | null; quote: string; reason: string }[] }[];
}

const BASE = '/api/admin/buddy/test-interviews';

export const testInterviewsApi = {
  runs: () => request<TestRun[]>('GET', BASE, { role: 'admin' }),
  one: (run: string, name: string) =>
    request<TestInterviewDetail>('GET', `${BASE}/${encodeURIComponent(run)}/${encodeURIComponent(name)}`, { role: 'admin' }),
};
