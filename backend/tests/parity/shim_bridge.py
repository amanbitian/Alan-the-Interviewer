"""Run an async function exported by a parity shim (tools/ts_parity/shims/*.ts).

Shims import the ORIGINAL TypeScript (`server/...` paths resolve into the
vetting_engine repo, infra stubbed — see tools/ts_parity/shims/build-shim.mjs)
and wire DB-bound classes to in-memory fakes. Unlike
`ts_bridge.ts_call_batch`, the runner here awaits each call, so `async`
service methods can be driven.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from tests.parity.ts_bridge import CACHE, HARNESS, VE_ROOT, source_stamp

SHIMS = HARNESS / "shims"

_RUNNER = r"""
const mod = require(process.argv[1]);
const calls = JSON.parse(require('fs').readFileSync(0, 'utf8'));
(async () => {
  const out = [];
  for (const args of calls) {
    try { const r = await mod[process.argv[2]](...args); out.push(r === undefined ? null : r); }
    catch (e) { out.push({ __error__: String(e && e.message || e) }); }
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


def _bundle_shim(shim: str) -> Path:
    src = SHIMS / f"{shim}.ts"
    # Rebuild when the shim, the shim builder or any TS source changes.
    stamp = [src.stat().st_mtime_ns, (SHIMS / "build-shim.mjs").stat().st_mtime_ns]
    stamp.append(max(p.stat().st_mtime_ns for p in (VE_ROOT / "server" / "services" / "buddy").rglob("*.ts")))
    digest = hashlib.sha1((shim + str(stamp) + source_stamp()).encode()).hexdigest()[:12]
    CACHE.mkdir(exist_ok=True)
    out = CACHE / f"shim-{shim}-{digest}.cjs"
    if not out.exists():
        subprocess.run(
            ["node", str(SHIMS / "build-shim.mjs"), str(src), str(out)],
            check=True, cwd=HARNESS, env={**os.environ, "VETTING_ENGINE_ROOT": str(VE_ROOT)},
        )
    return out


def shim_call_batch(shim: str, fn: str, arg_lists: list[list]) -> list:
    bundle = _bundle_shim(shim)
    proc = subprocess.run(
        ["node", "-e", _RUNNER, str(bundle), fn],
        input=json.dumps(arg_lists), capture_output=True, text=True, check=True, cwd=HARNESS,
    )
    return json.loads(proc.stdout)
