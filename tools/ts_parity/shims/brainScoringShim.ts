// Parity shim: runs the ORIGINAL BrainScoringPipeline.run() against an
// in-memory fake database (one array per table) and canned collaborator
// outcomes (Scorer / M5ClaimScorer / M5LightweightScorer / CxScorer and the
// M5 v4 FraudStackPipeline: gates, Tier 4 outcome, Location v2 outcome,
// scorecard), with the REAL deterministic identity / liveness scorers,
// M5Aggregator, M5TieredRules, LocationSignals, CounterRules, FraudStackRules,
// ScorecardPostProcess, Tier4Compact and TranscriptPairs. Returns every
// collaborator call (args deep-copied at call time), the Mixpanel payload,
// the thrown error and the final table state.
//
// `canon` parses raw collaborator payloads through the TS zod schemas so the
// Python test can hand both sides the exact post-parse objects.
import 'reflect-metadata';
import { Container } from 'typedi';
import { BrainScoringPipeline } from 'server/services/alan/BrainScoringPipeline';
import { IdentityConsistencyScorer } from 'server/services/alan/brain/scoring/IdentityConsistencyScorer';
import { LivenessScorer } from 'server/services/alan/brain/scoring/LivenessScorer';
import { M5ClaimScorerOutputSchema } from 'server/services/alan/brain/types/claimScore';
import { M5OutputSchema, CandidateExperienceSchema } from 'server/services/alan/brain/types/score';
import { M5LightweightOutputSchema } from 'server/services/alan/brain/M5LightweightScorer';

const noop = () => undefined;
const logger = { info: noop, warn: noop, error: noop, debug: noop };

const SCHEMAS: Record<string, any> = {
  claimScorer: M5ClaimScorerOutputSchema,
  m5: M5OutputSchema,
  lightweight: M5LightweightOutputSchema,
  cx: CandidateExperienceSchema,
};

export function canon(kind: string, raw: any): any {
  const r = SCHEMAS[kind].safeParse(raw);
  return r.success ? r.data : { __invalid__: true, issues: r.error.issues };
}

const clone = (x: any) => (x === undefined ? null : JSON.parse(JSON.stringify(x)));

function matches(row: any, crit: any): boolean {
  return Object.keys(crit).every((k) => {
    const c = crit[k];
    if (c && typeof c === 'object' && c.__op === 'in') return c.value.includes(row[k]);
    return row[k] === c;
  });
}

function sorted(rows: any[], order: any): any[] {
  if (!order) return rows;
  const [[key, dir]] = Object.entries(order) as Array<[string, string]>;
  const sign = dir === 'DESC' ? -1 : 1;
  return [...rows].sort((a, b) => (a[key] < b[key] ? -sign : a[key] > b[key] ? sign : 0));
}

function makeRepo(db: Record<string, any[]>, table: string) {
  return {
    find: async (opts: any) => {
      const rows = sorted(db[table].filter((r) => matches(r, opts.where)), opts.order);
      return opts.take ? rows.slice(0, opts.take) : rows;
    },
    findOne: async (opts: any) => db[table].find((r) => matches(r, opts.where)),
    delete: async (crit: any) => {
      db[table] = db[table].filter((r) => !matches(r, crit));
    },
    create: (o: any) => ({ ...o }),
    save: async (x: any) => {
      for (const r of Array.isArray(x) ? x : [x]) if (!db[table].includes(r)) db[table].push(r);
      return x;
    },
    update: async (crit: any, vals: any) => {
      for (const r of db[table]) if (matches(r, crit)) Object.assign(r, vals);
    },
  };
}

export async function runPipeline(input: any): Promise<any> {
  Container.set('LoggerService', logger);
  const t = input.tables;
  const db: Record<string, any[]> = {
    sessions: (t.sessions || []).map((s: any) => ({
      ...s,
      startedAt: s.startedAt ? new Date(s.startedAt) : null,
    })),
    submits: t.submits || [],
    turns: t.turns || [],
    evaluations: t.evaluations || [],
    plans: t.plans || [],
    snapshots: t.snapshots || [],
    claims: t.claims || [],
    liveness: t.liveness || [],
    audit: t.audit || [],
    jobDetails: t.jobDetails || [],
    trackScores: t.trackScores || [],
    finalReports: t.finalReports || [],
    riskFlags: t.riskFlags || [],
  };
  const out: any = { calls: [], mp: [] };
  const llm = input.llm;
  const canned = (name: string, key: string) => async (args: any) => {
    out.calls.push([name, clone(args)]);
    const r = llm[key];
    if (r && r.__throw__ !== undefined) throw new Error(r.__throw__);
    return clone(r);
  };

  const p: any = Object.create(BrainScoringPipeline.prototype);
  p.logger = logger;
  p.mp = { track: (ev: string, sid: string, props: any) => out.mp.push([ev, sid, clone(props)]) };
  p.identityScorer = new IdentityConsistencyScorer();
  p.livenessScorer = new LivenessScorer();
  p.scorer = { score: canned('scorer.score', 'scorer') };
  p.claimScorer = { score: canned('claimScorer.score', 'claimScorer') };
  p.cxScorer = { score: canned('cxScorer.score', 'cx') };
  p.lightweightScorer = {
    resolvePrompt: async (tc: any) => {
      out.calls.push(['lightweightScorer.resolvePrompt', tc]);
      return clone(llm.lightweightPrompt);
    },
    score: canned('lightweightScorer.score', 'lightweight'),
  };
  p.fraudStack = {
    resolveGates: async (tc: any) => {
      out.calls.push(['fraudStack.resolveGates', tc]);
      return clone(llm.fraudGates);
    },
    // Both layers settle to their canned outcome (null = unavailable), exactly
    // as the real handle does; the call records what the pipeline handed over.
    start: (args: any) => {
      out.calls.push([
        'fraudStack.start',
        { sessionId: args.session.id, gates: clone(args.gates), transcriptPairs: clone(args.transcriptPairs) },
      ]);
      return {
        gates: args.gates,
        tier4: Promise.resolve(clone(llm.tier4)),
        locationV2: Promise.resolve(clone(llm.locationV2)),
      };
    },
    writeScorecard: async (args: any, resolved: any) => {
      out.calls.push(['fraudStack.writeScorecard', clone(args), clone(resolved)]);
      const r = llm.scorecard;
      if (r && r.__throw__ !== undefined) throw new Error(r.__throw__);
      return clone(r);
    },
  };

  const sessionRepo = makeRepo(db, 'sessions');
  p.sessionRepo = {
    ...sessionRepo,
    findOne: async (opts: any) => {
      const s = db.sessions.find((r) => matches(r, opts.where));
      if (!s) return undefined;
      // relations: ['challengeSubmit'] — joined on submit_id.
      const sub = db.submits.find((x) => x.submitId === s.submitId);
      return { ...s, challengeSubmit: sub };
    },
  };
  // An unordered turn query is served off the (session_id, sequence_num)
  // unique index in both MySQL and SQLite, so it comes back in sequence order.
  const turnRepo = makeRepo(db, 'turns');
  p.turnRepo = {
    ...turnRepo,
    find: (opts: any) => turnRepo.find({ order: { sequenceNum: 'ASC' }, ...opts }),
  };
  p.claimRepo = makeRepo(db, 'claims');
  p.snapshotRepo = makeRepo(db, 'snapshots');
  p.trackScoreRepo = makeRepo(db, 'trackScores');
  if (input.trackInsertFails) {
    p.trackScoreRepo.save = async () => {
      throw new Error('track insert failed');
    };
  }
  p.finalReportRepo = makeRepo(db, 'finalReports');
  p.riskFlagRepo = makeRepo(db, 'riskFlags');
  p.livenessRepo = makeRepo(db, 'liveness');
  p.turnEvalRepo = {
    findBySession: async (sid: string) =>
      sorted(db.evaluations.filter((e) => e.sessionId === sid), { createdAt: 'ASC' }),
  };
  p.planRepo = { findBySession: async (sid: string) => db.plans.find((x) => x.sessionId === sid) };
  p.auditRepo = {
    countActionsBySession: async (sid: string, actions: string[]) => {
      const m = new Map<string, number>();
      for (const a of db.audit)
        if (a.sessionId === sid && actions.includes(a.action)) m.set(a.action, (m.get(a.action) ?? 0) + 1);
      return m;
    },
  };
  p.ms2JobDetailsRepo = {
    findSummarisedDescriptionByJobId: async (jobId: number) => {
      if (input.jobLookupThrows) throw new Error('job lookup down');
      const row = db.jobDetails.find((x) => x.jobId === jobId);
      return row?.summarisedPublicDescription?.trim() || null;
    },
  };

  try {
    await p.run(input.sessionId);
  } catch (e: any) {
    out.error = String((e && e.message) || e);
  }
  out.tables = {
    sessions: db.sessions.map((s) => ({
      id: s.id,
      recommendedAction: s.recommendedAction ?? null,
      recommendationReason: s.recommendationReason ?? null,
    })),
    trackScores: db.trackScores,
    finalReports: db.finalReports.map((r) => ({ sessionId: r.sessionId, schemaVersion: r.schemaVersion, report: r.report })),
    riskFlags: db.riskFlags,
  };
  return JSON.parse(JSON.stringify(out));
}
