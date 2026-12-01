// Parity shim: runs the ORIGINAL DomainScoringPipeline.run (+ the real
// DomainScorer) against in-memory fake repositories, a canned LLM response and
// a capturing Mixpanel, and returns every write it made.
import 'reflect-metadata';
import { Container } from 'typedi';
import { DomainScoringPipeline } from 'server/services/alan/DomainScoringPipeline';
import { DomainScorer } from 'server/services/alan/brain/DomainScorer';
import { AlanMixpanelService } from 'server/services/alan/AlanMixpanelService';

const noop = () => undefined;
const logger = { info: noop, warn: noop, error: noop, debug: noop };

export async function runDomainScoring(input: any): Promise<any> {
  Container.set('LoggerService', logger);
  const out: any = {
    brainCalls: [], promptCalls: [], resolveCalls: [],
    finalReport: [], trackScoreDeletes: [], trackScoreSaves: [],
    riskFlagDeletes: [], riskFlagSaves: [], sessionUpdates: [], mpTracks: [],
  };
  const mp = { track: (event: string, sessionId: string, props: any) => out.mpTracks.push({ event, sessionId, props: JSON.parse(JSON.stringify(props)) }) };
  Container.set(AlanMixpanelService, mp as any);

  const brain = {
    call: async (args: any) => {
      out.brainCalls.push(args);
      return { text: input.llmText, usage: input.usage, latencyMs: input.latencyMs, model: args.model };
    },
  };
  const promptStore = {
    getSystemPromptWithModel: async (key: string, tc: any) => {
      out.promptCalls.push([key, tc]);
      return input.prompt;
    },
  };
  const scorer = new DomainScorer(brain as any, promptStore as any);
  const domainTrack = {
    resolveForSession: async (it: any, tc: any) => {
      out.resolveCalls.push([it, tc]);
      return input.context;
    },
  };
  // The constructor resolves repositories through getRepository (stubbed, not
  // callable here), so build the instance off the prototype and inject fakes.
  const p: any = Object.create(DomainScoringPipeline.prototype);
  p.scorer = scorer;
  p.domainTrack = domainTrack;
  p.logger = logger;
  p.mp = mp;
  const session = input.session ? { ...input.session } : undefined;
  p.sessionRepo = {
    findOne: async () => session,
    update: async (where: any, fields: any) => out.sessionUpdates.push({ where, fields }),
  };
  p.planRepo = { findBySession: async () => input.plan ?? undefined };
  p.turnRepo = { find: async () => [...input.turns].sort((a: any, b: any) => a.sequenceNum - b.sequenceNum) };
  p.turnEvalRepo = { findBySession: async () => input.evaluations };
  p.stateRepo = { findBySession: async () => input.state ?? undefined };
  p.finalReportRepo = {
    findOne: async () => (input.existingReport ? { id: 'existing', sessionId: input.session.id } : undefined),
    create: (o: any) => ({ ...o }),
    save: async (o: any) => { out.finalReport.push(JSON.parse(JSON.stringify({ ...o, id: undefined, generatedAt: undefined }))); return o; },
  };
  p.trackScoreRepo = {
    delete: async (w: any) => { out.trackScoreDeletes.push(w); if (input.failTrackScores) throw new Error('ENUM'); },
    create: (o: any) => ({ ...o, id: undefined }),
    save: async (rows: any) => { out.trackScoreSaves.push(JSON.parse(JSON.stringify(rows))); return rows; },
  };
  p.riskFlagRepo = {
    delete: async (w: any) => out.riskFlagDeletes.push(w),
    create: (o: any) => ({ ...o, id: undefined }),
    save: async (rows: any) => { out.riskFlagSaves.push(JSON.parse(JSON.stringify(rows))); return rows; },
  };
  try {
    await p.run(input.session ? input.session.id : 'missing');
  } catch (e: any) {
    out.error = String(e && e.message || e);
  }
  out.brainCalls = JSON.parse(JSON.stringify(out.brainCalls));
  return out;
}
