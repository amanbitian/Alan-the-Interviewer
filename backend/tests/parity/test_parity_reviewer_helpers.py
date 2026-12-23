"""Parity: ReviewerService pure helpers vs the ORIGINAL TypeScript.

* `ReviewerService.capturedAtFromGcsPath` (private static) — via the TS bridge,
  over random keys covering 9–18 digit epochs (incl. years > 9999 and Invalid
  Dates that make `toISOString()` throw), non-matching names and paths.
* `Math.round` / `round4` / `str.slice(0, n)` — the JS builtins the service
  relies on, evaluated by Node directly.
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess

import pytest

from buddy.services.buddy.reviewer_service import (
    ReviewerService,
    _js_round,
    _js_slice_utf16,
    round4,
)
from tests.parity.ts_bridge import VE_ROOT

TS_FILE = VE_ROOT / "server/services/alan/ReviewerService.ts"


def _ts_captured_at_batch(paths: list[str]) -> list:
    """Run the ORIGINAL `capturedAtFromGcsPath` body under Node. (The TS bridge
    cannot bundle ReviewerService.ts — it imports a directory module the bundler
    does not resolve — so the method's source is lifted verbatim from the file
    and only its type annotations are dropped.)"""
    import re

    src = TS_FILE.read_text()
    m = re.search(r"private static capturedAtFromGcsPath\(gcsPath: string\): string \| null \{", src)
    start = m.end() - 1
    depth, i = 0, start
    while True:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        if depth == 0:
            break
        i += 1
    body = src[start + 1 : i]
    script = (
        "const f=function(gcsPath){" + body + "};"
        "const out=JSON.parse(process.argv[1]).map(p=>{try{return f(p)}catch(e){return {__error__:String(e.message)}}});"
        "process.stdout.write(JSON.stringify(out));"
    )
    proc = subprocess.run(["node", "-e", script, json.dumps(paths)], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


requires_ts = pytest.mark.skipif(
    not (shutil.which("node") and TS_FILE.exists()), reason="node or the vetting_engine repo not available"
)


def _py_captured(path):
    try:
        return ReviewerService._captured_at_from_gcs_path(path)
    except ValueError as err:
        return {"__error__": str(err)}


@requires_ts
def test_captured_at_from_gcs_path_parity():
    rng = random.Random(5037)
    cases = [
        "buddy/s/face_snapshots/1790000000123-abc.jpg",
        "1790000000123-x.jpg",
        "legacy.jpg",
        "",
        "a/b/c/",
        "buddy/s/face_snapshots/123456789-x.jpg",  # 9 digits — no match
        "buddy/s/face_snapshots/1234567890-x.jpg",  # 10 digits
        "buddy/s/face_snapshots/99999999999999999-x.jpg",  # > 8.64e15 → RangeError
        "buddy/s/face_snapshots/8640000000000000-x.jpg",  # max JS date
        "buddy/s/face_snapshots/8640000000000001-x.jpg",
        "buddy/s/face_snapshots/253402300800000-x.jpg",  # year 10000
        "buddy/s/face_snapshots/000000000000-x.jpg",
        "buddy/s/face_snapshots/1790000000123_abc.jpg",
        "x/1790000000123-/y.jpg",
    ]
    for _ in range(400):
        digits = rng.randint(8, 18)
        num = "".join(rng.choice("0123456789") for _ in range(digits))
        sep = rng.choice(["-", "-", "-", "_", ""])
        prefix = rng.choice(["", "buddy/x/face_snapshots/", "a/b/"])
        cases.append(f"{prefix}{num}{sep}{rng.choice(['abc.jpg', 'x', ''])}")
    ts = _ts_captured_at_batch(cases)
    for case, expected in zip(cases, ts):
        got = _py_captured(case)
        if isinstance(expected, dict) and "__error__" in expected:
            assert isinstance(got, dict) and "__error__" in got, (case, expected, got)
        else:
            assert got == expected, (case, expected, got)


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_js_round_round4_slice_parity():
    rng = random.Random(853)
    values = [0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 0.49999999999999994, -0.49999999999999994, 1e-9, 4503599627370495.5]
    values += [rng.uniform(-1000, 1000) for _ in range(300)]
    values += [round(rng.uniform(-50, 50), 1) + 0.05 for _ in range(200)]
    values += [rng.randint(-10**6, 10**6) / 2 for _ in range(200)]
    texts = ["", "abc", "n" * 199 + "\U0001F600xyz", "\U0001F600" * 150, "ünïcödé" * 40]
    script = (
        "const v=JSON.parse(process.argv[1]);const t=JSON.parse(process.argv[2]);"
        "const r4=n=>Math.round(n*10000)/10000;"
        "process.stdout.write(JSON.stringify({round:v.map(x=>Math.round(x)),r4:v.map(r4),"
        "slice:t.map(s=>s.slice(0,200))}));"
    )
    out = json.loads(
        subprocess.run(
            ["node", "-e", script, json.dumps(values), json.dumps(texts)], capture_output=True, text=True, check=True
        ).stdout
    )
    assert [_js_round(v) for v in values] == [int(x) for x in out["round"]]
    assert [round4(v) for v in values] == out["r4"]
    assert [_js_slice_utf16(t, 200) for t in texts] == out["slice"]
