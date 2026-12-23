"""Parity: brain/DomainCandidateContext.ts vs domain_candidate_context.py (+ the JSON.stringify port)."""
from __future__ import annotations

import random

from buddy.services.buddy.brain.domain_candidate_context import (
    candidate_context_paragraph,
    domain_candidate_context,
    js_json_stringify,
)
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MODULE = "server/services/alan/brain/DomainCandidateContext"

SCALARS = [None, "", "x", "NetSuite", "Oracle Manufacturing", 0, 1, 2.0, 2.5, 1e-7, 1e21, True, False, "é😀", " ", "\x01"]


def _val(rng: random.Random, depth: int = 0):
    r = rng.random()
    if depth < 2 and r < 0.15:
        return [_val(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    if depth < 2 and r < 0.25:
        return {rng.choice(["k", "1", "0", "10", "z", "a"]): _val(rng, depth + 1) for _ in range(rng.randint(0, 3))}
    return rng.choice(SCALARS)


def _claims(rng: random.Random) -> dict:
    def emp():
        e = {}
        for k in ("title", "company", "startDate", "endDate"):
            if rng.random() < 0.8:
                e[k] = rng.choice([None, "", "Engineer", "Acme", "2020-01", "  ", "😀"])
        return e

    def edu():
        e = {}
        for k in ("degree", "institution"):
            if rng.random() < 0.8:
                e[k] = rng.choice([None, "", "BSc", "MIT", " "])
        return e

    c = {"candidateName": "A", "appliedRole": rng.choice([None, "", "Data Scientist", "general"])}
    if rng.random() < 0.9:
        c["employment"] = [emp() for _ in range(rng.randint(0, 5))]
    if rng.random() < 0.9:
        c["education"] = [edu() for _ in range(rng.randint(0, 3))]
    return c


def _snapshot(rng: random.Random):
    r = rng.random()
    if r < 0.1:
        return rng.choice([None, {}, {"parsedResume": None}, {"parsedResume": []}, {"parsedResume": "str"}, {"parsedResume": {}}])
    pr = {}
    for k in ("skills", "skills_with_yoe", "summary", "experiences", "accomplishment_projects", "full_name", "email"):
        if rng.random() < 0.6:
            if k in ("experiences", "accomplishment_projects"):
                pr[k] = rng.choice([
                    None, "nope", [],
                    [rng.choice([None, "s", 3, {}, {kk: _val(rng) for kk in rng.sample(
                        ["title", "company", "skills", "description", "is_current", "location", "dates"], rng.randint(0, 5))}])
                     for _ in range(rng.randint(0, 4))],
                ])
            else:
                pr[k] = _val(rng)
    if rng.random() < 0.03:
        pr["summary"] = "y" * 40_001
    if rng.random() < 0.03:
        pr["summary"] = "😀" * 19_990  # 39_980 code units + overhead → over the UTF-16 limit
    return {"parsedResume": pr, "other": 1}


@requires_ts
def test_domain_candidate_context_matches_typescript():
    rng = random.Random(31337)
    cases = [[_snapshot(rng), _claims(rng)] for _ in range(600)]
    ts = ts_call_batch_ext(MODULE, "domainCandidateContext", cases)
    sources = set()
    for (snap, claims), expected in zip(cases, ts):
        assert normalize(domain_candidate_context(snap, claims)) == expected, snap
        sources.add(expected["source"])
    assert sources == {"parsedResume", "paragraph"}


@requires_ts
def test_candidate_context_paragraph_matches_typescript():
    rng = random.Random(77)
    cases = [[_claims(rng)] for _ in range(500)]
    ts = ts_call_batch_ext(MODULE, "candidateContextParagraph", cases)
    assert [candidate_context_paragraph(c) for (c,) in cases] == ts


def test_js_json_stringify_matches_node():
    """The JSON.stringify port, compared against Node's own JSON.stringify."""
    import json
    import subprocess

    from tests.parity.ts_bridge import available

    if not available():
        import pytest

        pytest.skip("node not available")
    rng = random.Random(3)
    values = [_val(rng) for _ in range(400)] + [{"b": 1, "2": 2, "1": 1, "01": 0}, [], {}, "\ud83d", -0.0, 123456789.125]
    for indent in (None, 2):
        script = (
            "const v=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            f"process.stdout.write(JSON.stringify(v.map(x=>JSON.stringify(x,null,{indent or 0}))))"
        )
        out = subprocess.run(["node", "-e", script], input=json.dumps(values), capture_output=True, text=True, check=True)
        assert [js_json_stringify(v, indent) for v in values] == json.loads(out.stdout)
