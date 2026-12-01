import { getToken, request } from '@/api/client';

export interface Version {
  revision: number;
  createdAt: string;
  summary: string;
  text: string;
  provenance: Record<string, { source: string; revision: number; confirmed: boolean; lineId: string }>;
  workLines: { lineId: string; line: number; text: string }[];
}

export interface Resume {
  id: string;
  name: string;
  format: string | null;
  revision: number;
  updatedAt: string;
  originalAvailable: boolean;
  version: Version;
  jobs?: Job[];
}

export interface Score {
  score: number | null;
  coverage: number;
  evaluated?: number;
  applicable?: number;
}

export interface Evidence {
  id: string;
  line: number;
  section: string;
  text: string;
  heading: boolean;
  page: number | null;
}

export interface Check {
  id: string;
  name: string;
  category: string;
  rating: number | null;
  status: 'passed' | 'improve' | 'critical' | 'unknown' | 'failed' | 'not_applicable';
  evidence: string[];
  finding: string;
  recommendation: string;
}

export interface AtsReport extends Score {
  checks: Check[];
  evidenceSpans?: Evidence[];
  parser: string | null;
  comparisonParser?: string | null;
  extractedText: string;
  comparisonText?: string;
  headerFooterText?: string;
  ocrPages?: number[];
  unreadablePages?: number[];
  fields: { name?: string; email?: string[]; phone?: string[]; sections?: string[] };
}

export interface Requirement {
  id: string;
  text: string;
  priority: 'required' | 'responsibility' | 'preferred';
  status: string;
  evidence: string[];
  reason: string;
}

export interface MarketSnapshot {
  id: string;
  name: string;
  data: { asOf: string; location: string; level: string; jobCount: number; employerCount: number };
}

export interface MarketReport {
  name: string;
  asOf: string;
  location: string;
  level: string;
  jobCount: number;
  employerCount: number;
  score: number | null;
  skills: { skill: string; frequency: number; evidence: string[]; status: string }[];
}

export interface Report {
  revision: number;
  quality: Score & { breakdown: Record<string, Score> };
  checks: Check[];
  spans: Evidence[];
  ats: AtsReport;
  jobMatch: (Score & { requirements: Requirement[]; requiredGaps: number }) | null;
  market: MarketReport | null;
  bulletFeedback: { lineId: string; rating: number; question: string }[];
  deterministicOnly: boolean;
  rubric: string;
  target: { role: string; level: string; locale: string };
  options?: Omit<AnalysisOptions, 'revision'>;
}

export interface Suggestion {
  id: string;
  lineId: string;
  original: string;
  proposal: string | null;
  question: string;
  status: 'supported' | 'confirmation_required' | 'blocked' | 'unavailable';
  dismissed?: boolean;
}

export interface Job {
  id: string;
  kind: 'analysis' | 'rewrite';
  revision: number;
  status: 'waiting' | 'active' | 'completed' | 'failed' | 'cancelled';
  error: string | null;
  result: Report | { revision: number; suggestions: Suggestion[] } | null;
}

export interface AnalysisOptions {
  revision: number;
  role: string;
  level: string;
  locale: string;
  jd: string;
  challengeId?: number;
  snapshotId?: string;
  semantic: boolean;
  force?: boolean;
}

const path = (id: string) => `/api/resumes/${id}`;

export const resumeApi = {
  list: () => request<Omit<Resume, 'version'>[]>('GET', '/api/resumes'),
  get: (id: string) => request<Resume>('GET', path(id)),
  upload: (file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return request<Resume>('POST', '/api/resumes', { formData });
  },
  create: (body: { name: string; text: string; confirmed: boolean }) => request<Resume>('POST', '/api/resumes/new', { body }),
  remove: (id: string) => request<void>('DELETE', path(id)),
  report: (id: string, revision: number) => request<Report | null>('GET', `${path(id)}/report`, { query: { revision } }),
  ats: (id: string) => request<AtsReport>('GET', `${path(id)}/ats`),
  analyze: (id: string, body: AnalysisOptions) => request<Job>('POST', `${path(id)}/analyze`, { body }),
  rewrite: (id: string, body: { revision: number; lineIds: string[]; semantic: boolean; force?: boolean }) => request<Job>('POST', `${path(id)}/rewrite`, { body }),
  dismiss: (id: string, runId: string, lineId: string) => request<Job>('POST', `${path(id)}/rewrite/${runId}/${lineId}/dismiss`),
  job: (id: string) => request<Job>('GET', `/api/resume-jobs/${id}`),
  cancel: (id: string) => request<Job>('POST', `/api/resume-jobs/${id}/cancel`),
  save: (id: string, body: { revision: number; text: string; confirmed: boolean; suggestionIds: string[] }) => request<Resume>('PATCH', `${path(id)}/content`, { body }),
  validate: (id: string, body: { revision: number; text: string }, signal: AbortSignal) =>
    request<{ requiresConfirmation: boolean; checks: Check[]; changedLines: { lineId: string; text: string }[] }>('POST', `${path(id)}/validate`, { body, signal }),
  versions: (id: string, page = 0) => request<Omit<Version, 'text' | 'provenance' | 'workLines'>[]>('GET', `${path(id)}/versions`, { query: { page } }),
  compare: (id: string, before: number, after: number) => request<{ diff: string; comparable: boolean; scores: ({ quality: number | null; ats: number | null; jobMatch: number | null } | null)[] }>('GET', `${path(id)}/versions/compare`, { query: { before, after } }),
  restore: (id: string, revision: number, target: number) => request<Resume>('POST', `${path(id)}/versions/restore`, { body: { revision, target } }),
  snapshots: () => request<MarketSnapshot[]>('GET', '/api/resume-market'),
  importSnapshot: (body: unknown) => request<MarketSnapshot>('POST', '/api/resume-market', { body }),
};

export async function downloadResume(resume: Resume, format: 'original' | 'pdf' | 'docx', template: string) {
  const token = getToken();
  const headers = new Headers(token ? { Authorization: `Bearer ${token}` } : undefined);
  if (format !== 'original') headers.set('Content-Type', 'application/json');
  const response = await fetch(`${path(resume.id)}/${format === 'original' ? 'original' : 'export'}`, {
    method: format === 'original' ? 'GET' : 'POST', headers,
    body: format === 'original' ? undefined : JSON.stringify({ revision: resume.revision, format, template }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.message || 'Download failed.');
  }
  const attachment = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = attachment;
  link.download = format === 'original' ? resume.name : `${resume.name.replace(/\.[^.]+$/, '')}-v${resume.revision}.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(attachment), 1000);
}
