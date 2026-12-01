// Parity shim for the M5 v4 fraud-stack modules (FraudStackRules,
// ScorecardPostProcess, M5ScorecardWriter, M5TieredRules, LivenessScorer).
// Used by backend/tests/parity/test_parity_fraud_stack_rules.py.
//
// makeHelpers(M) is bound to the target module's namespace by the bundle
// entry, so fn paths are "__shim.call" / "__shim.constant" / "__shim.write".
//
// What the plain bridge cannot do and this adds:
//   * return the ARGUMENTS after the call (several functions mutate in place);
//   * freeze `new Date()` at a given epoch-ms for the duration of a call;
//   * drive M5ScorecardWriter.write end to end with a fake BrainLlmClient and
//     PromptStore, recording the BrainCallArgs, the prompt lookups and whether
//     the "fields snapped" warning was logged.
// Never used to change logic.

type AnyRec = Record<string, any>;

const RealDate = Date;

function freeze(nowMs: number | null | undefined): () => void {
  if (nowMs === null || nowMs === undefined) return () => undefined;
  class FrozenDate extends RealDate {
    constructor(...a: any[]) {
      if (a.length === 0) super(nowMs as number);
      // eslint-disable-next-line prefer-spread
      else super(...(a as [any]));
    }
    static now() {
      return nowMs as number;
    }
  }
  (globalThis as any).Date = FrozenDate;
  return () => {
    (globalThis as any).Date = RealDate;
  };
}

export function makeHelpers(M: AnyRec) {
  return {
    /** `M[fn](...args)` → `{ result, args }` (args as left by the call). */
    call(fn: string, args: any[], nowMs?: number | null) {
      const restore = freeze(nowMs);
      try {
        const result = M[fn](...args);
        return { result: result === undefined ? null : result, args };
      } finally {
        restore();
      }
    },

    /** An exported constant; Sets come back as sorted arrays. */
    constant(name: string) {
      const v = M[name];
      return v instanceof Set ? [...v].sort() : v;
    },

    /** M5ScorecardWriter.write with fakes. `setup`: brainText, brainThrows, resultModel, prompt. */
    async write(
      setup: AnyRec,
      args: AnyRec,
      resolved: AnyRec | null,
      nowMs?: number | null
    ) {
      const self = Object.create(M.M5ScorecardWriter.prototype);
      const levels: string[] = [];
      const log = (level: string) => () => {
        levels.push(level);
      };
      self.logger = {
        info: log('info'),
        warn: log('warn'),
        error: log('error'),
        debug: log('debug'),
      };
      const brainCalls: any[] = [];
      self.brain = {
        call: async (a: AnyRec) => {
          brainCalls.push(a);
          if (setup.brainThrows) throw new Error(setup.brainThrows);
          return {
            text: setup.brainText ?? '',
            usage: { inputTokens: 11, outputTokens: 22 },
            latencyMs: 33,
            model: setup.resultModel ?? a.model,
            isFallback: false,
            fallbackOf: null,
          };
        },
      };
      const promptCalls: any[] = [];
      const prompt =
        setup.prompt === undefined
          ? {
              content: 'SYSTEM PROMPT',
              modelName: 'm-model',
              promptId: 'row-7',
              version: 'v2.9',
            }
          : setup.prompt;
      self.promptStore = {
        tryGetSystemPromptWithModel: async (key: string, tcid: any) => {
          promptCalls.push([key, tcid === undefined ? null : tcid]);
          return prompt;
        },
      };
      const restore = freeze(nowMs);
      try {
        const value =
          resolved === null || resolved === undefined
            ? await self.write(args)
            : await self.write(args, resolved);
        return { value, brainCalls, promptCalls, levels };
      } catch (e: any) {
        return {
          error: String((e && e.message) || e),
          brainCalls,
          promptCalls,
          levels,
        };
      } finally {
        restore();
      }
    },

    /** `resolvePrompt(tcid)` with a fake PromptStore → `{ value, promptCalls }`. */
    async resolvePrompt(prompt: AnyRec | null, tcid: any) {
      const self = Object.create(M.M5ScorecardWriter.prototype);
      const promptCalls: any[] = [];
      self.promptStore = {
        tryGetSystemPromptWithModel: async (key: string, id: any) => {
          promptCalls.push([key, id === undefined ? null : id]);
          return prompt;
        },
      };
      const value = await self.resolvePrompt(tcid);
      return { value: value === undefined ? null : value, promptCalls };
    },
  };
}
