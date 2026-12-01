"""Extensions to `ts_bridge` for the pre-interview pipeline parity tests.

Adds two things the plain bridge cannot do:

* `private_exports` — call module-private TS functions (`function foo()` that is not
  exported). A copy of the TS file is written next to the bundle cache with its
  relative imports rewritten to absolute paths and `export { ... }` appended, then
  bundled with the same `build.mjs` (infra stubbed). The original repo is untouched.
* `source_patches` — literal (old, new) replacements on that copy, used only to swap
  stubbed infra imports whose *named* bindings the stub proxy cannot provide
  (e.g. `import { v4 as uuidv4 } from 'uuid'`). Never used to change logic.
* `proto:Class.method` targets + a JS `prelude` — builds `Object.create(Class.prototype)`
  (skipping a constructor that needs TypeDI/LoggerService), lets the prelude patch the
  instance (`self.issueRepo = {create: x => x}`), then calls the method.

The prelude runs with `mod` (the bundled module) and `self` in scope. Async targets are
awaited; a throw comes back as `{__error__, name, reason}`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Optional

from tests.parity.ts_bridge import CACHE, HARNESS, VE_ROOT, source_stamp

_RUNNER = r"""
const mod = require(process.argv[1]);
const calls = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const fnPath = process.argv[2];
const prelude = process.argv[3] || '';
let target, self = undefined;
if (fnPath.startsWith('new:') || fnPath.startsWith('proto:')) {
  const [cls, meth] = fnPath.slice(fnPath.indexOf(':') + 1).split('.');
  self = fnPath.startsWith('new:') ? new mod[cls]() : Object.create(mod[cls].prototype);
  new Function('mod', 'self', prelude)(mod, self);
  target = self[meth].bind(self);
} else {
  new Function('mod', 'self', prelude)(mod, self);
  const parts = fnPath.split('.');
  target = mod; for (const p of parts) { self = target; target = target[p]; }
  if (parts.length > 1) target = target.bind(self);
}
(async () => {
  const out = [];
  for (const args of calls) {
    try {
      const r = await target(...args);
      out.push(r === undefined ? null : r);
    } catch (e) {
      out.push({ __error__: String(e && e.message || e), name: e && e.name, reason: e && e.reason });
    }
  }
  process.stdout.write(JSON.stringify(out));
})();
"""

_REL_IMPORT = re.compile(r"""(from\s+|import\s*\(\s*|require\(\s*)(['"])(\.{1,2}/[^'"]+)\2""")


def _bundle_ext(
    module: str, private_exports: Optional[list[str]], source_patches: Optional[list[tuple[str, str]]] = None
) -> Path:
    src = VE_ROOT / (module + ".ts")
    tag = ",".join(private_exports or []) + json.dumps(source_patches or [])
    digest = hashlib.sha1((module + str(src.stat().st_mtime_ns) + source_stamp() + tag + "ext1").encode()).hexdigest()[:12]
    CACHE.mkdir(exist_ok=True)
    out = CACHE / f"{Path(module).name}-ext-{digest}.cjs"
    if out.exists():
        return out
    if private_exports is not None or source_patches:
        text = src.read_text()
        for old, new in source_patches or []:
            assert old in text, f"source patch target not found: {old!r}"
            text = text.replace(old, new)
        base = src.parent

        def _abs(m: re.Match) -> str:
            return f"{m.group(1)}{m.group(2)}{(base / m.group(3)).resolve()}{m.group(2)}"

        text = _REL_IMPORT.sub(_abs, text)
        if private_exports:
            text += "\nexport { " + ", ".join(private_exports) + " };\n"
        entry = CACHE / f"entry-ext-{digest}.ts"
        entry.write_text(text)
    else:
        entry = CACHE / f"entry-ext-{digest}.ts"
        entry.write_text(f"export * from {json.dumps(str(src.with_suffix('')))};\n")
    subprocess.run(
        ["node", str(HARNESS / "build.mjs"), str(entry), str(out)],
        check=True, cwd=HARNESS, env={**os.environ, "VETTING_ENGINE_ROOT": str(VE_ROOT)},
    )
    return out


def ts_call_batch_ext(
    module: str,
    fn: str,
    arg_lists: list[list],
    *,
    private_exports: Optional[list[str]] = None,
    source_patches: Optional[list[tuple[str, str]]] = None,
    prelude: str = "",
) -> list:
    bundle = _bundle_ext(module, private_exports, source_patches)
    proc = subprocess.run(
        ["node", "-e", _RUNNER, str(bundle), fn, prelude],
        input=json.dumps(arg_lists), capture_output=True, text=True, cwd=HARNESS,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-4000:])
    return json.loads(proc.stdout)
