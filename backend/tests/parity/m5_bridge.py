"""Extended TS bridge for the M5 scoring parity tests.

`ts_bridge.ts_call_batch` covers plain functions/statics and `new Class()`.
The M5 scorer classes need more: their constructors call
`Container.get('LoggerService')` (typedi is real in the bundle, so that
throws), and their interesting methods are async and talk to a BrainLlmClient
/ PromptStore. This runner:

  * `fn` / `Class.static`            — like ts_call_batch, but awaits promises;
  * `proto:Class.method`             — builds the instance with
    `Object.create(Class.prototype)` (constructor skipped), gives it a no-op
    `logger`, and per call injects a fake `brain` whose `call()` returns the
    canned LLM text and records the BrainCallArgs, plus a fake `promptStore`.

Each result is `{"value": ..., "brainCalls": [...]}` (or `{"__error__": msg}`).
Results cross as JSON (JSON.stringify semantics), so compare against Python
values passed through `js_normalize` (which uses the port's JSON.stringify
twin, so NaN/Infinity → null, undefined keys dropped, exactly like the TS side).
"""
from __future__ import annotations

import json
import subprocess
from typing import Any, Optional

from tests.parity.ts_bridge import HARNESS, _bundle

_RUNNER = r"""
// The shared stub plugin cannot serve NAMED imports (esbuild's __toESM copies
// own props only), so `import { v4 } from 'uuid'` is undefined. Its wrapper
// object inherits from Object.prototype, so a non-enumerable fallback there
// fills the gap for this child process only (ids are never compared).
let __uuidN = 0;
Object.defineProperty(Object.prototype, 'v4', {
  value: () => `uuid-${++__uuidN}`, enumerable: false, configurable: true, writable: true,
});
const mod = require(process.argv[1]);
const fnPath = process.argv[2];
const calls = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const noop = () => {};
const logger = { info: noop, warn: noop, error: noop, debug: noop, log: noop };
(async () => {
  const out = [];
  for (const c of calls) {
    const brainCalls = [];
    try {
      let target;
      if (fnPath.startsWith('const:')) {
        const v = mod[fnPath.slice(6)];
        out.push({ value: v instanceof Set ? [...v].sort() : v, brainCalls });
        continue;
      }
      if (fnPath.startsWith('proto:')) {
        const [cls, meth] = fnPath.slice(6).split('.');
        const self = Object.create(mod[cls].prototype);
        self.logger = logger;
        const setup = c.setup || {};
        self.brain = {
          call: async (a) => {
            brainCalls.push(a);
            if (setup.brainThrows) throw new Error(setup.brainThrows);
            return { text: setup.brainText ?? '', usage: { inputTokens: 11, outputTokens: 22 },
                     latencyMs: 33, model: a.model, isFallback: false, fallbackOf: null };
          },
        };
        const prompt = setup.prompt === undefined
          ? { content: 'SYSTEM PROMPT', modelName: 'm-model', promptId: 7, version: 'v9' }
          : setup.prompt;
        self.promptStore = {
          getSystemPromptWithModel: async () => { if (!prompt) throw new Error('no prompt'); return prompt; },
          tryGetSystemPromptWithModel: async () => prompt,
        };
        // Generic fakes: setup.fakes = {field: {method: returnValue | '__echo__'}};
        // every call is recorded in brainCalls as {fake, method, args}.
        for (const [field, methods] of Object.entries(setup.fakes || {})) {
          const obj = {};
          for (const [m, ret] of Object.entries(methods)) {
            obj[m] = async (...a) => {
              brainCalls.push({ fake: field, method: m, args: a });
              return ret === '__echo__' ? a[0] : ret;
            };
          }
          self[field] = obj;
        }
        target = self[meth].bind(self);
      } else {
        const parts = fnPath.split('.');
        let self; target = mod; for (const p of parts) { self = target; target = target[p]; }
        if (parts.length > 1) target = target.bind(self);
      }
      let r = target(...(c.args || []));
      if (r && typeof r.then === 'function') r = await r;
      out.push({ value: r === undefined ? null : r, brainCalls });
    } catch (e) {
      out.push({ __error__: String((e && e.message) || e), brainCalls });
    }
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


def ts_run(module: str, fn: str, calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run `fn` from the ORIGINAL TS module once per `{args, setup}` entry."""
    bundle = _bundle(module)
    proc = subprocess.run(
        ["node", "-e", _RUNNER, str(bundle), fn],
        input=json.dumps(calls),
        capture_output=True,
        text=True,
        check=True,
        cwd=HARNESS,
    )
    return json.loads(proc.stdout)


def ts_const(module: str, name: str) -> Any:
    """An exported constant of the TS module (Sets come back as sorted arrays)."""
    return ts_run(module, "const:" + name, [{}])[0]["value"]


def js_normalize(value: Any) -> Any:
    """Python value → what JSON.stringify + JSON.parse of the JS twin gives."""
    from buddy.services.buddy.brain.scoring.m5_aggregator import js_json_dumps

    return json.loads(js_json_dumps(value))


# ---------------------------------------------------------------------------
# Fakes for the Python side of the scorer classes
# ---------------------------------------------------------------------------


class FakeUsage:
    inputTokens = 11
    outputTokens = 22


class FakeBrainResult:
    def __init__(self, text: str, model: Optional[str]) -> None:
        self.text = text
        self.usage = FakeUsage()
        self.latencyMs = 33
        self.model = model
        self.isFallback = False
        self.fallbackOf = None


class FakeBrain:
    def __init__(self, text: str = "", throws: Optional[str] = None) -> None:
        self.text = text
        self.throws = throws
        self.calls: list[dict[str, Any]] = []

    def call(self, args: Any) -> FakeBrainResult:
        import dataclasses

        d = dataclasses.asdict(args) if dataclasses.is_dataclass(args) else dict(args)
        self.calls.append(d)
        if self.throws:
            raise RuntimeError(self.throws)
        return FakeBrainResult(self.text, d.get("model"))


class FakePromptStore:
    def __init__(self, prompt: Any = "default") -> None:
        from buddy.services.buddy.brain.prompt_store import SystemPromptConfig

        if prompt == "default":
            prompt = {"content": "SYSTEM PROMPT", "modelName": "m-model", "promptId": 7, "version": "v9"}
        self.prompt = None if prompt is None else SystemPromptConfig(**prompt)

    def get_system_prompt_with_model(self, key: str, tcid: Any) -> Any:
        if self.prompt is None:
            raise RuntimeError("no prompt")
        return self.prompt

    def try_get_system_prompt_with_model(self, key: str, tcid: Any) -> Any:
        return self.prompt


def py_run(fn, setup: Optional[dict[str, Any]] = None, *args: Any) -> dict[str, Any]:
    """Python twin of one ts_run entry: `fn(brain, prompt_store)` returns a callable."""
    setup = setup or {}
    brain = FakeBrain(setup.get("brainText", ""), setup.get("brainThrows"))
    store = FakePromptStore(setup.get("prompt", "default"))
    try:
        value = fn(brain, store)(*args)
        return {"value": js_normalize(value), "brainCalls": brain.calls}
    except Exception as e:  # noqa: BLE001
        return {"__error__": str(e), "brainCalls": brain.calls}
