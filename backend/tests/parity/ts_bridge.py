"""Run functions from the ORIGINAL TypeScript Buddy code under Node, for parity tests.

    from tests.parity.ts_bridge import ts_call_batch
    outs = ts_call_batch("server/services/alan/brain/ToneGate", "applyToneGate", [["Great answer!"], ["Hi"]])

Each module is bundled once with esbuild (tools/ts_parity/build.mjs, infra imports stubbed),
then every call in the batch runs in one Node process. Arguments and results cross the
boundary as JSON. A call that throws comes back as {"__error__": "<message>"}.

`fn` may be a dotted path for class statics / instances: "M4V13AckPlanner.plan" calls a
static; "new:ClassName.method" constructs `new ClassName()` first.

Requires the source repo at $VETTING_ENGINE_ROOT (default: ../vetting_engine next to Buddy)
and `npm install` in tools/ts_parity. Tests skip when either is missing.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

BUDDY_ROOT = Path(__file__).resolve().parents[3]
HARNESS = BUDDY_ROOT / "tools" / "ts_parity"
VE_ROOT = Path(os.environ.get("VETTING_ENGINE_ROOT", BUDDY_ROOT.parent / "vetting_engine"))
CACHE = HARNESS / ".bundles"


def available() -> bool:
    return bool(shutil.which("node")) and (HARNESS / "node_modules" / "esbuild").exists() and (VE_ROOT / "server").exists()


requires_ts = pytest.mark.skipif(not available(), reason="TS parity harness or vetting_engine repo not available")


SHIMS = HARNESS / "shims"


_SOURCE_STAMP: str | None = None


def source_stamp() -> str:
    """Identifies the state of the TS source tree, for bundle cache keys.

    A bundle inlines everything its entry module imports, so keying the cache
    on the entry file's mtime alone leaves a STALE bundle behind when only an
    imported file changed (after a `git pull` of vetting_engine the BuildInfo
    bundle kept reporting the old SCORER_PROMPT_VERSION). The stamp is the
    checked-out commit plus the newest mtime under the Buddy sources, so a pull
    or a local edit anywhere in them rebuilds every bundle."""
    global _SOURCE_STAMP
    if _SOURCE_STAMP is None:
        head = ""
        try:
            head = subprocess.run(
                ["git", "-C", str(VE_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10
            ).stdout.strip()
        except Exception:  # noqa: BLE001
            pass
        newest = 0
        for sub in ("server/services/alan", "server/services/alan_interview", "server/metrics"):
            root = VE_ROOT / sub
            if root.exists():
                newest = max([newest, *(f.stat().st_mtime_ns for f in root.rglob("*.ts"))])
        _SOURCE_STAMP = f"{head}:{newest}"
    return _SOURCE_STAMP


def _bundle(module: str, shim: str | None = None) -> Path:
    """Bundle `module`. With `shim` (a file name under tools/ts_parity/shims
    exporting `makeHelpers(moduleNamespace)`), the bundle also exports
    `__shim = makeHelpers(<module namespace>)`, callable as fn "__shim.<name>"."""
    src = VE_ROOT / (module + ".ts")
    key = module + str(src.stat().st_mtime_ns) + source_stamp()
    if shim:
        shim_src = SHIMS / (shim + ".ts")
        key += shim + str(shim_src.stat().st_mtime_ns)
    digest = hashlib.sha1(key.encode()).hexdigest()[:12]
    CACHE.mkdir(exist_ok=True)
    out = CACHE / f"{Path(module).name}-{digest}.cjs"
    if not out.exists():
        entry = CACHE / f"entry-{digest}.ts"
        text = f"export * from {json.dumps(str(src.with_suffix('')))};\n"
        if shim:
            text += (
                f"import * as __M from {json.dumps(str(src.with_suffix('')))};\n"
                f"import {{ makeHelpers as __mk }} from {json.dumps(str(shim_src.with_suffix('')))};\n"
                "export const __shim = __mk(__M as any);\n"
            )
        entry.write_text(text)
        subprocess.run(
            ["node", str(HARNESS / "build.mjs"), str(entry), str(out)],
            check=True, cwd=HARNESS, env={**os.environ, "VETTING_ENGINE_ROOT": str(VE_ROOT)},
        )
    return out


_RUNNER = r"""
const mod = require(process.argv[1]);
const calls = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const fnPath = process.argv[2];
let target, self = undefined;
if (fnPath.startsWith('new:')) {
  const [cls, meth] = fnPath.slice(4).split('.');
  self = new mod[cls]();
  target = self[meth].bind(self);
} else {
  const parts = fnPath.split('.');
  target = mod; for (const p of parts) { self = target; target = target[p]; }
  if (parts.length > 1) target = target.bind(self);
}
const out = calls.map(args => {
  try {
    const r = target(...args);
    return r === undefined ? null : r;
  } catch (e) { return { __error__: String(e && e.message || e) }; }
});
process.stdout.write(JSON.stringify(out));
"""


def ts_call_batch(module: str, fn: str, arg_lists: list[list], shim: str | None = None) -> list:
    bundle = _bundle(module, shim)
    proc = subprocess.run(
        ["node", "-e", _RUNNER, str(bundle), fn],
        input=json.dumps(arg_lists), capture_output=True, text=True, check=True, cwd=HARNESS,
    )
    return json.loads(proc.stdout)


def ts_call(module: str, fn: str, *args, shim: str | None = None):
    return ts_call_batch(module, fn, [list(args)], shim=shim)[0]


def normalize(value):
    """JSON round-trip so Python results compare like JS ones (tuples→lists, 2.0→2.0)."""
    return json.loads(json.dumps(value, default=str))
