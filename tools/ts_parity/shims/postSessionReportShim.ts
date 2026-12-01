// Parity shim: runs the ORIGINAL post-session evidence/report services
// (EvidenceExtractionService, ContradictionService, ReportAssemblerService,
// InterviewSummaryService, RoutingEngineService) against an in-memory fake
// database (one array per table), a canned LLM and a fake PromptStore, then
// returns the method result, every LLM/prompt call and the final table state.
import './postSessionReportShimSetup';
import 'reflect-metadata';
import { Container } from 'typedi';
import { EvidenceExtractionService } from 'server/services/alan/EvidenceExtractionService';
import { ContradictionService } from 'server/services/alan/ContradictionService';
import { ReportAssemblerService } from 'server/services/alan/ReportAssemblerService';
import { InterviewSummaryService } from 'server/services/alan/InterviewSummaryService';
import { RoutingEngineService } from 'server/services/alan/RoutingEngineService';

const noop = () => undefined;
const logger = { info: noop, warn: noop, error: noop, debug: noop };

const TABLES = [
  'sessions', 'turns', 'claims', 'evidence', 'contradictions', 'riskFlags',
  'timelineNodes', 'timelineIssues', 'trackScores', 'finalReports', 'summaries',
];
const SINGLE = new Set(['finalReports', 'summaries']);
const DATE_KEYS = ['startedAt', 'completedAt', 'endedAt', 'createdAt'];

const REPO_TABLE: Record<string, string> = {
  sessionRepo: 'sessions', turnRepo: 'turns', claimRepo: 'claims',
  evidenceRepo: 'evidence', contradictionRepo: 'contradictions',
  riskFlagRepo: 'riskFlags', timelineNodeRepo: 'timelineNodes',
  timelineIssueRepo: 'timelineIssues', trackScoreRepo: 'trackScores',
  finalReportRepo: 'finalReports', interviewSummaryRepo: 'summaries',
  summaryRepo: 'summaries',
};

const SERVICES: Record<string, [any, string]> = {
  evidence: [EvidenceExtractionService, 'extractEvidence'],
  contradiction: [ContradictionService, 'detectContradictions'],
  report: [ReportAssemblerService, 'assemble'],
  summary: [InterviewSummaryService, 'generate'],
  routing: [RoutingEngineService, 'decide'],
};

function hydrate(row: any): any {
  const r = { ...row };
  for (const k of DATE_KEYS) if (typeof r[k] === 'string') r[k] = new Date(r[k]);
  return r;
}

const matches = (row: any, crit: any) =>
  Object.keys(crit).every((k) => row[k] === crit[k]);

function makeRepo(db: Record<string, any[]>, table: string) {
  return {
    findById: async (id: string) => db[table].find((r) => r.id === id),
    findBySession: async (sid: string) =>
      SINGLE.has(table)
        ? db[table].find((r) => r.sessionId === sid)
        : db[table].filter((r) => r.sessionId === sid),
    find: async (opts: any) => db[table].filter((r) => matches(r, opts.where)),
    findOne: async (opts: any) => db[table].find((r) => matches(r, opts.where)),
    delete: async (crit: any) => {
      db[table] = db[table].filter((r) => !matches(r, crit));
    },
    create: (o: any) => ({ ...o }),
    save: async (x: any) => {
      for (const r of Array.isArray(x) ? x : [x]) db[table].push(r);
      return x;
    },
    update: async (crit: any, vals: any) => {
      for (const r of db[table]) if (matches(r, crit)) Object.assign(r, vals);
    },
  };
}

export async function runService(input: any): Promise<any> {
  Container.set('LoggerService', logger);
  const db: Record<string, any[]> = {};
  for (const t of TABLES) db[t] = (input.tables[t] || []).map(hydrate);
  const llm = [...(input.llm || [])];
  const out: any = { brainCalls: [], promptCalls: [] };
  const brain = {
    call: async (args: any) => {
      out.brainCalls.push(args);
      const t = llm.shift();
      if (t && typeof t === 'object' && t.__throw__) throw new Error(t.__throw__);
      return { text: t, usage: { inputTokens: 3, outputTokens: 4 }, latencyMs: 7, model: args.model };
    },
  };
  const promptStore = {
    getSystemPromptWithModel: async (key: string, tc: any) => {
      out.promptCalls.push([key, tc]);
      return { content: 'SYS:' + key, modelName: 'model-x', promptId: 'pid-' + key, version: '1' };
    },
  };
  const [Cls, method] = SERVICES[input.service];
  // Constructors resolve repositories via the (stubbed) getRepository, so
  // build off the prototype and inject the fakes the methods read.
  const p: any = Object.create(Cls.prototype);
  p.brain = brain;
  p.promptStore = promptStore;
  p.logger = logger;
  for (const [prop, table] of Object.entries(REPO_TABLE)) p[prop] = makeRepo(db, table);
  try {
    out.result = await p[method](input.sessionId);
  } catch (e: any) {
    out.error = String((e && e.message) || e);
  }
  out.tables = db;
  return JSON.parse(JSON.stringify(out));
}
