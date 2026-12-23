"""Parity: PromptSelectorService.ts (static prompt library, composePlan, fill, getNextPrompt)
vs prompt_selector_service.py. Redis/DB are bypassed: the TS instance is built from its
prototype and `getPlan` is scripted; the Python side gets the same plan."""
from __future__ import annotations

import copy
import random
from types import SimpleNamespace

from buddy.services.buddy import prompt_selector_service as ps
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MODULE = "server/services/alan/PromptSelectorService"
PRIVATE = ["LIB", "CATEGORY_PRIMARY_PROMPT", "DEFAULT_OPENING_IDS", "CHRONOLOGY_OVERVIEW_ID", "ROLE_CREDIBILITY_ID",
           "BEHAVIORAL_PLAUSIBILITY_ID", "DEFAULT_CLOSING_IDS", "valueOf"]
PRELUDE = """
self.__lib = () => ({ LIB: mod.LIB, CATEGORY_PRIMARY_PROMPT: mod.CATEGORY_PRIMARY_PROMPT,
  DEFAULT_OPENING_IDS: mod.DEFAULT_OPENING_IDS, CHRONOLOGY_OVERVIEW_ID: mod.CHRONOLOGY_OVERVIEW_ID,
  ROLE_CREDIBILITY_ID: mod.ROLE_CREDIBILITY_ID, BEHAVIORAL_PLAUSIBILITY_ID: mod.BEHAVIORAL_PLAUSIBILITY_ID,
  DEFAULT_CLOSING_IDS: mod.DEFAULT_CLOSING_IDS });
self.__compose = (claims, issues) => { const p = self.composePlan(claims, issues); delete p.generatedAt; return p; };
self.__fill = (t, claim, extras) => self.fill(t, claim, extras);
self.__next = async (plan, idx, cls) => { self.getPlan = async () => plan; return await self.getNextPrompt('s', idx, cls); };
"""

CATS = ["identity", "education", "employment", "credential", "role_capability", "other"]
IMPS = ["high", "medium", "low", None]


def _claim(rng: random.Random, i: int) -> dict:
    norm = rng.choice([
        None, [], "str",
        {k: rng.choice([None, "", "Acme", "MIT", "Physics", "Python", "Led infra", 3, "Zoë Café"])
         for k in rng.sample(["company_name", "company", "institution_name", "institution", "major", "program", "degree",
                               "capability", "skill", "summary", "description", "x"], rng.randint(0, 6))},
    ])
    return {
        "claimId": rng.choice([f"clm_{i:02d}", f"clm_{i:02d}", "", None]),
        "category": rng.choice(CATS),
        "importance": rng.choice(IMPS),
        "subtype": rng.choice([None, "", "role", "degree"]),
        "normalized": norm,
    }


def _issue(rng: random.Random, i: int) -> dict:
    return {"issueId": f"tl_gap_{i}", "severity": rng.choice(["high", "medium", "low"]),
            "description": rng.choice(["8 month gap", None, "", "overlap {{company}}"])}


def _ns_claim(c: dict):
    return SimpleNamespace(claim_id=c["claimId"], category=c["category"], importance=c["importance"],
                           subtype=c["subtype"], normalized=c["normalized"])


def _ns_issue(i: dict):
    return SimpleNamespace(issue_id=i["issueId"], severity=i["severity"], description=i["description"])


def _svc():
    return ps.PromptSelectorService.__new__(ps.PromptSelectorService)


@requires_ts
def test_static_library_is_verbatim():
    ts = ts_call_batch_ext(MODULE, "proto:PromptSelectorService.__lib", [[]], private_exports=PRIVATE, prelude=PRELUDE)[0]
    assert normalize(ps.LIB) == ts["LIB"]
    assert normalize(ps.CATEGORY_PRIMARY_PROMPT) == ts["CATEGORY_PRIMARY_PROMPT"]
    assert ps.DEFAULT_OPENING_IDS == ts["DEFAULT_OPENING_IDS"]
    assert ps.DEFAULT_CLOSING_IDS == ts["DEFAULT_CLOSING_IDS"]
    assert (ps.CHRONOLOGY_OVERVIEW_ID, ps.ROLE_CREDIBILITY_ID, ps.BEHAVIORAL_PLAUSIBILITY_ID) == (
        ts["CHRONOLOGY_OVERVIEW_ID"], ts["ROLE_CREDIBILITY_ID"], ts["BEHAVIORAL_PLAUSIBILITY_ID"])


@requires_ts
def test_compose_plan_matches_typescript():
    rng = random.Random(9)
    cases = []
    for _ in range(400):
        claims = [_claim(rng, i) for i in range(rng.randint(0, 8))]
        issues = [_issue(rng, i) for i in range(rng.randint(0, 3))]
        cases.append([claims, issues])
    ts = ts_call_batch_ext(MODULE, "proto:PromptSelectorService.__compose", cases, private_exports=PRIVATE, prelude=PRELUDE)
    svc = _svc()
    for (claims, issues), expected in zip(cases, ts):
        got = svc._compose_plan([_ns_claim(c) for c in claims], [_ns_issue(i) for i in issues])
        got.pop("generatedAt")
        assert normalize(got) == expected, (claims, issues)


@requires_ts
def test_fill_matches_typescript():
    rng = random.Random(10)
    templates = [p["text"] for p in ps.LIB.values()] + [
        "{{ company }} / {{company_name}} / {{ institution }} / {{\x1cmajor}} / {{é}} / {{constructor}} / {{__proto__}} / {{ x y }}",
        "{{}} {{a}}{{b}} {{ claim_summary }} {{toString}}", "no tokens",
    ]
    cases = []
    for i in range(400):
        claim = rng.choice([None, _claim(rng, i)])
        extras = rng.choice([{}, {"issue_description": rng.choice([None, "", "gap"])}, {"company": "Override"}])
        cases.append([rng.choice(templates), claim, extras])
    ts = ts_call_batch_ext(MODULE, "proto:PromptSelectorService.__fill", cases, private_exports=PRIVATE, prelude=PRELUDE)
    svc = _svc()
    for (t, claim, extras), expected in zip(cases, ts):
        assert svc._fill(t, _ns_claim(claim) if claim else None, extras) == expected, (t, claim, extras)


@requires_ts
def test_get_next_prompt_matches_typescript():
    rng = random.Random(11)
    svc = _svc()
    cases = []
    for _ in range(400):
        claims = [_claim(rng, i) for i in range(rng.randint(0, 6))]
        plan = svc._compose_plan([_ns_claim(c) for c in claims], [])
        plan.pop("generatedAt")
        idx = rng.randint(-2, len(plan["nodes"]) + 1)
        cls = rng.choice([None, "inconsistent", "unclear", "generic", "specific", ""])
        cases.append([plan, idx, cls])
    ts = ts_call_batch_ext(MODULE, "proto:PromptSelectorService.__next", copy.deepcopy(cases), private_exports=PRIVATE, prelude=PRELUDE)
    for (plan, idx, cls), expected in zip(cases, ts):
        svc.get_plan = lambda _sid, plan=plan: plan
        got = svc.get_next_prompt("s", idx, cls)
        assert normalize(got) == expected, (idx, cls)
    # (the library always places a primary's follow-up right after it, so a pivot
    # lands on the same node as plain advancement — parity covers both paths.)
