// Parity shim: runs the ORIGINAL PostSessionPipelineService (run /
// resetDerivedArtifacts / enqueueRescoreForTargets) against a small in-memory
// session state and scripted collaborators, logging every call in order.
import 'reflect-metadata';
import { Container } from 'typedi';
import { PostSessionPipelineService } from 'server/services/alan/PostSessionPipelineService';
import { AlanMixpanelService } from 'server/services/alan/AlanMixpanelService';

const noop = () => undefined;
const logger = { info: noop, warn: noop, error: noop, debug: noop };

function build(input: any, state: any, log: any[]) {
  Container.set('LoggerService', logger);
  (globalThis as any).__stubCalls = [];
  const fail = (where: string) => {
    if (input.failAt === where) throw new Error(input.errorMessage);
  };
  const p: any = Object.create(PostSessionPipelineService.prototype);
  p.logger = logger;
  p.mp = { track: (event: string, sid: string, props: any) => log.push(['mp', event, sid, Object.keys(props)]) };
  const sessionRow = () => (state.session ? { ...state.session } : undefined);
  p.sessionRepo = {
    findById: async () => sessionRow(),
    findBySubmitIds: async (ids: number[]) => state.sessions.filter((s: any) => ids.includes(s.submitId)).map((s: any) => ({ ...s })),
    update: async (where: any, fields: any) => {
      log.push(['update', where.id, fields]);
      if (state.session && state.session.id === where.id) Object.assign(state.session, fields);
      for (const s of state.sessions || []) if (s.id === where.id) Object.assign(s, fields);
      return { affected: 1 };
    },
  };
  p.evidenceRepo = { count: async () => state.evidence };
  p.trackScoreRepo = {
    count: async () => state.trackScores,
    delete: async () => { const n = state.trackScores; state.trackScores = 0; return { affected: n }; },
  };
  p.finalReportRepo = {
    findBySession: async () => (state.report ? { id: 'r' } : undefined),
    delete: async () => { const n = state.report ? 1 : 0; state.report = false; return { affected: n }; },
  };
  p.summaryRepo = {
    findBySession: async () => (state.summary ? { id: 's' } : undefined),
    delete: async () => { const n = state.summary ? 1 : 0; state.summary = false; return { affected: n }; },
  };
  p.riskFlagRepo = {
    delete: async (w: any) => {
      const match = (f: string) => (w.flag && w.flag.__op === 'in' ? w.flag.value.includes(f) : f === w.flag);
      const before = state.riskFlags.length;
      state.riskFlags = state.riskFlags.filter((f: string) => !match(f));
      return { affected: before - state.riskFlags.length };
    },
  };
  p.submitRepo = { findSubmitIdsByChallengeId: async (cid: number) => (state.challengeSubmits[String(cid)] || []) };
  p.queue = { add: async (name: string, data: any, opts: any) => { log.push(['enqueue', name, data, opts]); if (input.failEnqueue) throw new Error('redis down'); } };
  p.evidence = { extractEvidence: async (sid: string) => { log.push(['evidence', sid]); fail('evidence'); state.evidence += 2; } };
  const scoring = (kind: string) => async (sid: string) => {
    log.push([kind, sid]); fail('scoring');
    const b = input.scoring || {};
    if (b.writesScores) state.trackScores = 4;
    if (b.writesReport) state.report = true;
    if (b.setsAction) { state.session.recommendedAction = b.setsAction; state.session.recommendationReason = 'scored'; }
    if (b.writesFlags) state.riskFlags.push(...b.writesFlags);
  };
  p.brainScoring = { run: scoring('brain') };
  p.domainScoring = { run: scoring('domain') };
  p.routing = { decide: async (sid: string) => { log.push(['routing', sid]); fail('routing'); if (input.routingSetsAction) state.session.recommendedAction = 'recruiter_review'; } };
  p.report = { assemble: async (sid: string) => { log.push(['report', sid]); fail('report'); state.report = true; } };
  p.summary = { generate: async (sid: string) => { log.push(['summary', sid]); fail('summary'); state.summary = true; } };
  p.dyte = { endMeeting: async (mid: string) => { log.push(['dyte', mid]); fail('dyte'); } };
  p.auditLog = { append: async (...a: any[]) => { log.push(['audit', ...a]); } };
  // Failure injection inside one reset step (the op throws, as a DB error would).
  const origStep = PostSessionPipelineService.prototype['runResetStep' as keyof PostSessionPipelineService] as any;
  p.runResetStep = (sid: string, step: string, op: any) =>
    origStep.call(p, sid, step, input.failAt === 'reset:' + step ? async () => { throw new Error(input.errorMessage); } : op);
  // @Transactional(): the reset either fully applies or rolls back.
  const origReset = (PostSessionPipelineService.prototype as any).resetDerivedArtifacts;
  p.resetDerivedArtifacts = async (sid: string) => {
    const snap = JSON.parse(JSON.stringify(state));
    const logLen = log.length;
    try { await origReset.call(p, sid); }
    catch (e) { for (const k of Object.keys(snap)) state[k] = snap[k]; log.splice(logLen); log.push(['rollback']); throw e; }
  };
  return p;
}

export async function runPostSession(input: any): Promise<any> {
  const state = JSON.parse(JSON.stringify(input.state));
  const log: any[] = [];
  const p = build(input, state, log);
  let error: string | null = null;
  try {
    if (input.method === 'reset') await p.resetDerivedArtifacts(input.sessionId);
    else if (input.method === 'rescoreTargets') log.push(['result', await p.enqueueRescoreForTargets(input.params)]);
    else if (input.method === 'enqueue') await p.enqueue(input.sessionId, ...(input.enqueueArgs || []));
    else await p.run(input.sessionId, ...(input.runArgs || []));
  } catch (e: any) {
    error = String(e && e.message);
  }
  const metrics = ((globalThis as any).__stubCalls || []).map((c: any[]) => [c[0], { ...c[1], durationMs: undefined }]);
  return JSON.parse(JSON.stringify({ log, state, error, metrics }));
}
