/** SQL practice API (backend/buddy/api/sql_practice.py) and its cached catalog. */
import { useCallback, useEffect, useState } from 'react';
import { errorMessage, request } from '@/api/client';
import type { PracticeQuestion, PracticeTopic } from '@/pages/practice/types';

export const BASE = '/sql-practice';
const API = '/api/practice/sql';

export type Cell = string | number | null;

export interface SqlTable {
  name: string;
  type: string;
  columns: { name: string; type: string; pk: boolean }[];
  rowCount: number | null;
  /** First rows; only the original datasets carry them. */
  sample?: Cell[][];
}

export interface Dataset {
  id: string;
  label: string;
  blurb: string;
  tables: SqlTable[];
}

export interface SqlQuestion extends PracticeQuestion {
  dataset: string;
  /** The rows must come in the stated order. */
  ordered: boolean;
  expected: { columns: string[]; rows: Cell[][]; rowCount: number };
}

export interface SqlTopic extends PracticeTopic {
  questions: SqlQuestion[];
}

export interface Example {
  label: string;
  dataset: string;
  sql: string;
}

export interface Catalog {
  topics: SqlTopic[];
  datasets: Dataset[];
  examples: Example[];
}

export interface StatementResult {
  sql: string;
  columns: string[];
  rows: Cell[][];
  truncated: boolean;
  message: string | null;
}

export interface RunResult {
  results: StatementResult[];
  error: { message: string; statement: number; line: number } | null;
  elapsedMs: number;
}

export interface CheckResult {
  correct: boolean;
  where: 'sample' | 'hidden' | null;
  message: string;
  columns: string[];
  extra: Cell[][];
  missing: Cell[][];
  /** The query did not run at all. */
  error: boolean;
}

const MINUTES = { Easy: 10, Medium: 20, Hard: 30 };

type RawCatalog = Omit<Catalog, 'topics'> & {
  topics: Omit<SqlTopic, 'questions'>[];
  questions: Omit<SqlQuestion, 'minutes'>[];
};

let cached: Promise<Catalog> | null = null;

function loadCatalog(): Promise<Catalog> {
  cached ??= request<RawCatalog>('GET', `${API}/catalog`)
    .then(({ topics, questions, ...rest }) => ({
      ...rest,
      topics: topics.map((t) => ({
        ...t,
        questions: questions.filter((q) => q.topicId === t.id).map((q) => ({ ...q, minutes: MINUTES[q.difficulty] })),
      })),
    }))
    .catch((e: unknown) => {
      cached = null; // try again next time
      throw e;
    });
  return cached;
}

export function useCatalog() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    loadCatalog().then(setCatalog, (e: unknown) => setError(errorMessage(e)));
  }, []);
  useEffect(load, [load]);
  return { catalog, error, retry: load };
}

const post = <T,>(path: string, body: unknown) => request<T>('POST', `${API}/${path}`, { body });

export interface Workspace {
  dataset: string;
  workspaceId: string;
}
export type PlaygroundResult = RunResult & { tables: SqlTable[] };

export const sqlApi = {
  solution: (id: string) => request<{ sql: string }>('GET', `${API}/questions/${id}/solution`).then((r) => r.sql),
  run: (id: string, sql: string) => post<RunResult>(`questions/${id}/run`, { sql }),
  check: (id: string, sql: string) => post<CheckResult>(`questions/${id}/check`, { sql }),
  playgroundRun: (w: Workspace, sql: string) => post<PlaygroundResult>('playground/run', { ...w, sql }),
  playgroundTables: (w: Workspace) => post<PlaygroundResult>('playground/tables', w),
  playgroundReset: (w: Workspace) => post<PlaygroundResult>('playground/reset', w),
};
