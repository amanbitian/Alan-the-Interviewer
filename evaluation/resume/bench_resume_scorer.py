"""Benchmark the Resume Scorer on evaluation-set résumés: speed, validity, consistency.

  .venv-win/Scripts/python.exe evaluation/resume/bench_resume_scorer.py [N] [--no-model]

Uses a throwaway SQLite database and the dual-GPU gateway (127.0.0.1:18090; résumé
calls go to the background model). For each résumé:
  * quality score (deterministic + model checks) and the time each model call took;
  * job match against its OWN job description and against an UNRELATED one (validity:
    the own-job score should be clearly higher);
  * a second, uncached run of the model checks on the first few résumés (consistency).
Writes evaluation/resume/results/bench-<timestamp>.json.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.mkdtemp(prefix="resume-bench-"))
os.environ.update({
    "BUDDY_LLM_RUNTIME": "amd_dual_gpu", "BUDDY_AMD_GATEWAY_URL": "http://127.0.0.1:18090", "BUDDY_AMD_PROJECT": "buddy-resume-bench",
    "BUDDY_DATABASE_URL": f"sqlite:///{(WORK / 'bench.db').as_posix()}", "BUDDY_DATA_DIR": str(WORK / "media"),
    "BUDDY_AUTH_DISABLED": "true", "BUDDY_LLM_THINK_CALL_TYPES": "qa_no_reasoning", "BUDDY_AMD_SUPPRESS_THINKING": "true",
    "BUDDY_FIDELITY_MODE": "improved", "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1",
})
sys.path.insert(0, str(ROOT / "backend"))

from buddy.db import init_db  # noqa: E402

init_db()
from buddy.services.resume import assessment, semantic  # noqa: E402

import re  # noqa: E402

# ── optional: a flexible heading rule (to measure what it would change) ──────
_KEYWORDS = [  # first match wins
    ("projects", r"project"), ("experience", r"experience|employment|work history|career|positions|professional background"),
    ("education", r"education|academic|degree|qualification"), ("credentials", r"certif|licen|credential|training|courses"),
    ("research", r"publication|research|patent|presentation"),
    ("skills", r"skill|competenc|technolog|tools|expertise|methods|practice"),
    ("summary", r"summary|profile|objective|about|focus|overview"),
    ("other", r"award|language|volunteer|interest|activit|reference|honou?r"),
]


def flexible_section(line: str, index: int) -> str | None:
    exact = next((kind for kind, alias in assessment.SECTION_ALIASES.items() if re.fullmatch(alias, line.rstrip(":"), re.I)), None)
    if exact:
        return exact
    bare = line.rstrip(":").strip()
    words = bare.split()
    if index == 0 or not (1 <= len(words) <= 6) or len(bare) > 60 or bare.endswith(".") or re.search(r"\d", bare):
        return None
    if not (bare.isupper() or line.endswith(":")):
        return None
    lowered = bare.lower()
    return next((kind for kind, pattern in _KEYWORDS if re.search(pattern, lowered)), "other")


def flexible_spans(text: str, pages=None) -> list[dict]:
    spans, section, offset, seen = [], "intro", 0, 0
    for line_number, raw in enumerate(text.split("\n"), 1):
        line = assessment.plain(raw)
        heading = flexible_section(line, seen) if line else None
        if line:
            seen += 1
        if heading:
            section = heading
        if line:
            spans.append({"id": f"L{line_number}", "line": line_number, "start": offset, "end": offset + len(raw),
                          "section": section, "text": line, "heading": bool(heading),
                          "bullet": bool(re.match(r"\s*[-*•◦▪]\s+", raw)) or bool(assessment.ACTION.match(line)), "page": None})
        offset += len(raw) + 1
    return spans


if "--flex" in sys.argv:
    assessment.spans_for = flexible_spans

N = int(next((a for a in sys.argv[1:] if a.isdigit()), 8))
USE_MODEL = "--no-model" not in sys.argv
CONSISTENCY = 3

calls: list[dict] = []
_real_run = semantic._run


def _timed_run(kind, instruction, data, fields, max_tokens, cancelled):
    t0 = time.time()
    rows = _real_run(kind, instruction, data, fields, max_tokens, cancelled)
    calls.append({"kind": kind, "ms": int((time.time() - t0) * 1000), "rows": len(rows),
                  "inputs": len(data.get("lines") or data.get("requirements") or [])})
    return rows


semantic._run = _timed_run

rows = [json.loads(l) for l in (ROOT / "evaluation/dataset/data/scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
# spread across families so the "unrelated job" is really unrelated
picked = [r for r in rows if r.get("resumeText")]
step = max(1, len(picked) // N)
picked = picked[::step][:N]
unrelated = {r["id"]: picked[(i + len(picked) // 2) % len(picked)] for i, r in enumerate(picked)}
settings = {"modelConfig": semantic.model_config(), "role": "", "level": "", "locale": "en"}
no = lambda: False  # noqa: E731

results = []
for i, r in enumerate(picked):
    text = r["resumeText"]
    spans = assessment.spans_for(text)
    content = assessment.professional(spans)
    t0 = time.time()
    n_calls = len(calls)
    checks = assessment.deterministic(spans, role=r["role"], level="")
    feedback = []
    if USE_MODEL:
        model_checks, feedback = semantic.evaluate(f"bench-{r['id']}-a", content, {**settings, "role": r["role"]}, no)
        checks.extend(model_checks)
    keys = {(c["category"], c["name"]): c for c in checks}
    checks = [keys.get((cat, name)) or assessment.check(cat, name, None) for cat, names in assessment.CHECKS.items() for name in names]
    q = assessment.quality(checks)
    quality_s = time.time() - t0
    adj = (lambda rws, cont: semantic.adjudicate(rws, cont, no)) if USE_MODEL else None
    t1 = time.time()
    own = assessment.match_job(r["jd"], spans, adj)
    other_jd = unrelated[r["id"]]["jd"]
    other = assessment.match_job(other_jd, spans, adj)
    match_s = time.time() - t1
    item = {
        "id": r["id"], "role": r["role"], "unrelatedRole": unrelated[r["id"]]["role"],
        "lines": len(content), "workLines": len([s for s in content if s["section"] in assessment.WORK]),
        "quality": q["score"], "qualityCoverage": q["coverage"],
        "breakdown": {k: v["score"] for k, v in q["breakdown"].items()},
        "unknownChecks": sum(1 for c in checks if c["rating"] is None and c["status"] not in ("not_applicable",)),
        "ownMatch": own["score"], "ownCoverage": own["coverage"], "ownRequirements": len(own["requirements"]),
        "ownStatuses": {s: sum(1 for x in own["requirements"] if x["status"] == s) for s in ("supported", "partial", "mentioned", "not_evidenced", "unavailable", "below_requirement")},
        "unrelatedMatch": other["score"], "unrelatedCoverage": other["coverage"],
        "qualitySeconds": round(quality_s, 1), "matchSeconds": round(match_s, 1), "modelCalls": calls[n_calls:],
    }
    if USE_MODEL and i < CONSISTENCY:
        again, _ = semantic.evaluate(f"bench-{r['id']}-b", content, {**settings, "role": r["role"]}, no)
        first = {(c["category"], c["name"]): c["rating"] for c in checks}
        diffs = [abs(first[(c["category"], c["name"])] - c["rating"]) for c in again
                 if c["rating"] is not None and first.get((c["category"], c["name"])) is not None]
        item["consistency"] = {"compared": len(diffs), "meanAbsDiff": round(mean(diffs), 3) if diffs else None,
                               "maxAbsDiff": max(diffs) if diffs else None}
    results.append(item)
    print(f"{r['id']} {r['role'][:38]:38} | lines {item['lines']:3} | quality {item['quality']} (cov {item['qualityCoverage']}%) "
          f"| own job {item['ownMatch']} vs unrelated {item['unrelatedMatch']} | {item['qualitySeconds']}s + {item['matchSeconds']}s "
          f"| model calls {len(item['modelCalls'])}" + (f" | rerun diff {item['consistency']['meanAbsDiff']}" if "consistency" in item else ""),
          flush=True)

out = ROOT / "evaluation" / "resume" / "results"
out.mkdir(parents=True, exist_ok=True)
path = out / f"bench-{time.strftime('%Y%m%d-%H%M%S')}{'-nomodel' if not USE_MODEL else ''}{'-flex' if '--flex' in sys.argv else ''}.json"
path.write_text(json.dumps({"useModel": USE_MODEL, "results": results, "calls": calls}, indent=1), encoding="utf-8")
by_kind = {}
for c in calls:
    by_kind.setdefault(c["kind"], []).append(c["ms"])
print("model calls:", {k: {"n": len(v), "meanSec": round(mean(v) / 1000, 1), "maxSec": round(max(v) / 1000, 1)} for k, v in by_kind.items()})
print("wrote", path)
