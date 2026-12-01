/**
 * Parity driver for the in-interview brain: runs the ORIGINAL TypeScript
 * BrainOrchestrator (with its real ResponseEvaluator, DynamicFollowup, ack
 * planners, tone gate, JSON repair, zod schemas …) against in-memory fakes of
 * its four repositories, a canned BrainLlmClient and a fake PromptStore.
 *
 * `runScenario(scenario)` mirrors what OrchestratorService does around each
 * call (preload, build the candidate turn, persist the payload, write the next
 * interviewer turn with the same promptId scheme) and returns a per-step
 * transcript the Python port must reproduce exactly.
 *
 * Also re-exports the pure modules so one bundle serves every parity test.
 */
import 'reflect-metadata';
import { Container } from 'typedi';

const silentLogger = {
  info() {},
  warn() {},
  error() {},
  debug() {},
};
Container.set('LoggerService', silentLogger);

import { BrainOrchestrator } from 'server/services/alan/brain/BrainOrchestrator';
import { ResponseEvaluator } from 'server/services/alan/brain/ResponseEvaluator';
import { DynamicFollowup } from 'server/services/alan/brain/DynamicFollowup';
import { EVAL_CONFIG } from 'server/services/alan/brain/EvalConfig';

export * as M4V13AckPlanner from 'server/services/alan/brain/M4V13AckPlanner';
export * as DomainAckPlanner from 'server/services/alan/brain/DomainAckPlanner';
export * as DomainEvaluatorPayload from 'server/services/alan/brain/DomainEvaluatorPayload';
export * as OrchestratorFeatures from 'server/services/alan/brain/OrchestratorFeatures';
export * as ToneGate from 'server/services/alan/brain/ToneGate';
export * as DynamicFollowupPrompt from 'server/services/alan/brain/prompts/seed/dynamicFollowup.prompt';
export * as M4EvaluatorPrompt from 'server/services/alan/brain/prompts/seed/m4Evaluator.prompt';
export * as M4EvaluatorV13Prompt from 'server/services/alan/brain/prompts/seed/m4EvaluatorV13.prompt';
export { BrainOrchestrator, ResponseEvaluator, DynamicFollowup, EVAL_CONFIG, Container };

type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

const clone = <T>(v: T): T => (v === undefined ? v : JSON.parse(JSON.stringify(v)));

class FakeBrain {
  calls: Json[] = [];
  queue: Record<string, string[]> = {};
  async call(a: Json): Promise<Json> {
    this.calls.push({
      callType: a.callType,
      model: a.model ?? null,
      system: a.system,
      user: a.user,
      maxTokens: a.maxTokens,
      reasoningEffort: a.reasoningEffort ?? null,
      temperature: a.temperature ?? null,
      promptId: a.promptId ?? null,
    });
    const q = this.queue[a.callType];
    if (!q || q.length === 0) throw new Error(`no canned output for ${a.callType}`);
    const text = q.shift() as string;
    return {
      text,
      usage: { inputTokens: 11, outputTokens: 7, cacheReadInputTokens: 3, cacheCreationInputTokens: 0 },
      latencyMs: 42,
      model: a.model ?? 'default-model',
      isFallback: false,
      fallbackOf: null,
    };
  }
}

class FakePromptStore {
  loads: Json[] = [];
  models: Record<string, string | null> = {};
  async getSystemPromptWithModel(key: string, trackChallengeId: number | null): Promise<Json> {
    this.loads.push({ key, trackChallengeId });
    return {
      content: `SYSTEM PROMPT FOR ${key}`,
      modelName: key in this.models ? this.models[key] : null,
      promptId: `pid-${key}`,
      version: '1',
    };
  }
}

function makeRepos(sc: Json) {
  const db: Json = { plan: sc.noPlan ? null : sc.plan, state: null, turns: [] as Json[], evals: [] as Json[] };
  if (sc.initialState) db.state = { ...clone(sc.initialState), sessionId: sc.sessionId };
  const planRepo = {
    async findBySession() {
      return db.plan === null ? null : { planJson: clone(db.plan) };
    },
  };
  const stateRepo = {
    async findBySession() {
      return db.state ? clone(db.state) : null;
    },
    create(o: Json) {
      return o;
    },
    async save(o: Json) {
      db.state = clone(o);
      return o;
    },
  };
  const turnRepo = {
    async find(opts: Json) {
      let rows = db.turns.filter((t: Json) =>
        Object.entries(opts.where ?? {}).every(([k, v]) => t[k] === v)
      );
      const dir = opts.order?.sequenceNum === 'DESC' ? -1 : 1;
      rows = rows.slice().sort((a: Json, b: Json) => (a.sequenceNum - b.sequenceNum) * dir);
      if (opts.take !== undefined) rows = rows.slice(0, opts.take);
      return rows.map(clone);
    },
  };
  const evalRepo = {
    create(o: Json) {
      return o;
    },
  };
  return { db, planRepo, stateRepo, turnRepo, evalRepo };
}

const STATE_KEYS = [
  'sessionId', 'stageIdx', 'stageState', 'pendingBranch', 'followupPerStage', 'globalFollowupCount',
  'deniedTargets', 'concerns', 'processLog', 'classificationChain', 'persistentDeflectionLogged',
  'openingMismatchHandled', 'mode', 'activeQuestionText', 'pendingNextQuestionText',
  'previousQuestionAnswered', 'consecutiveMetaCount', 'consecutivePauseCount',
  'consecutiveOffTopicCount', 'consecutiveProtectedTopicCount', 'closingMetaTurns',
  'forceCloseAfterNextAnswer', 'recallAwareAckUsed', 'priorCandidateMentions', 'coveredTopics',
  'toolState', 'ackState',
];

function scrubTs(v: Json): Json {
  if (Array.isArray(v)) return v.map(scrubTs);
  if (v && typeof v === 'object') {
    const o: Json = {};
    for (const [k, x] of Object.entries(v)) o[k] = k === 'ts' || k === 'createdAt' ? '<ts>' : scrubTs(x);
    return o;
  }
  return v;
}

function snapshotState(s: Json): Json {
  const o: Json = {};
  for (const k of STATE_KEYS) o[k] = s[k] === undefined ? null : scrubTs(clone(s[k])); // a DB column is never undefined
  return o;
}

export async function runScenario(sc: Json): Promise<Json> {
  const flags = EVAL_CONFIG.feature_flags as Json;
  const prevDeep = flags.deep_followup_enabled;
  flags.deep_followup_enabled = sc.deepMode;
  try {
    const brain = new FakeBrain();
    const store = new FakePromptStore();
    store.models = sc.models ?? {};
    const evaluator = new ResponseEvaluator(brain as Json, store as Json);
    const dyn = new DynamicFollowup(brain as Json, store as Json);
    const orch: Json = new BrainOrchestrator(evaluator, dyn);
    const repos = makeRepos(sc);
    orch.turnRepo = repos.turnRepo;
    orch.planRepo = repos.planRepo;
    orch.stateRepo = repos.stateRepo;
    orch.evalRepo = repos.evalRepo;
    orch.logger = silentLogger;
    const session = {
      id: sc.sessionId,
      trackChallengeId: sc.trackChallengeId,
      deviceMetadata: sc.deviceMetadata ?? null,
    };
    let seq = 0;
    let turnNo = 0;
    const out: Json[] = [];
    for (const step of sc.steps) {
      brain.calls = [];
      store.loads = [];
      for (const [k, v] of Object.entries(step.llm ?? {})) {
        brain.queue[k] = Array.isArray(v) ? [...(v as string[])] : [v as string];
      }
      const rec: Json = { op: step.op };
      try {
        if (step.op === 'start') {
          const r = await orch.start(sc.sessionId);
          rec.result = r;
          if (!repos.db.state) throw new Error('state not created');
          seq += 1;
          repos.db.turns.push({
            id: `${sc.sessionId}-t${++turnNo}`,
            sessionId: sc.sessionId,
            sequenceNum: seq,
            role: 'interviewer',
            contentText: r.firstQuestion,
            promptId: `brain_${r.stageId}_primary`,
          });
          rec.state = snapshotState(repos.db.state);
        } else {
          let recentTurnsDesc: Json[] | undefined;
          let pre: Json | undefined;
          const allDesc = await repos.turnRepo.find({ where: { sessionId: sc.sessionId }, order: { sequenceNum: 'DESC' }, take: 6 });
          if (sc.preload) {
            recentTurnsDesc = allDesc;
            pre = await orch.preload(sc.sessionId);
          }
          const lastInterviewerTurn = allDesc.find((t: Json) => t.role === 'interviewer') ?? null;
          // Max seq + 1 (not lastInterviewer + 1 as OrchestratorService does): a
          // silence hold writes no interviewer turn, and the fake must not collide.
          const candidateSeq = (allDesc[0]?.sequenceNum ?? 0) + 1;
          const candidateTurn: Json = {
            id: `${sc.sessionId}-t${++turnNo}`,
            sessionId: sc.sessionId,
            sequenceNum: candidateSeq,
            role: 'candidate',
            contentText: step.answer,
            promptId: null,
            answerClassification: null,
            classificationPayload: null,
          };
          const r = await orch.advance({
            sessionId: sc.sessionId,
            session,
            candidateTurn,
            lastInterviewerTurn,
            preloadedPlan: pre?.plan,
            preloadedState: pre?.state,
            preloadedRecentTurns: recentTurnsDesc,
          });
          const { persist, ...rest } = r;
          rec.result = clone(rest);
          rec.state = snapshotState(persist.state);
          rec.candidateTurn = {
            answerClassification: persist.candidateTurn.answerClassification ?? null,
            classificationPayload: clone(persist.candidateTurn.classificationPayload ?? null),
          };
          rec.evalRow = persist.evalRow
            ? (() => {
                const { id, ...e } = persist.evalRow; // eslint-disable-line @typescript-eslint/no-unused-vars
                return clone(e);
              })()
            : null;
          // Consolidated persist (OrchestratorService): candidate turn, eval
          // row, state, next interviewer turn.
          repos.db.turns.push(clone(persist.candidateTurn));
          if (persist.evalRow) repos.db.evals.push(clone(persist.evalRow));
          await repos.stateRepo.save(persist.state);
          seq = candidateSeq;
          if (r.nextQuestion && r.nextStageId) {
            const promptId =
              r.branchFired === 'dynamic'
                ? `brain_${r.nextStageId}_dynamic`
                : r.branchFired
                ? `brain_${r.nextStageId}_${r.branchFired}`
                : `brain_${r.nextStageId}_primary`;
            seq = candidateSeq + 1;
            repos.db.turns.push({
              id: `${sc.sessionId}-t${++turnNo}`,
              sessionId: sc.sessionId,
              sequenceNum: seq,
              role: 'interviewer',
              contentText: r.nextQuestion,
              promptId,
            });
          }
        }
      } catch (e: Json) {
        rec.error = String((e && e.constructor && e.constructor.name) || 'Error') + ': ' + String(e && e.message);
      }
      rec.llmCalls = clone(brain.calls);
      rec.promptLoads = clone(store.loads);
      out.push(rec);
    }
    return out;
  } finally {
    flags.deep_followup_enabled = prevDeep;
  }
}
