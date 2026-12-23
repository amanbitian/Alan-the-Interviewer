"""Bridge to the ORIGINAL TypeScript in-interview brain (BrainOrchestrator and
everything it calls), bundled from `driver.ts` with `build.mjs`.

    from tests.parity.ts_orchestrator import ts_eval_batch
    ts_eval_batch("(m, x) => m.ToneGate.applyToneGate(x)", [["Great answer!"]])

`fn` is a JS function source taking the bundled driver module first, then the
call's arguments; promises are awaited. Each batch runs in ONE Node process,
in order (so module-level state such as a `/g` regex's lastIndex carries over
between calls exactly as it would in the server). A call that throws returns
{"__error__": "<ClassName>: <message>"}.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from tests.parity.ts_bridge import CACHE, HARNESS, VE_ROOT, available, requires_ts  # noqa: F401

HERE = Path(__file__).resolve().parent

_RUNNER = r"""
const mod = require(process.argv[1]);
const calls = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const fn = eval('(' + process.argv[2] + ')');
(async () => {
  const out = [];
  for (const args of calls) {
    try {
      const r = await fn(mod, ...args);
      out.push(r === undefined ? null : r);
    } catch (e) {
      out.push({ __error__: String((e && e.constructor && e.constructor.name) || 'Error') + ': ' + String(e && e.message || e) });
    }
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


def _bundle() -> Path:
    stamp = [(HERE / "driver.ts").stat().st_mtime_ns, (HERE / "build.mjs").stat().st_mtime_ns]
    stamp.append(max(p.stat().st_mtime_ns for p in (VE_ROOT / "server" / "services" / "buddy" / "brain").rglob("*.ts")))
    digest = hashlib.sha1(str(stamp).encode()).hexdigest()[:12]
    CACHE.mkdir(exist_ok=True)
    out = CACHE / f"brain-driver-{digest}.cjs"
    if not out.exists():
        subprocess.run(
            ["node", str(HERE / "build.mjs"), str(HARNESS), str(VE_ROOT), str(HERE / "driver.ts"), str(out)],
            check=True,
            cwd=HARNESS,
        )
    return out


def ts_eval_batch(fn: str, arg_lists: list[list]) -> list:
    bundle = _bundle()
    proc = subprocess.run(
        ["node", "-e", _RUNNER, str(bundle), fn],
        input=json.dumps(arg_lists),
        capture_output=True,
        text=True,
        check=True,
        cwd=HARNESS,
        env={**os.environ},
    )
    return json.loads(proc.stdout)


def ts_eval(fn: str, *args):
    return ts_eval_batch(fn, [list(args)])[0]
