"""Parity: brain/M1V10Normalizer.ts + brain/M1DomainNormalizer.ts vs their Python ports,
on generated plan JSON variants (v10 / pv2.5 / domain / malformed)."""
from __future__ import annotations

import copy
import random
import re

from buddy.services.buddy.brain import m1_domain_normalizer as dn
from buddy.services.buddy.brain import m1_v10_normalizer as vn
from buddy.services.buddy.brain.domain_interview import DOMAIN_STAGE_IDS
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

V10 = "server/services/alan/brain/M1V10Normalizer"
DOM = "server/services/alan/brain/M1DomainNormalizer"

BRANCH_KEYS = sorted(vn.KNOWN_BRANCH_KEYS) + ["ifDepartureUnclear", "", "constructor", "IfEvasive"]
TEXTS = [None, "", "  ", "﻿", "\x1c", "Tell me more?", "What did you own?", 3, True, ["q"], {"question": "x"}]
CAMEL_IDS = [re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), i) for i in DOMAIN_STAGE_IDS]
GENERAL_IDS = ["opening", "closing", "employment1", "employment2", "employmentSkim1", "education1", "projectFocus", "identity"]


def _branches(rng: random.Random, depth: int = 0):
    r = rng.random()
    if r < 0.1:
        return rng.choice([None, "x", 5, [], {}])
    if r < 0.55:
        items = []
        for _ in range(rng.randint(0, 5)):
            if rng.random() < 0.1:
                items.append(rng.choice([None, "s", 1, []]))
                continue
            it = {"key": rng.choice(BRANCH_KEYS + [None, 7]), "question": rng.choice(TEXTS)}
            if depth < 2 and rng.random() < 0.2:
                it["branches"] = _branches(rng, depth + 1)
            items.append(it)
        return items
    out = {}
    for _ in range(rng.randint(0, 5)):
        k = rng.choice(BRANCH_KEYS)
        if depth < 2 and rng.random() < 0.3:
            out[k] = {"question": rng.choice(TEXTS), "branches": _branches(rng, depth + 1)}
        else:
            out[k] = rng.choice(TEXTS)
    return out


def _stage(rng: random.Random, domainish: bool):
    if rng.random() < 0.04:
        return rng.choice([None, "stage", 3, []])
    ids = (list(DOMAIN_STAGE_IDS) + CAMEL_IDS) if domainish else GENERAL_IDS
    st = {
        "stageId": rng.choice(list(ids) + [None, "", "  custom_stage ", "offScript", 5, "  " + rng.choice(list(ids)) + " "]),
        "primaryQuestion": rng.choice(TEXTS),
        "branches": _branches(rng),
    }
    for k, choices in {
        "stageLabel": [None, "", "Label"],
        "stageType": ["substantive", "opening", None],
        "targetClaim": [None, "Acme", 3],
        "depthBudget": [None, 0, 1, 2, 3, 4, -1, 2.5, 1.5, 0.5, "2", " 3x", "abc", True, 1e300],
        "skippable": [None, True, False, "true", 0],
        "primaryQuestionSpecific": TEXTS,
        "primaryQuestionGeneric": [None, "generic?", 4],
        "toolSlot": [None, "Apache Superset", {"jobTool": " dbt ", "role": "primary"}, {"jobTool": ""}, {"jobTool": 3}, {"role": "x"}, ["x"]],
        "toolSlots": [None, "x", [], [{"jobTool": "Airflow"}, "DBT", {"jobTool": "dbt", "role": 5}, None, {"jobTool": "Looker", "role": "secondary"}]],
        "resumeAlternatives": [None, [], ["NetSuite", " NetSuite ", "", 3, "Oracle"], "x"],
        "jdSiblingTools": [None, ["Tableau", "Tableau"]],
        "depthTier": [None, "hands_on", "HANDS-ON", "handsOn", "surface", "SURFACE", "deep", 3],
        "extra": [1, {"a": 1}],
    }.items():
        if rng.random() < 0.5:
            st[k] = rng.choice(choices)
    return st


def _plan(rng: random.Random):
    r = rng.random()
    if r < 0.03:
        return rng.choice([None, [], "plan", 3, {}])
    domainish = rng.random() < 0.5
    plan = {"stages": [_stage(rng, domainish) for _ in range(rng.randint(0, 8))]}
    if rng.random() < 0.05:
        plan["stages"] = rng.choice([None, "x", {}])
    for k, choices in {
        "openingMessage": [None, "", "Hi!", "  "],
        "closingMessage": [None, "", "Bye", 3],
        "candidateAddendum": [None, {}, {"primaryQuestion": "Anything else?"}, {"stageId": "addendumX", "primaryQuestion": " "}, "x", []],
        "planVersion": [None, "M1_domain_v5.1", "m1-domain", "m1domain", "M1_DOMAİN", "m1_dom", "pv2.5", 5],
        "sessionMeta": [None, "x", {}, {"domain": "BI", "application": "Superset"}, {"domain": " ", "application": "x"},
                        {"domain": " Data Eng ", "application": " Airflow ", "applications": ["dbt", "Airflow", " airflow", 3]},
                        {"applications": []}, {"applications": "dbt"}],
        "candidateName": [None, "", "Priya", 3],
        "role": [None, "", "Data Engineer"],
        "promptShape": [None, "v9"],
    }.items():
        if rng.random() < 0.45:
            plan[k] = rng.choice(choices)
    return plan


def _ctx(rng: random.Random):
    c = {
        "candidateName": rng.choice(["Candidate", "Priya Sharma", ""]),
        "domain": rng.choice(["", "Business Intelligence", " BI "]),
        "application": rng.choice(["", "Apache Superset", " dbt "]),
    }
    if rng.random() < 0.7:
        c["applications"] = rng.choice([[], ["Apache Superset", "dbt"], ["dbt", " DBT ", ""], ["x"]])
    return c


def _cases(seed: int, n: int):
    rng = random.Random(seed)
    return [_plan(rng) for _ in range(n)]


@requires_ts
def test_v10_shape_detection_and_normalize():
    plans = _cases(101, 700)
    ts_shape = ts_call_batch_ext(V10, "isV10PlanShape", [[p] for p in plans])
    assert [vn.is_v10_plan_shape(p) for p in plans] == ts_shape
    assert 50 < sum(ts_shape) < 650
    ts_norm = ts_call_batch_ext(V10, "normalizeV10Plan", [[p] for p in plans])
    for p, expected in zip(plans, ts_norm):
        assert normalize(vn.normalize_v10_plan(copy.deepcopy(p))) == expected, p


@requires_ts
def test_branches_to_record():
    rng = random.Random(202)
    vals = [_branches(rng) for _ in range(800)]
    ts = ts_call_batch_ext(V10, "branchesToRecord", [[v] for v in vals])
    for v, expected in zip(vals, ts):
        assert normalize(vn.branches_to_record(copy.deepcopy(v))) == expected, v


@requires_ts
def test_domain_shape_detection_and_canonical_ids():
    plans = _cases(303, 700)
    ts_shape = ts_call_batch_ext(DOM, "isDomainPlanShape", [[p] for p in plans])
    assert [dn.is_domain_plan_shape(p) for p in plans] == ts_shape
    assert 50 < sum(ts_shape) < 690
    ids = list(DOMAIN_STAGE_IDS) + CAMEL_IDS + [" " + i + "\t" for i in CAMEL_IDS] + GENERAL_IDS + [None, 3, "", "﻿opening"]
    ts = ts_call_batch_ext(DOM, "canonicalDomainStageId", [[i] for i in ids])
    assert [dn.canonical_domain_stage_id(i) for i in ids] == ts


@requires_ts
def test_normalize_domain_plan():
    rng = random.Random(404)
    cases = [[p, _ctx(rng)] for p in _cases(405, 700)]
    ts = ts_call_batch_ext(DOM, "normalizeDomainPlan", copy.deepcopy(cases))
    for (p, c), expected in zip(cases, ts):
        assert normalize(dn.normalize_domain_plan(copy.deepcopy(p), c)) == expected, (p, c)


@requires_ts
def test_domain_private_helpers():
    priv = ["clampDepthBudget", "humanise", "stringArray", "normalizeApplications"]
    vals = [None, 0, 1, 2, 3, 4, -1, 2.5, 1.5, 0.5, 2.4999, "2", " 3x", " 2", "\x1c2", "abc", True, "", "-0", "+2", "0x2"]
    ts = ts_call_batch_ext(DOM, "clampDepthBudget", [[v] for v in vals], private_exports=priv)
    assert [dn._clamp_depth_budget(v) for v in vals] == ts
    ids = ["practical_workflow", "domainStage3", "foo-bar_baz", "aB", "x__y", "édition_x", "", "already Human"]
    ts = ts_call_batch_ext(DOM, "humanise", [[i] for i in ids], private_exports=priv)
    assert [dn._humanise(i) for i in ids] == ts
    arrs = [None, "x", [], ["a", " a", "a ", "b", 3, "", "﻿"], ["A", "a"]]
    ts = ts_call_batch_ext(DOM, "stringArray", [[a] for a in arrs], private_exports=priv)
    assert [dn._string_array(a) for a in arrs] == ts
    apps = [[a, f] for a in arrs for f in ["", "a", " A ", "c", "﻿z"]]
    ts = ts_call_batch_ext(DOM, "normalizeApplications", apps, private_exports=priv)
    assert [dn._normalize_applications(a, f) for a, f in apps] == ts
