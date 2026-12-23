"""Parity: brain/ClaimNormalizer.ts module-private pure helpers vs claim_normalizer.py.

`loadClaims` / `loadTimelineIssues` hit the DB; their DB-free cores (seniority changes,
legacy-type → CHR rule mapping, field pickers, name recovery) are module-private in TS,
so they are exported from a temp copy of the file (see `_bridge_ext`).
"""
from __future__ import annotations

import random
from types import SimpleNamespace

from buddy.services.buddy.brain import claim_normalizer as cn
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MODULE = "server/services/alan/brain/ClaimNormalizer"
PRIVATE = [
    "mapLegacyTypeToChrRule", "titleRank", "detectSeniorityChanges", "stringField", "numberField",
    "claimImportance", "extractCandidateName", "nameFromRawProfile",
]

TITLES = [
    None, "", "CEO", "Co-founder", "cofounder", "Founder & CTO", "VP Sales", "Vice President", "Director",
    "Head of Data", "Principal Engineer", "Staff Engineer", "Senior Manager", "Sr Manager", "Engineering Manager",
    "Sr. Director", "Associate Director", "Senior Engineer", "Sr. Dev", "Tech Lead", "Manager", "Mgr", "Mid-level",
    "mid level dev", "Junior Dev", "Jr. Analyst", "Associate", "Intern", "Trainee", "Apprentice", "Graduate Engineer",
    "Software Engineer", "Chef", "éjunior", "SENIOR", "leader", "mgr.", "Ｓenior", "chief of staff",
]
DATES = [None, "", "2020-01", "2019-12", "2020-1", "2018", "Jan 2020", "jan 2020", "present", "2021-06", "2015-03", "2020/01"]
LEGACY = [
    "employment_overlap", "concurrent_multi_employment", "timeline_gap", "sub_tenure_jumps", "yoe_inconsistency",
    "implausible_progression", "education_employment_overlap", "future_start_date", "recent_trailing_gap",
    "concurrent_present_employment", "", "unknown", "TIMELINE_GAP",
]
VALUES = [None, "", "x", "Alice", 0, 1, 2019, 2019.5, "2019", "2019a", " 2019", "0012", True, [], {}, "١٢"]


def _ts(fn, cases):
    return ts_call_batch_ext(MODULE, fn, cases, private_exports=PRIVATE)


@requires_ts
def test_map_legacy_and_title_rank_and_importance():
    assert [cn._map_legacy_type_to_chr_rule(t) for t in LEGACY] == _ts("mapLegacyTypeToChrRule", [[t] for t in LEGACY])
    assert [cn._title_rank(t) for t in TITLES] == _ts("titleRank", [[t] for t in TITLES])
    imps = ["high", "medium", "low", "HIGH", "", None, "critical"]
    assert [cn._claim_importance(i) for i in imps] == _ts("claimImportance", [[i] for i in imps])


@requires_ts
def test_detect_seniority_changes_matches_typescript():
    rng = random.Random(99)
    cases = []
    for _ in range(500):
        emps = [
            {"company": rng.choice(["A", "B", None, "C"]), "title": rng.choice(TITLES), "startDate": rng.choice(DATES)}
            for _ in range(rng.randint(0, 6))
        ]
        cases.append([emps])
    ts = _ts("detectSeniorityChanges", cases)
    fired = 0
    for (emps,), expected in zip(cases, ts):
        assert normalize(cn._detect_seniority_changes(emps)) == expected, emps
        fired += len(expected)
    assert fired > 100


@requires_ts
def test_field_pickers_match_typescript():
    rng = random.Random(5)
    keysets = [["a"], ["a", "b"], ["b", "a"], ["c"]]
    cases = []
    for _ in range(400):
        obj = rng.choice([None, {}, {k: rng.choice(VALUES) for k in rng.sample(["a", "b", "c"], rng.randint(0, 3))}])
        cases.append([obj, *rng.choice(keysets)])
    assert [cn._string_field(*c) for c in cases] == _ts("stringField", cases)
    assert normalize([cn._number_field(*c) for c in cases]) == _ts("numberField", cases)


@requires_ts
def test_name_recovery_matches_typescript():
    rng = random.Random(11)
    names = [None, "", "Ada", "Lovelace", "Ada Lovelace", 5]
    claim_cases, raw_cases = [], []
    for _ in range(400):
        claims = []
        for _ in range(rng.randint(0, 3)):
            norm = {k: rng.choice(names) for k in rng.sample(["candidate_name", "name", "full_name", "x"], rng.randint(0, 3))}
            claims.append({"normalized": norm if rng.random() > 0.05 else None})
        claim_cases.append([claims])
        raw = rng.choice([
            None, {}, {"parsedResume": None},
            {"parsedResume": {k: rng.choice(names) for k in rng.sample(["full_name", "first_name", "last_name"], rng.randint(0, 3))}},
            {"parsedResume": {"first_name": rng.choice(names)}, "applicationData": {"fullName": rng.choice(names)}},
            {"applicationData": rng.choice([None, {}, {"fullName": "App"}])},
        ])
        raw_cases.append([raw])
    ts = _ts("extractCandidateName", claim_cases)
    py = [cn._extract_candidate_name([SimpleNamespace(normalized=c["normalized"]) for c in claims]) for (claims,) in claim_cases]
    assert py == ts
    assert [cn._name_from_raw_profile(r) for (r,) in raw_cases] == _ts("nameFromRawProfile", raw_cases)
