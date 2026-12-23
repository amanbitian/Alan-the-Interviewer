/** Live question research (backend/buddy/api/research.py). */
import { request } from './client';

export interface ResearchStatus {
  liveEnabled: boolean;
  /** True only while a live run is in progress. */
  online: boolean;
  searxng: string;
  dockerInstalled: boolean;
  ddgsInstalled: boolean;
}

export interface ResearchRun {
  runId: string;
  company: string;
  role: string;
  status: 'queued' | 'running' | 'done' | 'failed';
  backend: 'searxng' | 'ddgs' | null;
  pagesRead: number;
  questionsFound: number;
  questionsNew: number;
  error: string | null;
  log: { at: string; msg: string }[];
  startedAt: string | null;
  finishedAt: string | null;
  createdAt: string | null;
}

export interface TrendingQuestion {
  id: string;
  company: string;
  role: string;
  question: string;
  roundType: string;
  topic: string | null;
  difficulty: string;
  mentions: number;
  sources: { url: string; title: string; fetchedAt: string }[];
  hidden: boolean;
  lastSeenAt: string | null;
}

export interface ResearchTarget {
  company: string;
  role: string;
  questions: number;
  lastSeenAt: string | null;
}

const admin = { role: 'admin' as const };

export const researchApi = {
  status: () => request<ResearchStatus>('GET', '/api/admin/research/status', admin),
  start: (body: { company: string; role: string; count: number; live: true }) =>
    request<ResearchRun>('POST', '/api/admin/research/runs', { ...admin, body }),
  runs: () => request<ResearchRun[]>('GET', '/api/admin/research/runs', admin),
  run: (id: string) => request<ResearchRun>('GET', `/api/admin/research/runs/${encodeURIComponent(id)}`, admin),
  questions: (company?: string, role?: string) =>
    request<TrendingQuestion[]>('GET', '/api/admin/research/questions', { ...admin, query: { company, role } }),
  setHidden: (id: string, hidden: boolean) =>
    request<TrendingQuestion>('POST', `/api/admin/research/questions/${encodeURIComponent(id)}/hidden`, {
      ...admin,
      body: { hidden },
    }),
  targets: () => request<ResearchTarget[]>('GET', '/api/admin/research/targets', admin),
};
