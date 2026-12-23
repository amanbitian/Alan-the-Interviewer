"""Parity: pure helper functions of the Buddy type / domain modules vs the
ORIGINAL TypeScript, on hundreds of generated inputs each.

Covers score.ts (label / status mappers, deriveFinalVerdict, score→label),
claimScore.ts (normaliseClaimVerdict), domainScore.ts (recomputeDomainDecision
— return value AND the mutated `output` — countEvidence, snakeCase), plan.ts
helpers, DomainInterview.ts, DomainToolRuleout.ts, EvalConfig.moreSevereRouting
and BuildInfo.shortSha. Calls go through tools/ts_parity/shims/exports.ts so
the (mutated) arguments come back too; a TS throw must be a Python raise.
"""
from __future__ import annotations

import copy
import json
import random

import pytest

from buddy.services.buddy.brain import domain_interview as di
from buddy.services.buddy.brain import domain_tool_ruleout as dtr
from buddy.services.buddy.brain import eval_config as ec
from buddy.services.buddy.brain.build_info import short_sha
from buddy.services.buddy.brain.types import claim_score as cs
from buddy.services.buddy.brain.types import domain_score as ds
from buddy.services.buddy.brain.types import plan as pl
from buddy.services.buddy.brain.types import score as sc
from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch

TS = "server/services/alan/"
N = 400

WORDS = [
    "", " ", "PASS", "pass", " Pass ", "SUPPORTED", "support", "Concerning", "CONCERN", "UNCERTAIN", "uncertain",
    "verified", "likelyTrue", "LIKELYTRUE", "likely_true", "unverified", "Uncertain ", "highRisk", "HIGHRISK",
    "inconsistent", "partial", "Partially Supported", "PARTIALLYSUPPORTED", "partial_support", "﻿PASS",
    " verified ", "\x85PASS", "\x1cverified", "ß", "x", "Excel", "Microsoft Excel", "Power BI",
    "Microsoft Power BI", "Apache Superset", "Superset", "superset", "SQL", "dbt", "Airflow", "Oracle E-Business Suite",
    "Oracle Financials", "C++", "C#", ".NET", "Node.js", "node", "Café", "CAFÉ", "Tableau Desktop", "Desktop",
    "Constructor", "a.b", "(x)", "R", "Go", "$$cash", "Cash$&", "Looker Studio", "looker", "😀 Emoji Tool",
    "tooGeneric", "evasive", "specific", "insufficient", "workflowFragmented", "verificationSubjective",
    "noCompanyNamed", "unclear", "scopeMismatch", "ifTooGeneric",
]


def _r(seed):
    return random.Random(seed)


def _word(rnd):
    return rnd.choice(WORDS)


def _maybe(rnd, v, p=0.15):
    return None if rnd.random() < p else v


def run(module, fn, arg_lists):
    return ts_call_batch(TS + module, "__shim.call", [[fn, a] for a in arg_lists], shim="exports")


def check(module, fn, py_fn, arg_lists, compare_args=False):
    expected = run(module, fn, arg_lists)
    bad = []
    for args, exp in zip(arg_lists, expected):
        py_args = copy.deepcopy(args)
        try:
            got = {"result": normalize(py_fn(*py_args))}
        except Exception as err:  # noqa: BLE001
            got = {"error": repr(err)}
        if "result" not in exp and "error" not in exp:
            # TS returned a function (JSON drops it): the Object.prototype
            # lookup quirk — `ALIASES['constructor']` is `Object` in JS. Not
            # replicated in Python by design (documented deviation).
            assert "constructor" in json.dumps(args).lower() or "__proto__" in json.dumps(args), args
            continue
        if "error" in exp or "error" in got:
            ok = ("error" in exp) == ("error" in got)
        else:
            ok = got["result"] == exp["result"]
            if ok and compare_args:
                ok = normalize(py_args) == exp["args"]
        if not ok:
            bad.append((args, exp, got, normalize(py_args)))
    assert not bad, f"{fn}: {len(bad)}/{len(arg_lists)} mismatches; first: {bad[0]!r}"
    return len(arg_lists)


# ── score.ts / claimScore.ts ────────────────────────────────────────────────

RAWS = WORDS + [None, 1, 0, True, [], {}, ["PASS"], 3.5]


@requires_ts
@pytest.mark.parametrize(
    "module,fn,py_fn",
    [
        ("brain/types/score", "normaliseDimensionLabel", sc.normalise_dimension_label),
        ("brain/types/score", "normaliseTrackStatus", sc.normalise_track_status),
        ("brain/types/claimScore", "normaliseClaimVerdict", cs.normalise_claim_verdict),
    ],
)
def test_label_mappers(module, fn, py_fn):
    cases = [[r] for r in RAWS]
    rnd = _r(1)
    for _ in range(N):
        w = _word(rnd)
        w = rnd.choice([w.upper(), w.lower(), " " + w + "\t", w.replace("_", " "), w])
        cases.append([w])
    check(module, fn, py_fn, cases)


@requires_ts
def test_score_to_label():
    rnd = _r(2)
    scores = [0, 1, 2, 3, 4, 5, 2.0, 2.5, 0.999, 1.0001, 3 - 1e-12, -1, 100, 1.5, 2.9999] + [
        round(rnd.uniform(-1, 6), rnd.choice([0, 1, 3])) for _ in range(N)
    ]
    check("brain/types/score", "integrityScoreToLabel", sc.integrity_score_to_label, [[s] for s in scores])
    check("brain/types/score", "livenessScoreToLabel", sc.liveness_score_to_label, [[s] for s in scores])


@requires_ts
def test_derive_final_verdict():
    rnd = _r(3)
    labels = ["PASS", "CONCERNING", "UNCERTAIN", "pass", None, "OTHER"]
    dims = ["education", "employment", "roleCredibility", "identity", "liveness", "communicationClarity", "location"]
    cases = []
    for _ in range(N):
        ts = {d: {"label": rnd.choice(labels[:3] if rnd.random() < 0.85 else labels)} for d in dims}
        cases.append([ts])
    cases.append([{"education": {"label": "PASS"}}])  # missing dims → TS throws, Python must raise
    check("brain/types/score", "deriveFinalVerdict", sc.derive_final_verdict, cases)


# ── domainScore.ts ──────────────────────────────────────────────────────────


def _policy(rnd):
    p = copy.deepcopy(di.DEFAULT_DOMAIN_HIRING_POLICY)
    for k in p["auto_disqualifiers"]:
        p["auto_disqualifiers"][k]["enabled"] = rnd.random() < 0.7
    p["must_have_signals"]["hands_on_familiarity_with_application"]["force_false_if_insufficient_count_gte"] = (
        rnd.choice([0, 1, 2, 3, 4])
    )
    p["must_have_signals"]["described_complete_workflow_from_experience"][
        "force_false_if_workflow_fragmented_on_primary_and_any_fu"
    ] = rnd.random() < 0.7
    return p


def _domain_output(rnd):
    b = lambda: rnd.random() < 0.5  # noqa: E731
    return {
        "autoDisqualifiers": {
            "underFiveYearsExperience": rnd.random() < 0.2,
            "neverUsedDomainApplication": rnd.random() < 0.2,
            "backgroundUnrelatedToDomain": rnd.random() < 0.2,
            "anyTriggered": b(),
            "explanation": "x",
        },
        "mustHaveSignals": {
            "backgroundRelatedToDomain": rnd.random() < 0.85,
            "handsOnFamiliarityWithApplication": rnd.random() < 0.8,
            "describedCompleteWorkflowFromExperience": rnd.random() < 0.8,
            "allPresent": b(),
            "explanation": "",
        },
        "dimensions": {
            d: {"rating": rnd.choice(["Strong", "Acceptable", "Weak", "Strong"]), "reasoning": ""}
            for d in di.DOMAIN_DIMENSIONS
        },
        "decision": rnd.choice(["pass", "fail"]),
        "decisionReason": "",
        "decisionRationale": "",
        "topStrengths": [],
        "topConcerns": [],
        "notableTranscriptQuotes": [],
    }


@requires_ts
def test_recompute_domain_decision():
    rnd = _r(4)
    cases = []
    for _ in range(N):
        counters = {
            "insufficientOnCoreStages": rnd.choice([0, 1, 2, 3, 5]),
            "workflowFragmentedOnPrimary": rnd.random() < 0.4,
            "workflowFragmentedOnAnyFollowup": rnd.random() < 0.4,
        }
        if rnd.random() < 0.4:
            tools = rnd.sample(["Superset", "dbt", "Airflow", "Excel"], rnd.randint(0, 3))
            counters["toolCoverage"] = {
                "jobTools": tools,
                "ruledOutTools": tools[: rnd.randint(0, len(tools))],
                "confirmedTools": [],
                "allJobToolsRuledOut": rnd.random() < 0.5,
            }
        cases.append([_domain_output(rnd), _policy(rnd), counters])
    check("brain/types/domainScore", "recomputeDomainDecision", ds.recompute_domain_decision, cases, compare_args=True)


@requires_ts
def test_count_evidence_and_snake_case():
    rnd = _r(5)
    stages = list(di.DOMAIN_STAGE_IDS) + ["x", "practical_workflow"]
    classes = ["insufficient", "workflowFragmented", "specific", "evasive"]
    cases = []
    for _ in range(N):
        rows = [
            {"stageId": rnd.choice(stages), "classification": rnd.choice(classes), "isPrimary": rnd.random() < 0.5}
            for _ in range(rnd.randint(0, 12))
        ]
        cases.append([rows, _policy(rnd)])
    check("brain/types/domainScore", "countEvidence", ds.count_evidence, cases)
    names = list(di.DOMAIN_DIMENSIONS) + ["", "a", "ABC", "aB", "a1B", "camelCaseXYZ", "already_snake", "Ünïcode"]
    check("brain/types/domainScore", "snakeCase", ds.snake_case, [[n] for n in names] + [[_word(rnd)] for _ in range(N)])


# ── plan.ts helpers ─────────────────────────────────────────────────────────


@requires_ts
def test_plan_helpers():
    rnd = _r(6)
    shapes = ["v10", "domain", None, "", "V10", "Domain"]
    plans = []
    for _ in range(N):
        p = {}
        s = rnd.choice(shapes)
        if s is not None:
            p["promptShape"] = s
        if rnd.random() < 0.8:
            meta = {}
            if rnd.random() < 0.8:
                meta["domain"] = rnd.choice(["BI", "  ", "", " Finance ", " Ops "])
            if rnd.random() < 0.8:
                meta["application"] = rnd.choice(["Superset", " ", "dbt ", "﻿"])
            if rnd.random() < 0.6:
                meta["applications"] = [rnd.choice(["Superset", " ", "", "dbt", "\x85"]) for _ in range(rnd.randint(0, 3))]
            p["sessionMeta"] = meta
        plans.append([p])
    check("brain/types/plan", "isV10Plan", pl.is_v10_plan, plans)
    check("brain/types/plan", "isDomainPlan", pl.is_domain_plan, plans)
    check("brain/types/plan", "domainContextFromPlan", pl.domain_context_from_plan, plans)

    names = [
        "", " ", "Jane Doe", "  Jane   Doe ", " Jane", "﻿Jane Doe", "Jane\x85Doe", "Jane Doe", "José",
        "李 雷", "a", "\tBob\n", "Mary-Kate Olsen", "😀 Smile",
    ]
    cases = [[n] for n in names] + [[None]] + [[" ".join(rnd.choice(names) for _ in range(2))] for _ in range(N)]
    check("brain/types/plan", "defaultOpeningMessage", pl.default_opening_message, cases)
    check("brain/types/plan", "defaultClosingMessage", pl.default_closing_message, cases)

    cls = WORDS + ["ownershipUnclear", "metricUnverified", "knowledgeThin", "departureVague", "dateConflict",
                   "gapOrOverlap", "inconsistent", "TooGeneric", "ßtest"]
    check("brain/types/plan", "classificationToBranchKey", pl.classification_to_branch_key, [[c] for c in cls] + [[None]])

    keys = ["ifTooGeneric", "ifEvasive", "ifInsufficient", "ifScopeMismatch"]
    l1, l2 = [], []
    for _ in range(N):
        branches = {}
        for k in rnd.sample(keys, rnd.randint(0, 3)):
            branches[k] = (
                rnd.choice(["Q?", ""])
                if rnd.random() < 0.5
                else {"question": "Nested?", "branches": {kk: "L2?" for kk in rnd.sample(keys, rnd.randint(0, 2))}}
            )
        stage = {"branches": branches} if rnd.random() < 0.9 else {}
        key = rnd.choice(keys)
        l1.append([stage, key])
        nested = rnd.choice([None, {"question": "q", "branches": {key: "deep?"}}, {"question": "q", "branches": {}},
                             {"question": "q"}, {"question": "q", "branches": {key: {"x": 1}}}])
        l2.append([nested, key])
    check("brain/types/plan", "getLevel1Branch", pl.get_level1_branch, l1)
    check("brain/types/plan", "getLevel2Branch", pl.get_level2_branch, l2)


# ── DomainInterview.ts ──────────────────────────────────────────────────────


@requires_ts
def test_domain_interview_helpers():
    rnd = _r(7)
    ids = list(di.DOMAIN_STAGE_IDS) + ["", "opening", "Background_Intro", "background_intro "]
    check("brain/DomainInterview", "isDomainStageId", di.is_domain_stage_id, [[i] for i in ids])

    overrides = [None, {}, [], "x", 0, False, True, {"must_have_signals": None}, {"auto_disqualifiers": "ab"}]
    for _ in range(N):
        o = {}
        if rnd.random() < 0.6:
            o["must_have_signals"] = {
                "hands_on_familiarity_with_application": rnd.choice(
                    [None, {}, {"min_named_artifacts": 5}, {"force_false_if_insufficient_count_gte": 1, "extra": 1}, [1, 2], "zz"]
                ),
                "described_complete_workflow_from_experience": rnd.choice(
                    [None, {"force_false_if_workflow_fragmented_on_primary_and_any_fu": False}]
                ),
            }
        if rnd.random() < 0.6:
            o["auto_disqualifiers"] = {
                "under_five_years_experience": rnd.choice([None, {"threshold_years": 3}, {"enabled": False}]),
                "never_used_domain_application": rnd.choice([None, {"enabled": False}]),
                "background_unrelated_to_domain": rnd.choice([None, {"enabled": False}, {}]),
            }
        overrides.append(o)
    check("brain/DomainInterview", "resolveHiringPolicy", di.resolve_hiring_policy, [[o] for o in overrides])

    apps = [None, "", 5, [], ["a", 1, None, " b "], "Apache Superset, dbt, Airflow", "a;b\nc", "Superset,superset, SUPERSET",
            " , ;", " Excel ,﻿Sheets", "x\x85y", ["Dbt", "dbt", "DBT "], "İstanbul, i̇stanbul"]
    for _ in range(N):
        parts = [rnd.choice(["Superset", " dbt", "Airflow ", "", "  ", "Excel", "EXCEL", "Power BI", "﻿SQL"])
                 for _ in range(rnd.randint(0, 5))]
        apps.append(rnd.choice([",", ";", "\n", ", "]).join(parts) if rnd.random() < 0.7 else parts)
    check("brain/DomainInterview", "parseApplications", di.parse_applications, [[a] for a in apps])

    ctxs = []
    for _ in range(N):
        c = {}
        if rnd.random() < 0.8:
            c["application"] = rnd.choice(["Superset", "", " ", "﻿"])
        if rnd.random() < 0.7:
            c["applications"] = [rnd.choice(["Superset", "dbt", "", " ", None, " "]) for _ in range(rnd.randint(0, 3))]
        ctxs.append([c])
    check("brain/DomainInterview", "applicationLabel", di.application_label, ctxs)


# ── DomainToolRuleout.ts ────────────────────────────────────────────────────

TOOLS = [
    "Apache Superset", "Superset", "superset", "Microsoft Power BI", "Power BI", "PowerBI", "dbt", "DBT", "Airflow",
    "Excel", "Microsoft Excel", "Oracle E-Business Suite", "Oracle Financials", "SQL", "C++", "C#", ".NET",
    "Tableau Desktop", "Tableau", "Looker", "Looker Studio", "Café Tool", "CAFÉ TOOL", "", " ", " dbt ",
    "R", "Go", "Cash$&", "$$x", "😀 Emoji Tool", "123", "45",
]


def _state(rnd):
    st = {"ruledOut": {}, "confirmedTools": []}
    for _ in range(rnd.randint(0, 3)):
        t = rnd.choice(TOOLS)
        st["ruledOut"][dtr.normalize_tool_key(t) or "k"] = {
            "jobTool": t,
            "replacement": rnd.choice([None, "Metabase", "Sheets", "", "dbt", "Tableau"]),
            "stageId": rnd.choice(["practical_workflow", "app_capabilities"]),
        }
    st["confirmedTools"] = [rnd.choice(TOOLS) for _ in range(rnd.randint(0, 3))]
    return st


def _stage(rnd):
    s = {}
    if rnd.random() < 0.8:
        s["toolSlots"] = [{"jobTool": rnd.choice(TOOLS)} for _ in range(rnd.randint(0, 3))]
    if rnd.random() < 0.5:
        s["resumeAlternatives"] = [rnd.choice(TOOLS + ["Metabase"]) for _ in range(rnd.randint(0, 3))]
    if rnd.random() < 0.5:
        s["jdSiblingTools"] = [rnd.choice(TOOLS + ["Looker"]) for _ in range(rnd.randint(0, 3))]
    if rnd.random() < 0.8:
        s["primaryQuestionSpecific"] = rnd.choice(["How do you build dashboards in Superset?", " ", ""])
    if rnd.random() < 0.6:
        s["primaryQuestion"] = rnd.choice(["Walk me through Excel.", " "])
    if rnd.random() < 0.7:
        s["primaryQuestionGeneric"] = rnd.choice(
            ["How do you build dashboards in ${actualTool}?", "${actualTool} and ${actualTool}", " ", ""]
        )
    return s


def _status(rnd):
    return rnd.choice(
        [
            None,
            {},
            {
                "questionTool": rnd.choice(TOOLS + [None]),
                "state": rnd.choice(["ruled_out", "ruled_out", "hands_on_confirmed", "unknown"]),
                "actualTool": rnd.choice(TOOLS + [None]),
                "bestReplacement": rnd.choice(TOOLS + [None, None]),
                "confirmedTools": [rnd.choice(TOOLS) for _ in range(rnd.randint(0, 3))],
            },
        ]
    )


@requires_ts
def test_tool_ruleout_helpers():
    rnd = _r(8)
    check("brain/DomainToolRuleout", "emptyToolState", dtr.empty_tool_state, [[]])
    raws = [None, 0, "x", [], {}, {"ruledOut": []}, {"ruledOut": {"a": {"jobTool": "A"}}, "confirmedTools": ["x", 1, None]},
            {"ruledOut": None, "confirmedTools": "x"}] + [_state(rnd) for _ in range(50)]
    check("brain/DomainToolRuleout", "toolStateFromJson", dtr.tool_state_from_json, [[r] for r in raws])
    check("brain/DomainToolRuleout", "normalizeToolKey", dtr.normalize_tool_key, [[t] for t in TOOLS + WORDS] + [[None]])
    pairs = [[rnd.choice(TOOLS + WORDS), rnd.choice(TOOLS + WORDS)] for _ in range(N)]
    check("brain/DomainToolRuleout", "isSameTool", dtr.is_same_tool, pairs)
    check("brain/DomainToolRuleout", "findRuledOut", dtr.find_ruled_out,
          [[_state(rnd), rnd.choice(TOOLS)] for _ in range(N)])
    apply_cases = []
    for _ in range(N):
        args = [_state(rnd), _status(rnd), rnd.choice(["s1", "practical_workflow"])]
        if rnd.random() < 0.7:
            args.append(rnd.choice([None, _stage(rnd)]))
        apply_cases.append(args)
    check("brain/DomainToolRuleout", "applyToolStatus", dtr.apply_tool_status, apply_cases, compare_args=True)
    check("brain/DomainToolRuleout", "selectQuestionVariant", dtr.select_question_variant,
          [[_stage(rnd), _state(rnd)] for _ in range(N)])
    check("brain/DomainToolRuleout", "substituteActualTool", dtr.substitute_actual_tool,
          [[rnd.choice(["a ${actualTool} b ${actualTool}", "", "${actualTool", "x"]), rnd.choice(TOOLS)] for _ in range(100)]
          + [[None, "x"]])
    texts = [
        "Tell me how you used Apache Superset and superset dashboards.",
        "In Power BI, or Microsoft Power BI, or PowerBI?",
        "Excel-based models; excel; EXCELLENT; Excel's pivot",
        "C++ and C# and .NET and node", "cafe CAFÉ café tool Café Tool", "${actualTool} vs Superset", "", "Oracle E-Business Suite / Oracle Financials",
        "Tableau Desktop then Desktop then tableau", "R and Go and Rust", "Using 123 and 45 and Cash$& and $$x",
    ]
    check("brain/DomainToolRuleout", "sanitizeRuledOutToolNames", dtr.sanitize_ruled_out_tool_names,
          [[rnd.choice(texts), _state(rnd)] for _ in range(N)])
    check("brain/DomainToolRuleout", "summariseToolCoverage", dtr.summarise_tool_coverage,
          [[[_stage(rnd) for _ in range(rnd.randint(0, 4))], _state(rnd)] for _ in range(N)])


# ── EvalConfig / BuildInfo ──────────────────────────────────────────────────


@requires_ts
def test_more_severe_routing_and_short_sha():
    routes = list(ec.EVAL_CONFIG["scoring"]["routing_priority"]) + ["", "unknown", "fraudOpsReview"]
    pairs = [[a, b] for a in routes for b in routes]
    check("brain/EvalConfig", "moreSevereRouting", ec.more_severe_routing, pairs)
    rnd = _r(9)
    strs = ["", "a", "😀", "é", "{\"x\":1}"] + ["".join(rnd.choice("ab é😀\n") for _ in range(rnd.randint(0, 30))) for _ in range(200)]
    check("brain/BuildInfo", "shortSha", short_sha, [[s] for s in strs])
