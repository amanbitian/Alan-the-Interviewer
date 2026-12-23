"""Seeded session generator for the BrainScoringPipeline.run() parity test.

A spec is TS-shaped (camelCase entity rows per table + raw collaborator
payloads); `canonicalise` pushes the raw payloads through the TS zod schemas
(shim `canon`) so both runs receive the identical post-parse objects.
"""
from __future__ import annotations

import random
from typing import Any

STAGES = [
    "opening", "identity", "closing", "education1", "educationMasters", "employment1", "employmentSkim2",
    "chronology", "projectFocus", "roleCredibility", "consistencyStressTest", "jobSpecificFit",
    "behavioralPlausibility", "candidateAddendum", "mysteryStage", " employment3 ", "",
]
WS = ["", " ", "\t", "\n", "﻿", "\x1c", " ", " "]
WORDS = ["I", "built", "Kafka", "pipelines", "at", "Acme", "for", "3 years", "😀", "MSc", "in", "Pune", "é", "ß", "C++", "quit"]


def rtext(rng: random.Random, n: int = 8) -> str:
    if rng.random() < 0.08:
        return "".join(rng.choice(WS) for _ in range(rng.randint(0, 2)))
    words = [rng.choice(WORDS) for _ in range(rng.randint(1, n))]
    s = rng.choice(WS) + " ".join(words) + rng.choice(WS)
    if rng.random() < 0.05:
        # UTF-16 slice boundaries (200 / 400 units)
        s = "😀" * rng.choice([rng.randint(97, 102), rng.randint(197, 202)]) + s * 3
    return s


def _iso(i: int) -> str:
    return f"2026-10-01T10:{i // 60:02d}:{i % 60:02d}.{(i * 7) % 1000:03d}Z"


def rclaim_assessment(rng: random.Random, stage_ids: list[str]) -> dict:
    return {
        "stageId": rng.choice(stage_ids + ["orphanStage"]) or "x",
        "targetClaim": rtext(rng, 4),
        "claimImportance": rng.choice(["high", "medium", "low", "HIGH", None]),
        "status": rng.choice(["SUPPORTED", "PARTIALLY_SUPPORTED", "CONCERNING", "partial", "Concern"]),
        "evidenceSummary": rtext(rng, 5),
        "reasonBullets": [rtext(rng, 4) for _ in range(rng.randint(0, 3))],
        "fraudPattern": rng.choice([None, "NONE", "WRONG_CLAIM", "abusive language", "NO_KNOWLEDGE", "IMPERSONATION"]),
        "clarityStatus": rng.choice(["CLEAR", "CONCERNING", None]),
        "clarityReason": rng.choice(["", None, rtext(rng, 3)]),
    }


def rclaim_scorer(rng: random.Random, stage_ids: list[str]) -> dict:
    d = _rclaim_scorer(rng, stage_ids)
    return {k: v for k, v in d.items() if v is not None}  # absent → schema default


def _rclaim_scorer(rng: random.Random, stage_ids: list[str]) -> dict:
    return {
        "sessionId": "x",
        "claimAssessments": [rclaim_assessment(rng, stage_ids) for _ in range(rng.randint(0, 6))],
        "communicationClarity": {
            "assessment": rng.choice(["CLEAR", "moderate", "MIXED", "UNCLEAR", "NOT_ASSESSED", "weird"]),
            "reasonBullets": [rtext(rng, 3) for _ in range(rng.randint(0, 2))],
        },
        "jobFit": rng.choice([None, {"rating": rng.choice(["STRONG", "WEAK", "x"]), "summary": rtext(rng, 3)}]),
        "interviewCompletion": rng.choice(
            [None, {"status": rng.choice(["completed", "Abandoned by candidate", "technical-failure", "zzz"]), "reasoning": rtext(rng, 3)}]
        ),
        "sessionAssistAssessment": rng.choice(
            [
                None,
                {
                    "assessment": rng.choice(["likely", "Possible", "no signal", "?"]),
                    "patternOccurrences": rng.choice([0, 1, 3, "2", 2.7, "x"]),
                    "evidenceStages": rng.choice([[], ["employment1"], ["", "chronology"], "x"]),
                    "reasoning": rtext(rng, 3),
                },
            ]
        ),
        "locationAssessment": rng.choice(
            [
                None,
                {
                    "locationMismatch": rng.choice([True, False, "yes", 0]),
                    "canonicalSignals": {
                        "resume": rng.choice(["IN", "us", None, "USA"]),
                        "device": rng.choice(["IN", None]),
                        "candidateStated": rng.choice(["GB", None]),
                    },
                    "reasoning": rtext(rng, 3),
                },
            ]
        ),
    }


DIMS = ["education", "employment", "roleCredibility", "communicationClarity", "jobDescriptionScore"]


def rm5(rng: random.Random) -> dict:
    def dim():
        return {
            "label": rng.choice(["PASS", "UNCERTAIN", "CONCERNING", "pass"]),
            "status": rng.choice([None, "verified", "unclear", "inconsistent"]),
            "reasonBullets": [rtext(rng, 3) for _ in range(rng.randint(0, 3))],
            "evidenceQuestion": rng.choice([None, rtext(rng, 3)]),
            "score": rng.choice([None, 1, 3, 4.5]),
            "summary": rng.choice(["", rtext(rng, 3)]),
            "topEvidence": rng.choice([[], [rtext(rng, 2)]]),
            "topConcerns": rng.choice([[], [rtext(rng, 2)]]),
        }

    ts: dict[str, Any] = {d: dim() for d in DIMS}
    if rng.random() < 0.5:
        ts["identity"] = {"reasonBullets": rng.choice([[], [rtext(rng, 2)]])}
    if rng.random() < 0.5:
        ts["liveness"] = {"reasonBullets": rng.choice([[], [rtext(rng, 2)]])}
    if rng.random() < 0.4:
        ts["location"] = {"label": rng.choice(["PASS", "CONCERNING", "UNCERTAIN"]), "reasonBullets": [rtext(rng, 2)]}
    return {
        "fraudSignalsFound": rng.choice([[], ["sig1"]]),
        "evidencePerSignal": rng.choice([{}, {"sig1": "quote"}]),
        "candidateCorrectionsOfResume": [],
        "trackScores": ts,
        "finalVerdict": rng.choice(["REAL", "FAKE", "UNCERTAIN"]),
        "finalVerdictConfidence": rng.choice([0.5, 0.82]),
        "finalVerdictReasonBullets": [rtext(rng, 4) for _ in range(rng.randint(0, 2))],
        "routingDecision": rng.choice(
            ["proceedToNextStage", "recruiterReview", "fraudOpsReview", "followupInterview"]
        ),
    }


def rlightweight(rng: random.Random) -> dict:
    return {
        "verdict": rng.choice(["REAL", "FAKE", "UNCERTAIN", "INCOMPLETE", "CLEAN", "CLEAN", "CLEAN", "UNCERTAIN"]),
        "locationMismatch": rng.choice([True, False]),
        "explicitAbandonment": rng.choice([True, False]),
        "interviewCompletion": rng.choice([None, "completed", "cut off", "abandoned"]),
        "reasoning": rtext(rng, 12),
    }


def rcx(rng: random.Random) -> dict:
    return {
        "candidateExperienceScore": rng.choice([2, 4, 5]),
        "label": rng.choice(["Good", "Mixed", "Bad"]),
        "dimensions": {k: rng.choice([1, 3, 5]) for k in ["singleQuestion", "followUpCoherence", "transitionQuality", "toneSafety", "questionLength"]},
        "compoundQuestionExamples": [],
        "jarringTransitionExamples": [],
        "worstMoment": None,
        "bestMoment": rng.choice([None, "x"]),
    }


def gen_spec(rng: random.Random, n: int) -> dict:
    sid = f"sess-{n}"
    snap_id = f"snap-{n}"
    submit_id = 1000 + n
    plan_stages: list[dict] = []
    used = rng.sample([s for s in STAGES if s.strip()], rng.randint(0, 8))
    for st in used:
        stage: dict[str, Any] = {"stageId": st}
        if rng.random() < 0.85:
            stage["depthBudget"] = rng.choice([0, 1, 2, 3])
        for key in ("stageLabel", "targetClaim", "evidenceObjective", "minimumSufficientEvidence", "primaryQuestion"):
            if rng.random() < 0.5:
                stage[key] = rng.choice([rtext(rng, 4), "", 7])
        if rng.random() < 0.3:
            stage["branches"] = {"vague": {"evidenceObjective": rtext(rng, 3), "minimumSufficientEvidence": rtext(rng, 2)}, "deep": "str"}
        plan_stages.append(stage)

    turns: list[dict] = []
    evals: list[dict] = []
    seq = 0
    # Half the sessions are long enough to clear Tier 1's D1 (> 6 candidate
    # turns), so the tiers after it — and the fraud stack — actually run.
    for i in range(rng.choice([rng.randint(0, 14), rng.randint(16, 36)])):
        seq += rng.choice([1, 1, 2])
        role = rng.choice(["interviewer", "candidate", "candidate", "system"]) if i else rng.choice(["interviewer", "candidate"])
        tid = f"{sid}-t{i}"
        turns.append(
            {
                "id": tid,
                "sessionId": sid,
                "sequenceNum": seq,
                "role": role,
                "contentText": rng.choice([rtext(rng, 10), rtext(rng, 10), None, ""]),
                "responseStartLatencyMs": rng.choice([None, 0, 125, 1200, 3001, 5000, 7001, 9000, 2125, 375]),
                "answerClassification": rng.choice([None, "specific", "vague"]),
            }
        )
        if role == "candidate" and rng.random() < 0.75:
            evals.append(
                {
                    "id": f"{tid}-e",
                    "turnId": tid,
                    "sessionId": sid,
                    "classification": rng.choice(["specific", "vague", "evasive", ""]),
                    "stageId": rng.choice(used + ["", " chronology ", "employment1"]) if used else rng.choice(["", "employment1", "opening"]),
                    "branchFired": rng.choice([None, "", "vague", "deep", "missing"]),
                    "createdAt": _iso(len(evals) * 3 + rng.randint(0, 2)),
                }
            )
    rng.shuffle(turns)  # the repos order by sequenceNum

    claims_json = rng.choice(
        [
            None,
            {},
            {"candidateName": "Ann Lee", "appliedRole": "SWE", "identity": {"name": "Ann", "currentLocation": rng.choice([None, "Pune, IN", "Austin, TX, US"])},
             "education": rng.choice([[], [{"institution": "IIT", "degree": "BTech"}]]), "employment": [], "credentials": [], "timelineFlags": []},
            {"broken": True},
        ]
    )
    snapshots = []
    if rng.random() < 0.85:
        snapshots.append(
            {
                "id": snap_id,
                "claimsJson": claims_json,
                "rawProfile": rng.choice([{}, {"parsedResume": {"phone_country_code": "+91", "location": "Pune, India"}}, {"parsedResume": []}, {"parsedResume": "x"}]),
            }
        )
    claim_rows = []
    for j in range(rng.randint(0, 4)):
        claim_rows.append(
            {
                "id": f"{sid}-c{j}",
                "sessionId": sid,
                "category": rng.choice(["education", "employment", "credential", "skill"]),
                "subtype": rng.choice(["degree", "job", "cert"]),
                "normalized": rng.choice(
                    [
                        {},
                        {"candidate_name": "Ravi", "institution_name": "IIT", "start_year": "2010", "end_year": 2014},
                        {"company_name": "Acme", "title": "SWE", "start_date": "2019-01", "description": rtext(rng, 3)},
                        {"name": "AWS SA", "issuer": "AWS", "year": "٢٠٢٠"},
                    ]
                ),
                "importance": rng.choice(["high", "medium", "low", None, "critical"]),
            }
        )
    liveness = []
    for j in range(rng.randint(0, 6)):
        liveness.append(
            {
                "id": f"{sid}-l{j}",
                "sessionId": sid,
                "multipleFacesSeen": rng.choice([0, 1, None]),
                "virtualBackgroundActive": rng.choice([0, 1, None]),
                "rawSignal": rng.choice([None, {"clientResult": {"detected": True, "confidence": 0.8}}, {"clientResult": {"detected": False, "confidence": 0.1}}, {}]),
                "outcome": rng.choice(["detected", "not_detected", "unknown"]),
                "confidence": rng.choice([None, "0.500", "0.900", "0.100", "0.000"]),
            }
        )
    audit = [
        {"sessionId": sid, "action": rng.choice(["session.tab_switch", "session.fullscreen_exit", "session.external_screen", "session.other"])}
        for _ in range(rng.randint(0, 5))
    ]
    job_id = rng.choice([None, 7700 + n, 900000 + n])
    session = {
        "id": sid,
        "userId": rng.choice([5, 42]),
        "roleApplied": rng.choice([None, "Backend Engineer"]),
        "trackChallengeId": rng.choice([11, 12]),
        "promptVersion": rng.choice([None, "pv-9"]),
        "scorerPromptVersion": rng.choice([None, "sp-3", ""]),
        "profileSnapshotId": snap_id,
        "submitId": submit_id,
        "consentIpLocation": rng.choice([None, "Pune, MH, IN", "Austin, TX, us", "garbage", "Berlin, ﻿DE"]),
        "browserMetadata": rng.choice([None, {}, {"browserTimezone": "Asia/Kolkata"}, {"browserTimezone": "America/Chicago"}]),
        "startedAt": rng.choice([None, "2026-10-01T09:58:01.123Z"]),
        "durationSeconds": rng.choice([None, 1800]),
        "interviewType": rng.choice(["non_technical_authenticity_screen", "general"]),
        "tabSwitchCount": rng.choice([None, 0, 3]),
        "fullscreenExitCount": rng.choice([None, 1]),
        "externalScreenCount": rng.choice([None, 0, 2]),
        "networkUnstable": rng.choice([0, 1, None]),
        "biometricConsent": rng.choice([0, 1]),
        "recommendedAction": rng.choice([None, "recruiter_review"]),
        "recommendationReason": rng.choice([None, "old reason"]),
    }
    existing_flags = [
        {"id": f"{sid}-rf{j}", "sessionId": sid, "flag": rng.choice(["track_score_high_risk", "liveness_lock", "location_mismatch", "contradiction_high_severity", "session_assist"]), "severity": "high", "description": "old"}
        for j in range(rng.randint(0, 3))
    ]
    stage_ids = [s for s in used] or ["employment1"]
    single_fail = rng.random() < 0.05
    llm: dict[str, Any] = {
        "lightweightPrompt": rng.choice([None, {"promptId": 9, "version": "3", "content": "x", "modelName": "m"}]),
        # M5 v4 fraud stack: what the (faked) FraudStackPipeline hands back.
        "fraudGates": rfraud_gates(rng),
        "tier4": rng.choice([None, rtier4(rng), rtier4(rng)]),
        "locationV2": rng.choice([None, rlocation_v2(rng), rlocation_v2(rng)]),
        "scorecard": rng.choice([{"__throw__": rng.choice(["", "scorecard down"])}, None, None]) or rscorecard_outcome(rng),
        "scorer": {"__throw__": "m5 down"} if single_fail else {"m5": ("m5", rm5(rng)), "inputTokens": 100, "outputTokens": 50, "repaired": rng.choice([True, False])},
        "claimScorer": {"__throw__": "claim scorer down"} if rng.random() < 0.05 else {
            "output": ("claimScorer", rclaim_scorer(rng, stage_ids)),
            "inputTokens": 200, "outputTokens": 80, "latencyMs": 900, "repaired": rng.choice([True, False]),
            "promptVersion": "v4.5", "modelName": rng.choice([None, "gpt-x"]),
        },
        "lightweight": rng.choice([{"__throw__": "t2 " + "😀" * 60}, None, None]) or {
            "output": ("lightweight", rlightweight(rng)), "inputTokens": 10, "outputTokens": 5, "latencyMs": 120,
            "repaired": rng.choice([True, False]), "promptVersion": "1", "modelName": "m",
        },
        "cx": rng.choice([{"__throw__": "cx down"}, None]) or {"cx": ("cx", rcx(rng)), "inputTokens": 1, "outputTokens": 1},
    }
    return {
        "sessionId": sid if rng.random() > 0.02 else "missing-session",
        "jobLookupThrows": rng.random() < 0.1,
        "trackInsertFails": rng.random() < 0.04,
        "tables": {
            "sessions": [session],
            "submits": [{"submitId": submit_id, "jobId": job_id}] if rng.random() < 0.9 else [],
            "turns": turns,
            "evaluations": evals,
            "plans": [{"sessionId": sid, "planJson": {"stages": plan_stages, "rationale": rng.choice([rtext(rng, 5), None, 3])}}] if rng.random() < 0.9 else [],
            "snapshots": snapshots,
            "claims": claim_rows,
            "liveness": liveness,
            "audit": audit,
            "jobDetails": [{"jobId": 7700 + n, "summarisedPublicDescription": rng.choice([None, "  ", "Build APIs ﻿"])}],
            "trackScores": [{"id": f"{sid}-old", "sessionId": sid, "dimension": "education", "status": "unclear", "score": 3, "confidence": "0.500", "summary": "", "topEvidence": [], "topConcerns": [], "label": "PASS", "reasonBullets": None, "evidenceQuestion": None}] if rng.random() < 0.3 else [],
            "finalReports": [{"id": f"{sid}-fr", "sessionId": sid, "schemaVersion": "1.0", "report": {"old": True}}] if rng.random() < 0.3 else [],
            "riskFlags": existing_flags,
        },
        "llm": llm,
    }


# ── M5 v4 fraud stack (canned FraudStackPipeline results) ───────────────────

PROMPT_ROW = {"promptId": "p-77", "version": "v2.9", "content": "x", "modelName": "m"}


def rfraud_gates(rng: random.Random) -> dict:
    """`FraudStackGates`. Disabled half the time (no prompt rows on the
    challenge); otherwise a random subset of the layers is switched on."""
    def row():
        return dict(PROMPT_ROW) if rng.random() < 0.6 else None

    if rng.random() < 0.5:
        tier4 = {"identity": None, "curtain": None, "video": None}
        location, scorecard = None, None
    else:
        tier4 = {"identity": row(), "curtain": row(), "video": row()}
        location, scorecard = row(), (dict(PROMPT_ROW) if rng.random() < 0.8 else None)
    enabled = bool(tier4["identity"] or tier4["curtain"] or tier4["video"] or location or scorecard)
    return {"tier4": tier4, "locationExtractor": location, "scorecard": scorecard, "enabled": enabled}


def _rframes(rng: random.Random, pipeline: str, flagged_label: str) -> dict:
    n = rng.randint(0, 5)
    frames = []
    for i in range(n):
        v = rng.choice([flagged_label, "REAL", "REAL", "UNKNOWN", "ERROR"])
        f = {"frame": f"t{i * 10:03d}.jpg", "verdict": v, "reasoning": rtext(rng, 4)}
        if pipeline == "video":
            f["content"] = rtext(rng, 3)
        frames.append(f)
    flagged = len([f for f in frames if f["verdict"] == flagged_label])
    status = rng.choice(["ok", "ok", "error", "disabled"])
    final = {
        "ok": rng.choice(
            ["REAL", "CURTAIN_BACKGROUND", "HEAVILY_DARK", "HEAVILY_BLURRED"]
            if pipeline == "curtain"
            else ["REAL", "AI_TOOL_USAGE"]
        ),
        "error": "INSUFFICIENT_DATA",
        "disabled": "NOT_CHECKED",
    }[status]
    out = {
        "pipeline": pipeline,
        "status": status,
        "finalVerdict": final,
        "framesTotal": n,
        "framesFlagged": flagged,
        "framesUnknown": len([f for f in frames if f["verdict"] == "UNKNOWN"]),
        "framesErrored": len([f for f in frames if f["verdict"] == "ERROR"]),
        "perFrame": frames,
        "latencyMs": rng.choice([0, 812]),
    }
    if pipeline == "curtain" and rng.random() < 0.5:
        out["framesAvailable"] = n + rng.randint(0, 20)
    if status == "error":
        out["error"] = rng.choice(["no_snapshots", "llm_error"])
    if status == "disabled":
        out["reason"] = "no active prompt row"
    return out


def rtier4(rng: random.Random) -> dict:
    """`Tier4Outcome` as `Tier4Runner.run` returns it."""
    id_status = rng.choice(["ok", "ok", "error", "disabled"])
    identity = {
        "pipeline": "identity",
        "status": id_status,
        "finalVerdict": {
            "ok": rng.choice(["REAL", "FRAUD_IMPERSONATION", "NEEDS_REVIEW_CONFLICT", "NO_REFERENCE", "NO_FACE", "AI_PROFILE"]),
            "error": "INSUFFICIENT_DATA",
            "disabled": "NOT_CHECKED",
        }[id_status],
        "adaface": rng.choice(
            [
                {"similarity": None, "verdict": "NOT_AVAILABLE"},
                {"similarity": 0.4125, "verdict": "STRONG_MATCH"},
                {"similarity": 0.0625, "verdict": "LIKELY_DIFFERENT"},
                {"similarity": None, "verdict": "ERROR:TypeError"},
            ]
        ),
        "gpt": rng.choice(
            [
                {"verdict": "NOT_RUN", "reasoning": ""},
                {"verdict": "SAME", "reasoning": rtext(rng, 5)},
                {"verdict": "DIFFERENT_PERSON", "reasoning": rtext(rng, 5)},
            ]
        ),
        "referenceSource": rng.choice(["profile_pic_live", "none"]),
        "latencyMs": rng.choice([0, 1500]),
    }
    audio = rng.choice(
        [
            {"pipeline": "audio", "status": "disabled", "finalVerdict": "NOT_CHECKED", "reason": "Reality Defender API key not configured (BUDDY_REALITY_DEFENDER_API_KEY).", "latencyMs": 0},
            {"pipeline": "audio", "status": "ok", "finalVerdict": rng.choice(["REAL", "AI_VOICE", "VOICE_SUSPICIOUS"]), "requestId": "rd-1", "rdStatus": "FAKE", "rdScore": rng.choice([12, 50, 91.5]), "rdModels": [], "clipsTotal": 4, "clipsMerged": 4, "latencyMs": 9000},
            {"pipeline": "audio", "status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "ffmpeg_missing", "latencyMs": 3},
        ]
    )
    pipelines = {
        "identity": identity,
        "curtain": _rframes(rng, "curtain", "FABRIC_CURTAIN"),
        "video": _rframes(rng, "video", "FAKE"),
        "audio": audio,
    }
    fraud = {"FRAUD_IMPERSONATION", "CURTAIN_BACKGROUND", "AI_TOOL_USAGE", "AI_VOICE"}
    if any(p["finalVerdict"] in fraud for p in pipelines.values()):
        overall = "FRAUD"
    elif any(p["status"] == "error" for p in pipelines.values()):
        overall = "SUSPICIOUS"
    else:
        overall = "REAL"
    return {"overallVerdict": overall, "overallReason": rtext(rng, 6), "pipelines": pipelines, "latencyMs": rng.choice([0, 4200])}


def rlocation_v2(rng: random.Random) -> dict:
    """`LocationV2Outcome` — `{block, extractor}`."""
    problem = rng.choice([None, None, "PROBLEM_1", "PROBLEM_2", "PROBLEM_3", "PROBLEM_4", "PROBLEM_5"])
    return {
        "block": {
            "profileCountry": rng.choice(["IN", "US", None]),
            "candidateSaidCountry": rng.choice(["IN", "GB", "BLANK"]),
            "deviceCountry": rng.choice(["IN", "US", None]),
            "browserTimezone": rng.choice(["Asia/Kolkata", "America/Chicago", None]),
            "browserTzCountryGuess": rng.choice(["IN", "US", None]),
            "utcOffsetTolerant": rng.choice([True, False]),
            "problem": problem,
            "narrative": rtext(rng, 8) if problem else "",
            "candidateSaidCity": rng.choice([None, "Pune"]),
            "candidateSaidVerbatim": rng.choice(["", "I am based in Pune"]),
        },
        "extractor": {
            "said": {"countryIso": "IN", "city": None, "verbatim": ""},
            "inputTokens": 40, "outputTokens": 9, "latencyMs": 310, "repaired": False,
            "promptVersion": "v1", "modelName": "m",
        },
    }


def rscorecard_outcome(rng: random.Random) -> dict:
    """`M5ScorecardWriterOutcome`, as the (faked) writer returns it — already
    schema-validated and verdict-snapped on the real path."""
    verdict = rng.choice(["REAL", "UNCERTAIN", "FAKE"])
    card: dict[str, Any] = {
        "schema_version": "v2.9",
        "overview": {
            "result": verdict,
            "recommended_action": rng.choice(["proceed_to_next_stage", "recruiter_review", "fraud_ops_review"]),
            "fraud_severity": rng.choice(["none", "medium", "high"]),
            "headline_reason": rng.choice(["", rtext(rng, 6)]),
            "candidate_summary_bullets": [rtext(rng, 5) for _ in range(rng.randint(0, 4))],
            "mean_score": rng.choice([3.4, 5, None]),
        },
        "top_cards": rng.choice(
            [
                {},
                {"fraud_assessment": {"severity_label": verdict, "one_line": rng.choice(["", rtext(rng, 5)]),
                                      "concerns": [{"observation": rtext(rng, 4)} for _ in range(rng.randint(0, 2))]}},
            ]
        ),
        "interview_assessments": [
            {
                "category_key": rng.choice(["employment", "education", "role_credibility", "communication_clarity", "job_specific_fit", "identity", "location", "mystery", 7]),
                "summary_bullet": rng.choice(["", rtext(rng, 5), None]),
                "why_concerning_bullet": rng.choice(["", rtext(rng, 4)]),
                "evidence_refs": rng.choice([[], [{"q": "Q2", "excerpt": rtext(rng, 4)}, {"q": "Q3"}], "x"]),
            }
            for _ in range(rng.randint(0, 6))
        ],
    }
    if rng.random() < 0.6:
        card["concerns_list"] = [
            {"title": rng.choice(["", rtext(rng, 2)]), "description": rng.choice(["", rtext(rng, 5)])}
            for _ in range(rng.randint(0, 3))
        ]
    if rng.random() < 0.5:
        card["key_concerns_chips"] = [rtext(rng, 2) for _ in range(rng.randint(0, 3))]
    if rng.random() < 0.6:
        card["resume_authenticity"] = {"fraud_verdict": verdict, "fraud_summary": rng.choice(["", rtext(rng, 6)])}
    if rng.random() < 0.7:
        card["reviewer_notes"] = rng.choice(["", rtext(rng, 7)])
    snapped = rng.choice([[], [], ["overview.result", "overview.recommended_action"]])
    card["_provenance"] = {
        "model": "m", "promptId": "p-77", "promptVersion": "v2.9", "seed": None, "systemFingerprint": None,
        "generatedAt": "2026-11-20T10:00:00.000Z", "verdictFieldsSnapped": snapped,
    }
    return {
        "scorecard": card,
        "modelVerdict": rng.choice([verdict, None, "REAL"]),
        "verdictFieldsSnapped": snapped,
        "inputTokens": 5000, "outputTokens": 1800, "latencyMs": 42000,
        "repaired": rng.choice([True, False]), "promptVersion": "v2.9", "modelName": "m",
    }


def collect_canon(obj: Any, acc: list) -> None:
    """Find every ("kind", raw) placeholder tuple."""
    if isinstance(obj, tuple) and len(obj) == 2 and isinstance(obj[0], str):
        acc.append(obj)
        collect_canon(obj[1], [])
        return
    if isinstance(obj, dict):
        for v in obj.values():
            collect_canon(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            collect_canon(v, acc)


def substitute(obj: Any, parsed: dict) -> Any:
    if isinstance(obj, tuple) and len(obj) == 2 and isinstance(obj[0], str):
        return parsed[id(obj)]
    if isinstance(obj, dict):
        return {k: substitute(v, parsed) for k, v in obj.items()}
    if isinstance(obj, list):
        return [substitute(v, parsed) for v in obj]
    return obj
