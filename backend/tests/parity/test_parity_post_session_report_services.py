"""Parity: the post-session evidence/report services, end to end, TS vs Python.

The ORIGINAL TypeScript services (EvidenceExtractionService, ContradictionService,
ReportAssemblerService, InterviewSummaryService, RoutingEngineService) run under
Node through `tools/ts_parity/shims/postSessionReportShim.ts` against an
in-memory fake DB + canned LLM; the Python ports run against a throwaway
SQLite DB seeded with the SAME rows and the same canned LLM text
(`tests/parity/post_session_report_driver.py`). For every generated session we
compare: the method's return value, whether it raised, every LLM call (model,
system, user prompt byte-for-byte, maxTokens, temperature, callType, promptId),
every PromptStore lookup and the final state of every table the method reads
or writes (column values; generated ids / timestamps excluded).
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests.parity.shim_bridge import shim_call_batch
from tests.parity.ts_bridge import normalize, requires_ts

BACKEND = Path(__file__).resolve().parents[2]

DIMS = [
    "identity_consistency", "liveness", "education", "employment", "timeline_consistency",
    "role_credibility", "job_description_score", "communication_clarity",
    "application_proficiency", "workflow_execution", "systematic_decomposition",
    "output_and_verification",
]
STATUSES = ["verified", "likely_true", "unclear", "inconsistent", "high_risk"]
SEV = ["low", "medium", "high"]
ACTIONS = [
    None, "proceed_to_next_stage", "recruiter_review", "manual_trust_review",
    "request_additional_documentation", "followup_interview", "fraud_ops_review",
]
DIRECTIONS = ["supports", "contradicts", "unclear", "requires_followup"]
CATEGORIES = ["identity", "education", "employment", "credential", "role_capability"]

WORDS = [
    "Kafka", "migration", "led", "team", "of", "five", "résumé", "naïve", "😀", "🚀", "data",
    "pipeline", "AWS", "  ", " ", "﻿", "\x1c", "—", "C++", "Node.js", "3.5", "2019",
    "Missing", "evidence", "for", "claimed", "role", "!", "?", ",", "Unclear", "TIMELINE",
]
EXCLUDED = {"id", "createdAt", "generationMs", "generatedAt"}


def words(rng: random.Random, lo: int, hi: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(lo, hi)))


def long_text(rng: random.Random) -> str:
    """Text whose UTF-16 length straddles the 400 / 1000 slice boundaries,
    with astral characters right around the cut."""
    target = rng.choice([398, 399, 400, 401, 998, 999, 1000, 1001, 1200])
    s = "x" * (target - rng.randint(0, 3))
    return s + rng.choice(["😀😀😀", "ab😀", "é" * 5, "🚀"])


def iso(rng: random.Random, base_day: int = 0) -> str:
    return f"2026-0{rng.randint(1, 9)}-{rng.randint(10, 28)}T{rng.randint(10, 23)}:{rng.randint(10, 59)}:{rng.randint(10, 59)}.{rng.randint(0, 999):03d}Z"


def score_val(rng: random.Random) -> float:
    return rng.choice([round(rng.randint(0, 50) / 10, 1), 2.4, 2.5, 3.4, 3.5, 3.6, 0.0, 5.0])


def gen_tables(rng: random.Random, sid: str, interview_type: str) -> dict:
    t: dict = {}
    t["sessions"] = [
        {
            "id": sid,
            "userId": rng.randint(1, 99),
            "submitId": rng.randint(1, 999),
            "trackChallengeId": rng.randint(1, 50),
            "status": rng.choice(["processing", "completed", "failed"]),
            "interviewType": interview_type,
            "roleApplied": rng.choice([None, "Backend Engineer", "Data 😀 Scientist"]),
            "startedAt": rng.choice([None, iso(rng)]),
            "completedAt": rng.choice([None, iso(rng)]),
            "durationSeconds": rng.choice([None, rng.randint(0, 4000)]),
            "recommendedAction": rng.choice(ACTIONS),
            "recommendationReason": rng.choice([None, words(rng, 1, 6)]),
            "modelVersion": rng.choice([None, "m-1"]),
            "promptVersion": rng.choice([None, "p-2"]),
            "orchestratorVersion": rng.choice([None, "o-3"]),
            "policyRulesetId": rng.choice([None, "alan-routing-v1"]),
        }
    ]
    turns = []
    seq = 0
    for _ in range(rng.choice([0, 0, 1, 2, 4, 6, 9])):
        seq += rng.randint(1, 2)
        content = rng.choice([None, "", words(rng, 1, 12), long_text(rng)])
        turns.append(
            {
                "sessionId": sid,
                "sequenceNum": seq,
                "role": rng.choice(["interviewer", "candidate"]),
                "contentText": content,
                "startedAt": rng.choice([None, iso(rng)]),
                "endedAt": rng.choice([None, iso(rng)]),
                "responseStartLatencyMs": rng.choice([None, 125, 1005, 2015, 0, rng.randint(0, 9000)]),
                "answerClassification": rng.choice([None, "direct", "evasive"]),
                "answerDurationMs": rng.choice([None, rng.randint(0, 60000)]),
            }
        )
    t["turns"] = turns
    claims = []
    for i in range(rng.choice([0, 0, 1, 3, 5, 22])):
        claims.append(
            {
                "sessionId": sid,
                "claimId": f"c{i + 1}",
                "category": rng.choice(CATEGORIES),
                "subtype": rng.choice(["degree", "title"]),
                "claimText": words(rng, 1, 8),
                "normalized": rng.choice([{}, {"org": "Acme", "years": 3}]),
                "importance": rng.choice(["high", "medium", "low"]),
                "sourceOrigin": rng.choice(["resume", "linkedin"]),
                "status": rng.choice([None] + STATUSES),
                "score": rng.choice([None, 0, 3, 5]),
                "confidence": rng.choice([None, "0.000", "0.850", "1.000"]),
            }
        )
    t["claims"] = claims
    t["evidence"] = [
        {
            "sessionId": sid,
            "evidenceId": f"e{i + 1}",
            "claimId": f"c{rng.randint(1, 5)}",
            "sourceType": rng.choice(["transcript", "profile"]),
            "sourceRef": rng.choice([None, "A#3"]),
            "snippet": words(rng, 1, 8),
            "direction": rng.choice(DIRECTIONS),
            "strength": rng.randint(0, 5),
            "notes": rng.choice([None, "n"]),
            "createdAt": f"2026-01-01T00:00:{i:02d}.000Z",
        }
        for i in range(rng.choice([0, 0, 2, 5, 25]))
    ]
    t["contradictions"] = [
        {
            "sessionId": sid,
            "contradictionId": f"x{i + 1}",
            "relatedClaimIds": ["c1", "c2"][: rng.randint(0, 2)],
            "type": rng.choice(["timeline", "role"]),
            "severity": rng.choice(SEV),
            "description": words(rng, 1, 8),
            "sources": ["transcript"],
            "recommendedFollowup": rng.choice([None, "ask"]),
            "createdAt": f"2026-01-01T00:00:{i:02d}.000Z",
        }
        for i in range(rng.choice([0, 0, 1, 2, 3]))
    ]
    t["riskFlags"] = [
        {
            "sessionId": sid,
            "flag": rng.choice(["liveness_lock", "location_mismatch", "contradiction_high_severity", "x"]),
            "severity": rng.choice(SEV),
            "description": words(rng, 1, 5),
        }
        for _ in range(rng.choice([0, 0, 1, 2]))
    ]
    t["timelineNodes"] = [
        {
            "sessionId": sid,
            "nodeId": f"n{i + 1}",
            "type": "job",
            "label": words(rng, 1, 4),
            "startDate": "2019-01",
            "endDate": rng.choice([None, "2021-06"]),
        }
        for i in range(rng.choice([0, 1, 2]))
    ]
    t["timelineIssues"] = [
        {
            "sessionId": sid,
            "issueId": f"i{i + 1}",
            "type": "gap",
            "severity": rng.choice(SEV),
            "description": words(rng, 1, 5),
            "relatedNodeIds": ["n1"],
        }
        for i in range(rng.choice([0, 0, 1, 2]))
    ]
    dims = sorted(rng.sample(DIMS, rng.choice([0, 0, 1, 2, 3, 5, 8])), key=DIMS.index)
    concerns_pool = ["Missing evidence for claimed role", "Unclear TIMELINE!", "", "data pipeline"]
    t["trackScores"] = [
        {
            "sessionId": sid,
            "dimension": d,
            "status": rng.choice(STATUSES + ["verified", "likely_true"] * 3),
            "score": score_val(rng),
            "confidence": rng.choice(["0.000", "0.500", "0.875"]),
            "summary": words(rng, 1, 6),
            "topEvidence": [words(rng, 1, 3)],
            "topConcerns": rng.sample(concerns_pool, rng.randint(0, 2)),
            "label": rng.choice([None, "Strong"]),
            "reasonBullets": rng.choice([None, ["a", "b"]]),
            "evidenceQuestion": rng.choice([None, "Q?"]),
        }
        for d in dims
    ]
    return t


def report_blob(rng: random.Random) -> object:
    return rng.choice(
        [
            {},
            {"domainAssessment": {}},
            {"domainAssessment": {"topStrengths": ["Deep Kafka"], "topConcerns": [], "decisionReason": "Weak SQL"}},
            {"domainAssessment": {"topConcerns": ["Missing evidence for claimed role.", "New concern"]}},
            {"domainAssessment": {"topStrengths": "", "decisionReason": ""}},
            {"domainAssessment": "string"},
            {"summaryNarrative": {}},
            {"summaryNarrative": {"keyHighlights": ["a", " ", "﻿", "\x1c", 3, None, "ok"],
                                   "keyConcerns": ["missing   EVIDENCE for claimed-role", "fresh one", "fresh ONE!"],
                                   "reviewerFollowups": "nope"}},
            {"summaryNarrative": None, "m5Summary": {}},
            {"m5Summary": {"locationAssessment": {"ipCountry": "IN", "nestedObj": {"innerKey": 1}, "list": [{"aB": 1}]},
                           "sessionAssistAssessment": {},
                           "reviewerNotes": "Check location",
                           "riskFlags": [{"flag": "liveness_lock", "severity": "", "detail": None},
                                         {"flag": "assist_suspected"}, {"flag": 3}, None, "x",
                                         {"flag": "assist_suspected", "severity": "high", "detail": "dup"}]}},
            {"m5Summary": {"locationAssessment": "IN", "sessionAssistAssessment": [1, 2], "reviewerNotes": "",
                           "riskFlags": "nope"}},
            {"m5Summary": [], "summaryNarrative": {"keyConcerns": ["Unclear timeline"]}},
            {"m5Summary": {"locationAssessment": {"2": "two", "b": 1, "10": "ten"}},
             "domainAssessment": {"topStrengths": ["x"]}},
        ]
    )


def evidence_llm(rng: random.Random) -> object:
    items = [
        {
            "evidence_id": f"ev{i}",
            "claim_id": f"c{i}",
            "source_type": "transcript",
            "snippet": words(rng, 1, 5),
            "direction": rng.choice(DIRECTIONS),
            "strength": rng.randint(0, 5),
            **({"source_ref": "A#2"} if rng.random() < 0.5 else {}),
            **({"notes": rng.choice([None, "note"])} if rng.random() < 0.5 else {}),
        }
        for i in range(rng.randint(0, 4))
    ]
    body = json.dumps({"evidence": items})
    return rng.choice(
        [body, "```json\n" + body + "\n```", "Here you go: " + body, '{"evidence": "nope"}', "[]",
         '{"evidence": []}', "not json at all", body[: max(1, len(body) - 7)]]
    )


def contradiction_llm(rng: random.Random) -> object:
    items = [
        {
            "contradiction_id": f"k{i}",
            "related_claim_ids": ["c1"],
            "type": "timeline",
            "severity": rng.choice(SEV),
            "description": words(rng, 1, 5),
            "sources": ["transcript"],
            **({"recommended_followup": "ask"} if rng.random() < 0.5 else {}),
        }
        for i in range(rng.randint(0, 4))
    ]
    body = json.dumps({"contradictions": items})
    return rng.choice([body, "```\n" + body + "\n```", '{"contradictions": {}}', "garbage", "{}"])


def summary_llm(rng: random.Random) -> object:
    body = json.dumps(
        {
            "key_highlights": [words(rng, 1, 4)],
            "key_concerns": rng.sample(
                ["Missing evidence for claimed role", "unclear timeline", "Fresh concern", "Fresh  concern!", "", "!!"],
                rng.randint(0, 4),
            ),
            "reviewer_followups": rng.choice([["Ask about Kafka"], "str", None]),
        }
    )
    return rng.choice([body, body, "not json", {"__throw__": "LLM down"}, '{"key_highlights": 3}'])


def gen_spec(rng: random.Random, i: int, service: str) -> dict:
    sid = f"00000000-0000-4000-8000-{i:012d}"
    interview_type = rng.choice(["non_technical_authenticity_screen", "domain_expertise_screen", "profile_validation"])
    tables = gen_tables(rng, sid, interview_type)
    if rng.random() < 0.1 and service in ("report", "summary"):
        sid_q = "missing-" + sid  # session row absent → "Session … not found"
    else:
        sid_q = sid
    llm: list = []
    if service == "evidence":
        llm = [evidence_llm(rng)]
    elif service == "contradiction":
        llm = [contradiction_llm(rng)]
    elif service == "summary":
        llm = [summary_llm(rng)]
        if rng.random() < 0.8:
            tables["finalReports"] = [{"sessionId": sid, "schemaVersion": "1.0", "report": report_blob(rng)}]
    elif service == "report" and rng.random() < 0.5:
        tables["finalReports"] = [{"sessionId": sid, "schemaVersion": "1.0", "report": {"old": True}}]
        tables["summaries"] = [{"sessionId": sid, "summaryData": {"overview": {"x": 1}}}]
    return {"service": service, "sessionId": sid_q, "llm": llm, "tables": tables}


def run_py(specs: list[dict]) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp}/parity.db"}
        proc = subprocess.run(
            [sys.executable, "-m", "tests.parity.post_session_report_driver"],
            input=json.dumps(specs), capture_output=True, text=True, cwd=BACKEND, env=env,
        )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-4000:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def assert_same(spec: dict, ts: dict, py: dict) -> None:
    ctx = f"{spec['service']} {spec['sessionId']}"
    assert ("error" in ts) == ("error" in py), (ctx, ts.get("error"), py.get("error"))
    if "error" in ts and ts["error"].startswith(("Session ", "[Buddy")):
        assert py["error"].split(": ", 1)[1] == ts["error"], ctx
    assert normalize(py.get("result")) == ts.get("result"), ctx
    assert py["brainCalls"] == ts["brainCalls"], ctx
    assert py["promptCalls"] == ts["promptCalls"], ctx
    for table, ts_rows in ts["tables"].items():
        py_rows = py["tables"][table]
        assert len(py_rows) == len(ts_rows), (ctx, table, ts_rows, py_rows)
        for tr, pr in zip(ts_rows, py_rows):
            for k, v in tr.items():
                if k in EXCLUDED:
                    continue
                assert pr.get(k) == v, (ctx, table, k, v, pr.get(k))


N_PER_SERVICE = {"evidence": 160, "contradiction": 160, "report": 160, "summary": 260, "routing": 260}


@requires_ts
@pytest.mark.parametrize("service", sorted(N_PER_SERVICE))
def test_service_matches_typescript(service: str) -> None:
    rng = random.Random(f"post-session-{service}")
    specs = [gen_spec(rng, i, service) for i in range(N_PER_SERVICE[service])]
    ts = shim_call_batch("postSessionReportShim", "runService", [[s] for s in specs])
    py = run_py(specs)
    for spec, t, p in zip(specs, ts, py):
        assert_same(spec, t, p)


def _routing_spec(i: int, scores: list, contradictions=(), flags=(), issues=()) -> dict:
    sid = f"10000000-0000-4000-8000-{i:012d}"
    return {
        "service": "routing",
        "sessionId": sid,
        "llm": [],
        "tables": {
            "sessions": [{"id": sid}],
            "trackScores": [
                {"sessionId": sid, "dimension": d, "status": st, "score": sc, "confidence": "0.500",
                 "summary": "s", "topEvidence": [], "topConcerns": []}
                for d, st, sc in sorted(scores, key=lambda x: DIMS.index(x[0]))
            ],
            "contradictions": [
                {"sessionId": sid, "contradictionId": f"x{j}", "relatedClaimIds": [], "type": "t", "severity": s,
                 "description": "d", "sources": [], "createdAt": f"2026-01-01T00:00:{j:02d}.000Z"}
                for j, s in enumerate(contradictions)
            ],
            "riskFlags": [{"sessionId": sid, "flag": f, "severity": s, "description": "d"} for f, s in flags],
            "timelineIssues": [
                {"sessionId": sid, "issueId": f"i{j}", "type": "gap", "severity": s, "description": "d",
                 "relatedNodeIds": []}
                for j, s in enumerate(issues)
            ],
        },
    }


ROUTING_EDGES = [
    # every rule, in priority order, plus threshold boundaries
    ([("education", "verified", 5.0)], ["high"], [], []),
    ([("education", "verified", 5.0)], [], [("liveness_lock", "high")], []),
    ([("liveness", "high_risk", 4.0)], [], [], []),
    ([("identity_consistency", "high_risk", 4.0), ("education", "inconsistent", 4.0)], [], [], []),
    ([("job_description_score", "high_risk", 0.0), ("education", "verified", 3.5)], [], [], []),
    ([("job_description_score", "inconsistent", 0.0), ("education", "verified", 3.5)], [], [], []),
    ([("employment", "inconsistent", 4.0)], [], [], []),
    ([("education", "verified", 2.4)], [], [], ["high"]),
    ([("education", "verified", 2.5)], [], [], ["high"]),
    ([("education", "verified", 3.4), ("employment", "verified", 3.5)], [], [], []),  # 3.45 → 3.5
    ([("education", "verified", 2.4), ("employment", "verified", 2.5)], [], [], []),  # 2.45 → 2.5
    ([("education", "verified", 3.4)], ["medium", "medium"], [], []),
    ([("education", "verified", 3.4)], ["medium", "low"], [], []),
    ([], [], [], []),
    ([("job_description_score", "verified", 0.0)], [], [], []),
    ([("education", "verified", 0.1), ("employment", "verified", 0.2), ("liveness", "verified", 0.3),
      ("role_credibility", "verified", 0.1), ("communication_clarity", "verified", 0.2)], [], [], []),
    ([("education", "verified", 4.4), ("employment", "verified", 2.7), ("liveness", "verified", 2.4)], [], [], []),
]


@requires_ts
def test_routing_rule_edges_match_typescript() -> None:
    specs = [_routing_spec(i, *edge) for i, edge in enumerate(ROUTING_EDGES)]
    ts = shim_call_batch("postSessionReportShim", "runService", [[s] for s in specs])
    py = run_py(specs)
    for spec, t, p in zip(specs, ts, py):
        assert_same(spec, t, p)
    actions = [t["result"]["action"] for t in ts]
    # sanity: the edge set really exercises every rule
    assert set(actions) == {
        "fraud_ops_review", "manual_trust_review", "recruiter_review",
        "request_additional_documentation", "followup_interview", "proceed_to_next_stage",
    }
