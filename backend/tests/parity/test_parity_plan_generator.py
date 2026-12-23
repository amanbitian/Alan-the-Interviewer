"""Parity: brain/PlanGenerator.ts vs plan_generator.py.

* M1 user messages (general + domain) must be BYTE-IDENTICAL — compared as strings.
* Private pure helpers (token budget, first name, skim-coverage gate).
* `generate()` end to end with a scripted LLM: every request the TS sends (model,
  system, user, maxTokens, callType, promptId) and the outcome — the validated plan,
  token/latency accounting, `repaired`, or the PlanGenerationError reason — must match.
"""
from __future__ import annotations

import copy
import json
import random
from types import SimpleNamespace

from buddy.services.buddy.brain import plan_generator as pg
from buddy.services.buddy.brain.brain_errors import PlanGenerationError
from buddy.services.buddy.brain.prompt_store import SystemPromptConfig
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts
from tests.test_m1_normalizers import legacy_response, v10_response

MODULE = "server/services/alan/brain/PlanGenerator"
PRIVATE = ["planTokenBudget", "firstName", "skimCoverageOk"]
LOGGER = "self.logger = { info() {}, warn() {}, error() {} };"

PRELUDE = LOGGER + """
self.__general = (...a) => self.buildUserMessage(...a);
self.__domain = (...a) => self.buildDomainUserMessage(...a);
self.__gen = async (args, responses, cfg, buddyCfg) => {
  const calls = [];
  self.promptStore = {
    getSystemPromptWithModel: async (key, tc) => {
      calls.push({ prompt: [key, tc] });
      if (cfg === 'THROW') throw new Error('no prompt');
      return cfg;
    },
    getChallengeBuddyConfiguration: async (tc) => {
      if (buddyCfg === 'THROW') throw new Error('cfg down');
      return buddyCfg;
    },
  };
  self.brain = {
    call: async (req) => {
      calls.push({ req });
      const r = responses.shift();
      if (r === undefined || r === 'THROW') throw new Error('llm down');
      const n = calls.length;
      return { text: r, usage: { inputTokens: n * 10, outputTokens: n * 20 }, latencyMs: n * 5 };
    },
  };
  try {
    return { ok: await self.generate(args), calls };
  } catch (e) {
    return { err: e.reason ?? e.message, calls };
  }
};
"""

TITLES = ["Senior Engineer", "Junior Dev", None, "CTO", "Analyst"]
COMPANIES = ["Acme", "Globex", None, "Initech", "Umbrella", "Hooli"]
DESCS = [
    None, "", "Built things", "Grew revenue 35% across 3 regions", "Managed $ 2.5m budget for the team",
    "Served 10 million users daily", "Led 12 engineers", "Improved latency 3x and cut costs by 20 percent",
    "short", "Shipped features for 500 customers and 40 clients in a long sentence " * 6, "😀" * 130,
    "Handled 1,200 requests per second (rps)", "Reduced churn by 5 points", "x" * 21,
]


def _claims(rng: random.Random) -> dict:
    emps = []
    for _ in range(rng.randint(0, 6)):
        emps.append({
            "company": rng.choice(COMPANIES),
            "title": rng.choice(TITLES),
            "startDate": rng.choice([None, "2019-01", "2020-06"]),
            "endDate": rng.choice([None, "present", "2021-03"]),
            "employmentType": rng.choice(["fullTime", "contract"]),
            "description": rng.choice(DESCS),
            "keyResponsibilities": rng.choice(DESCS),
            "importance": rng.choice(["high", "medium"]),
        })
    claims = {
        "candidateName": rng.choice(["Ada Lovelace", " Priya  Sharma ", "Candidate", "", " Zoë X", "李 雷"]),
        "appliedRole": rng.choice(["general", "Data Scientist"]),
        "identity": {"name": "Ada", "currentLocation": rng.choice([None, "London"]), "currentRoleStatus": None, "noticePeriod": None},
        "education": [{"institution": "MIT", "degree": "BSc", "major": None, "startYear": 2010, "endYear": rng.choice([2014, 2014.0]), "importance": "high"}],
        "employment": emps,
        "credentials": [],
        "timelineFlags": [],
    }
    if rng.random() < 0.6:
        claims["summary"] = rng.choice([None, "Experienced engineer — “quoted” \\ back\nslash"])
    if rng.random() < 0.5:
        claims["seniorityChanges"] = rng.choice([[], [
            {"kind": "TITLE_JUMP", "fromCompany": "A", "fromTitle": "Junior", "toCompany": None, "toTitle": "CTO"},
            {"kind": "TITLE_REGRESSION", "fromCompany": None, "fromTitle": None, "toCompany": "B", "toTitle": "Dev"},
        ]])
    return claims


def _issues(rng: random.Random) -> list:
    out = []
    for _ in range(rng.randint(0, 3)):
        i = {"rule": rng.choice(["CHR-001", "CHR-002", "CHR-011"]), "severity": rng.choice(["high", "medium", "low"]),
             "description": rng.choice(["gap of 8 months", "overlap ß"])}
        if rng.random() < 0.4:
            i["note"] = rng.choice(["", "check this"])
        out.append(i)
    return out


def _text(rng: random.Random):
    return rng.choice([None, "", "   ", "Senior role; Python + SQL.", "﻿ JD with BOM  ", "line1\nline2  "])


def _domain(rng: random.Random):
    d = {"domain": rng.choice(["Business Intelligence", "Data Eng"]), "application": rng.choice(["Apache Superset", "dbt"]),
         "applications": rng.choice([["Apache Superset"], ["Apache Superset", "dbt", "Airflow"], []]),
         "hiringPolicy": {"x": 1}}
    if rng.random() < 0.1:
        del d["applications"]
    return d


def _snapshot(rng: random.Random):
    return rng.choice([None, {}, {"parsedResume": {"skills": ["NetSuite", "Oracle"], "summary": "Ops lead", "experiences": [
        {"title": "Ops", "company": "Acme", "skills": ["SAP"], "description": "Ran MRP 2.0", "is_current": True, "dates": 1}]}}])


@requires_ts
def test_private_helpers_match_typescript():
    models = [None, "", "gpt-4o", "GPT-4o-mini", "gpt-4.1-nano", "claude-3-5-sonnet", "claude-3.5-haiku", "claude-3-opus",
              "claude-sonnet-4", "gpt-5", "llama3.1:8b", "gpt-4", "claude-3"]
    ts = ts_call_batch_ext(MODULE, "planTokenBudget", [[m] for m in models], private_exports=PRIVATE, prelude="")
    assert [pg._plan_token_budget(m) for m in models] == ts
    names = [None, "", "  ", "Priya Sharma", " Priya  Sharma ", " Zoë X", "﻿Bom Name", "\x1cA B", "李 雷", "a\tb"]
    ts = ts_call_batch_ext(MODULE, "firstName", [[n] for n in names], private_exports=PRIVATE)
    assert [pg._first_name(n) for n in names] == ts
    rng = random.Random(8)
    cases = []
    for _ in range(400):
        claims = _claims(rng)
        stages = []
        for _ in range(rng.randint(0, 5)):
            sid = rng.choice(["opening", "employment0", "employment1", "employmentSkim0", "education", "closing", "employmentX"])
            stages.append({"stageId": sid, "targetClaim": rng.choice([None, "acme", "Globex", "INITECH", 3])})
        cases.append([{"stages": stages}, claims])
    ts = ts_call_batch_ext(MODULE, "skimCoverageOk", cases, private_exports=PRIVATE)
    assert [pg._skim_coverage_ok(p, c) for p, c in cases] == ts
    assert 20 < sum(ts) < 390


@requires_ts
def test_user_messages_are_byte_identical():
    rng = random.Random(2026)
    gen_cases = []
    for _ in range(300):
        args = [_claims(rng), _issues(rng), _text(rng), _text(rng)]
        if rng.random() < 0.3:
            args.append(_text(rng))
        gen_cases.append(args)
    ts = ts_call_batch_ext(MODULE, "proto:PlanGenerator.__general", gen_cases, prelude=PRELUDE)
    gen = pg.PlanGenerator(brain=SimpleNamespace(), prompt_store=SimpleNamespace())
    for args, expected in zip(gen_cases, ts):
        assert isinstance(expected, str), expected
        assert gen._build_user_message(*copy.deepcopy(args)) == expected, args

    dom_cases = [[_claims(rng), _domain(rng), _text(rng), _snapshot(rng)] for _ in range(300)]
    ts = ts_call_batch_ext(MODULE, "proto:PlanGenerator.__domain", dom_cases, prelude=PRELUDE)
    for args, expected in zip(dom_cases, ts):
        assert isinstance(expected, str), expected
        assert gen._build_domain_user_message(*copy.deepcopy(args)) == expected, args


# ─── generate() end to end ───────────────────────────────────────────────────


def _skimless_legacy():
    """A pv2.5 plan with only employment0 deep-probed — fails the skim gate for 3+ employers."""
    p = legacy_response()
    p["stages"].insert(1, {
        "stageId": "employment0", "stageLabel": "Acme", "stageType": "substantive", "targetClaim": "Acme",
        "depthBudget": 2, "primaryQuestion": "Tell me about Acme.", "branches": {"ifTooGeneric": "Be specific?"},
    })
    return p


def _with_skim():
    p = _skimless_legacy()
    p["stages"].insert(2, {
        "stageId": "employmentSkim0", "stageLabel": "Globex", "stageType": "substantive", "targetClaim": "Globex",
        "depthBudget": 0, "skippable": True, "primaryQuestion": "Quickly, Globex?", "branches": {},
    })
    return p


def _domain_plan():
    return {
        "plan_version": "M1_domain_v5.1",
        "session_meta": {"domain": "BI", "application": "Superset", "applications": ["Superset", "dbt"]},
        "stages": [
            {"stage_id": "background_intro", "primary_question": "Hey there — tell me about your BI work.",
             "depth_budget": 1, "branches": [{"key": "if_evasive", "question": "Which team?"}]},
            {"stageId": "practicalWorkflow", "primaryQuestion_specific": "Walk me through a Superset dashboard build.",
             "depth_tier": "hands_on", "tool_slot": {"job_tool": "Superset"}, "resume_alternatives": ["Tableau"]},
            {"stage_id": "edge_cases", "primary_question": "  "},
        ],
    }


RESPONSES = {
    "legacy": json.dumps(legacy_response()),
    "legacy_fenced": "Here you go:\n```json\n" + json.dumps(legacy_response()) + "\n```",
    "v10": json.dumps(v10_response()),
    "v10_snake": json.dumps(v10_response()).replace('"stageId"', '"stage_id"').replace('"primaryQuestion"', '"primary_question"'),
    "skimless": json.dumps(_skimless_legacy()),
    "with_skim": json.dumps(_with_skim()),
    "domain": json.dumps(_domain_plan()),
    "truncated": json.dumps(legacy_response())[:-40],
    "garbage": "I cannot produce a plan.",
    "empty": "",
    "schema_bad": json.dumps({"candidateName": "x", "stages": [{"stageId": "nonsense!", "primaryQuestion": 3}]}),
    "THROW": "THROW",
}

CFGS = [
    {"content": "SYSTEM PROMPT", "modelName": None, "promptId": "p-1", "version": "1"},
    {"content": "SYS2", "modelName": "gpt-4o-mini", "promptId": "p-2", "version": "2"},
    {"content": "SYS3", "modelName": "claude-3-5-sonnet", "promptId": "p-3", "version": "3"},
    "THROW",
]
BUDDY_CFGS = [None, {}, {"embed_job_description": True}, {"embed_job_description": False}, {"embed_job_description": []},
             {"embed_job_description": "false"}, "THROW"]


class _FakeBrain:
    def __init__(self, responses, calls):
        self.responses = list(responses)
        self.calls = calls

    def call(self, req):
        self.calls.append({"req": {
            "model": req.model, "system": req.system, "user": req.user, "maxTokens": req.maxTokens,
            "sessionId": req.sessionId, "callType": req.callType, "promptId": req.promptId,
        }})
        r = self.responses.pop(0) if self.responses else "THROW"
        if r == "THROW":
            raise RuntimeError("llm down")
        n = len(self.calls)
        return SimpleNamespace(text=r, usage=SimpleNamespace(inputTokens=n * 10, outputTokens=n * 20), latencyMs=n * 5)


class _FakeStore:
    def __init__(self, cfg, buddy_cfg, calls):
        self.cfg, self.buddy_cfg, self.calls = cfg, buddy_cfg, calls

    def get_system_prompt_with_model(self, key, tc):
        self.calls.append({"prompt": [key, tc]})
        if self.cfg == "THROW":
            raise RuntimeError("no prompt")
        return SystemPromptConfig(**self.cfg)

    def get_challenge_buddy_configuration(self, tc):
        if self.buddy_cfg == "THROW":
            raise RuntimeError("cfg down")
        return self.buddy_cfg


def _py_generate(args, responses, cfg, buddy_cfg):
    calls: list = []
    gen = pg.PlanGenerator(brain=_FakeBrain(responses, calls), prompt_store=_FakeStore(cfg, buddy_cfg, calls))
    try:
        return {"ok": gen.generate(copy.deepcopy(args)), "calls": calls}
    except PlanGenerationError as e:
        return {"err": e.reason, "calls": calls}


@requires_ts
def test_generate_end_to_end_matches_typescript():
    rng = random.Random(77)
    keys = list(RESPONSES)
    cases = []
    for i in range(260):
        claims = _claims(rng)
        if rng.random() < 0.5:  # make the skim gate bite
            claims["employment"] = [
                {"company": c, "title": "Eng", "startDate": None, "endDate": None, "description": "Grew revenue 35% in a year",
                 "keyResponsibilities": None, "importance": "high"} for c in ["Acme", "Globex", "Initech"]
            ]
        args = {
            "sessionId": f"s-{i}", "claims": claims, "timelineIssues": _issues(rng), "roleOverlay": _text(rng),
            "jobDescription": _text(rng), "trackChallengeId": rng.choice([None, 7]),
        }
        if rng.random() < 0.25:
            args["domain"] = _domain(rng)
            args["profileSnapshot"] = _snapshot(rng)
        responses = [RESPONSES[rng.choice(keys)] for _ in range(rng.randint(1, 3))]
        cases.append([args, responses, rng.choice(CFGS), rng.choice(BUDDY_CFGS)])
    ts = ts_call_batch_ext(MODULE, "proto:PlanGenerator.__gen", copy.deepcopy(cases), prelude=PRELUDE)
    outcomes = set()
    for (args, responses, cfg, buddy_cfg), expected in zip(cases, ts):
        got = normalize(_py_generate(args, responses, cfg, buddy_cfg))
        assert got == expected, (args, responses, cfg, buddy_cfg)
        outcomes.add(expected.get("err") or ("ok", len(expected["calls"])))
    assert {"prompt_load_failed", "llm_unavailable", "unparseable", "schema_mismatch"} <= outcomes, outcomes
