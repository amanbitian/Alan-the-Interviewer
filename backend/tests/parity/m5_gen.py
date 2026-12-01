"""Random-but-valid input generators for the M5 scoring parity tests.

Built from the TS types / zod schemas in brain/types/claimScore.ts,
brain/types/score.ts, brain/types/integrity.ts and the scoring modules'
argument interfaces. Every generator takes a `random.Random` so the suites
are reproducible (fixed seeds in the tests). "Missing" fields are modelled by
leaving the key out (JS `undefined`); `None` is JS `null`.
"""
from __future__ import annotations

import random
from typing import Any

MISSING = object()

STAGE_IDS = [
    "opening", "identity", "closing", "chronology", "projectFocus", "roleCredibility",
    "consistencyStressTest", "jobSpecificFit", "behavioralPlausibility", "candidateAddendum",
    "education", "education0", "education1", "employment", "employment0", "employment1",
    "employment2", "employmentSkim0", "employmentSkim3", "technicalDepth", "unknownStage",
    "", " ", "  employment0 ", " jobSpecificFit", " projectFocus", "employment0 ",
    "﻿identity", "\x1cemployment1", "behavioralPlausibility ", "Employment0", "EDUCATION",
]
STATUSES = ["SUPPORTED", "PARTIALLY_SUPPORTED", "CONCERNING", "CONCERNING", "CONCERNING", "UNKNOWN", None, MISSING]
FRAUD_PATTERNS = ["NONE", "ABUSIVE_LANGUAGE", "WRONG_CLAIM", "IMPERSONATION", "NO_KNOWLEDGE", None, MISSING]
CLARITY = ["CLEAR", "CONCERNING", "CONCERNING", "UNCLEAR", None, MISSING]
IMPORTANCE = ["high", "medium", "low", None, MISSING]

WORDS = [
    "Kafka", "migration", "the", "candidate", "explicitly", "said", "stop", "I", "led", "team",
    "Café", "naïve", "日本", "😀", "résumé", "ünïcödé", " ", "—", "“quoted”", "\\back", '"q"',
    "tab\tbed", "line\nbreak", "  ", "", "end", "quit", "please,", "this", "has", "to",
]


_WS_POOL = [" ", "\t", "\n", "\u00a0", "\ufeff", "\u2003", "\u2028", "\x1c", "\x85", "\u200b", ""]
_STEM_POOL = ["education", "employment", "employmentSkim", "opening", "identity", "closing", "chronology",
              "projectFocus", "roleCredibility", "consistencyStressTest", "jobSpecificFit",
              "behavioralPlausibility", "candidateAddendum", "educ", "Employment", "x", ""]
# NOT in the pool: Object.prototype member names ("constructor", "toString",
# "__proto__", ...). The TS reads its lookup tables as plain object literals,
# so `STAGE_TO_DIMENSION["toString"]` yields a function and e.g.
# deriveConversationDimensions then throws. That is a TS-side quirk with no
# meaningful Python equivalent and no realistic trigger (an LLM stage id);
# the port deliberately treats those ids like any other unknown id.


def random_stage(rng: random.Random) -> str:
    """Stage id with random JS/Python-divergent padding and suffixes."""
    return (
        "".join(rng.choice(_WS_POOL) for _ in range(rng.randint(0, 2)))
        + rng.choice(_STEM_POOL)
        + rng.choice(["", "", "0", "1", "Skim2", "X", " a"])
        + "".join(rng.choice(_WS_POOL) for _ in range(rng.randint(0, 2)))
    )


def put(d: dict, key: str, value: Any) -> None:
    if value is not MISSING:
        d[key] = value


def text(rng: random.Random, lo: int = 0, hi: int = 12) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(lo, hi)))


def claim(rng: random.Random) -> dict[str, Any]:
    c: dict[str, Any] = {}
    put(c, "stageId", rng.choice(STAGE_IDS + [None, MISSING]) if rng.random() < 0.1 else rng.choice(STAGE_IDS))
    put(c, "targetClaim", text(rng, 1, 6))
    put(c, "claimImportance", rng.choice(IMPORTANCE))
    put(c, "status", rng.choice(STATUSES))
    put(c, "fraudPattern", rng.choice(FRAUD_PATTERNS))
    put(c, "evidenceSummary", text(rng))
    put(c, "reasonBullets", [text(rng, 1, 5) for _ in range(rng.randint(0, 3))] if rng.random() < 0.9 else MISSING)
    put(c, "clarityStatus", rng.choice(CLARITY))
    put(c, "clarityReason", rng.choice([text(rng), None, MISSING]))
    return c


def claims(rng: random.Random, hi: int = 12) -> list[dict[str, Any]]:
    return [claim(rng) for _ in range(rng.randint(0, hi))]


DEPTHS = [0, 1, 2, 3, 4, 2.0, 4.0, 2.5, -1, 5, 10, None, "2", True, [2], {}]


def depth_by_stage(rng: random.Random) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for sid in rng.sample(STAGE_IDS, rng.randint(0, len(STAGE_IDS))):
        out[sid.strip() if rng.random() < 0.5 else sid] = rng.choice(DEPTHS[:5] * 4 + DEPTHS)
    return out


def plan(rng: random.Random) -> Any:
    r = rng.random()
    if r < 0.05:
        return rng.choice([None, {}, {"stages": None}, {"stages": "x"}, {"stages": {}}, [], "plan"])
    stages: list[Any] = []
    for _ in range(rng.randint(0, 12)):
        if rng.random() < 0.08:
            stages.append(rng.choice([None, 0, "s", [], {}, True]))
            continue
        s: dict[str, Any] = {}
        put(s, "stageId", rng.choice(STAGE_IDS + [None, MISSING, 5, ""]))
        put(s, "depthBudget", rng.choice(DEPTHS + [MISSING, MISSING]))
        put(s, "label", text(rng, 1, 3))
        stages.append(s)
    return {"planVersion": "pv2.1", "stages": stages}


def maybe_num(rng: random.Random, choices: list[Any]) -> Any:
    return rng.choice(choices)


def behavioral_counts(rng: random.Random) -> Any:
    if rng.random() < 0.05:
        return rng.choice([None, {}])
    nums = [0, 0, 0, 1, 2, 3, 5, 0.5, 1.9, -2, None, MISSING, "3", "abc", "", " 4 ", True, 1e21, "0x10", "1e2"]
    d: dict[str, Any] = {}
    for k in ("tabSwitchCount", "fullscreenExitCount", "externalScreenCount"):
        put(d, k, rng.choice(nums))
    return d


def behavioral_signals(rng: random.Random) -> Any:
    if rng.random() < 0.15:
        return None
    d: dict[str, Any] = {}
    for k in ("tabSwitchCount", "fullscreenExitCount", "externalScreenCount"):
        put(d, k, rng.choice([0, 1, 2, 7, MISSING, None]))
    put(d, "suspiciousActivity", rng.choice([True, False, False, MISSING]))
    return d


COUNTRY_RAW = [
    "United States", "usa", "US", "us", "India", "IN", "in", " in ", "Nigeria", "NG", "840", "356", "999",
    "Germany", "deutschland", "California", "new york", "Texas", "texas ", "U.S.", "United Kingdom", "uk",
    "Great Britain", "", " ", None, MISSING, 840, 12.5, True, False, "Ⅷ", "ß", "Hong Kong", "hong  kong",
    "1", "12", " fr ", "\x1cFR", "fR", "F1", "FRA",
]
LOCATIONS = [
    "Lagos, Nigeria", "Austin, TX", "Austin, Texas", "Pune, Maharashtra, India", "Berlin", "Paris,FR",
    "Paris, fr ", "Paris,\x1cFR", "Paris, FR", ",", " , ", "", None, MISSING, "London, UK",
    "Toronto, Ontario, Canada", "Nowhere, Atlantis", "Dhaka, BD\n", "x,y,", "San Jose, CA, US",
]
PHONES = [
    "+1 415 555 0100", "+44 20 7946 0958", "0091-98765-43210", "+++880 1711", "1246 555", "1876555",
    "  +91 98 ", "+7 495", "", "+", "000", None, MISSING, 14155550100, "abc", "+٩١ 98", "+ 44",
    "+353-1-234", "86 10", "+886 2",
]


def parsed_resume(rng: random.Random) -> Any:
    r = rng.random()
    if r < 0.08:
        return rng.choice([None, MISSING, {}, "resume", [], 5])
    d: dict[str, Any] = {}
    put(d, "country", rng.choice(COUNTRY_RAW))
    put(d, "country_full_name", rng.choice(COUNTRY_RAW))
    put(d, "phone_country_code", rng.choice(PHONES + ["IN", "us", " gb ", "+1", "91", 91]))
    phone = rng.choice([x for x in PHONES if x is not MISSING])
    nums = rng.choice(
        [MISSING, None, [], [phone], [{"number": phone}], [{"num": "1"}], [None],
         [5], [[1]], "notalist", [{"number": 44}]]
    )
    put(d, "personal_numbers", nums)
    return d


def tiered_location_args(rng: random.Random) -> dict[str, Any]:
    d: dict[str, Any] = {}
    put(d, "parsedResume", parsed_resume(rng))
    put(d, "resumeCurrentLocation", rng.choice(LOCATIONS))
    put(d, "consentIpLocation", rng.choice(LOCATIONS))
    put(d, "browserTimezone", rng.choice(["Asia/Kolkata", " America/Chicago ", "", "  ", None, MISSING, 5]))
    put(d, "linkedinCountryRaw", rng.choice(COUNTRY_RAW))
    return d


def location_signals(rng: random.Random) -> Any:
    if rng.random() < 0.1:
        return rng.choice([None, {}])
    d: dict[str, Any] = {}
    for k in ("resume_country", "phone_country", "linkedin_country", "device_country", "browser_timezone"):
        put(d, k, rng.choice(["US", "IN", "NG", None, MISSING, "Asia/Kolkata"]))
    return d


ABANDON_TEXTS = [
    "The candidate explicitly said they want to end the interview.",
    "candidate clearly indicated: please stop",
    "Candidate EXPLICITLY STATED they do not want to continue",
    "candidate explicitly\nsaid\nquit",
    "hostile refusal throughout",
    "Candidate refused to continue after Q3.",
    "please this has to end",
    "Please, this has to end now",
    "candidate explicitly indicated he did not want",
    "candidate explicitly said stop",
    "candidate\x1cexplicitly said stop",
    "candidate clearly stated dont want",
    "candidate explicitly said they don't want this",
    "The interview completed normally.",
    "candidate ſaid stop",
    "Candidate explicitly ſtated quit",
    "",
    "   ",
]


def completion(rng: random.Random) -> Any:
    if rng.random() < 0.08:
        return rng.choice([None, MISSING, {}])
    d: dict[str, Any] = {}
    put(d, "status", rng.choice(["completed", "cut_off", "candidate_abandoned", "technical_failure", MISSING]))
    reasoning = rng.choice(ABANDON_TEXTS + [None, MISSING])
    if isinstance(reasoning, str) and rng.random() < 0.3:
        reasoning = text(rng, 0, 40) + " " + reasoning + " " + text(rng, 0, 40)
    put(d, "reasoning", reasoning)
    return d


def session_assist(rng: random.Random) -> Any:
    if rng.random() < 0.08:
        return rng.choice([None, MISSING, {}])
    d: dict[str, Any] = {}
    put(d, "assessment", rng.choice(["none", "possible", "likely", "LIKELY", None, MISSING]))
    put(d, "patternOccurrences",
        rng.choice([0, 1, 2, 3, 4, 2.7, -1, "3", "x", None, MISSING, True, "Infinity", "-0", [3], "0x3", "1_0", "٣"]))
    put(d, "evidenceStages", rng.choice([[], ["employment0"], MISSING]))
    put(d, "reasoning", rng.choice([text(rng), None, MISSING]))
    return d


def canonical_signals(rng: random.Random) -> Any:
    if rng.random() < 0.15:
        return rng.choice([None, MISSING, {}])
    d: dict[str, Any] = {}
    for k in ("resume", "phone", "linkedin", "device", "browserTzCountry", "candidateStated"):
        put(d, k, rng.choice(["US", "", None, MISSING, MISSING, 5, "IN"]))
    return d


def location_assessment(rng: random.Random) -> Any:
    if rng.random() < 0.08:
        return rng.choice([None, MISSING, {}])
    d: dict[str, Any] = {}
    put(d, "locationMismatch", rng.choice([True, False, False, None, MISSING, 0, 1, "", "yes"]))
    put(d, "canonicalSignals", canonical_signals(rng))
    put(d, "reasoning", rng.choice([text(rng), None, MISSING]))
    return d


SCORES = [None, None, MISSING, 1, 2, 3, 4, 5, 0, 1.5, 2.0, 2.5, 0.1]


def tier_result(rng: random.Random) -> dict[str, Any]:
    return {
        "tier": rng.choice(["tier1", "tier2", "tier3"]),
        "verdict": rng.choice(["REAL", "FAKE", "UNCERTAIN", "INCOMPLETE", "CLEAN", "ERROR", "INCOMPLETE_INTERVIEW",
                               "fake", "clean", "incomplete_interview", "", "bogus", "_INTERVIEW", "REAL_INTERVIEW"]),
        "trigger": text(rng, 0, 5),
        "rule": rng.choice([None, "D1", "HL2"]),
        "latencyMs": rng.randint(0, 999),
    }


def identity_signals(rng: random.Random) -> dict[str, Any]:
    return {
        "biometricConsent": rng.choice([True, True, True, False]),
        "numChecks": rng.choice([0, 1, 2, 3, 4, 5, 8, 12, 15, 20, 2.5]),
        "faceVisibleRatio": rng.choice(
            [0, 0.1, 0.49, 0.5, 0.675, 0.68, 0.8, 0.815, 0.82, 0.9, 0.915, 0.92, 0.925, 1, 0.005, 0.125,
             0.995, 0.335, rng.random(), round(rng.random(), 3)]),
        "avgConfidence": rng.choice([0, 0.5, 0.77, 0.775, 0.78, 0.785, 0.9, 1, 0.125, 0.135, rng.random()]),
        "multipleFacesInstances": rng.choice([0, 0, 1, 2, 3, 4, 7, 2.5, 3.5]),
        "virtualBackgroundInstances": rng.choice([0, 0, 1, 3, 0.5]),
    }


def liveness_signals(rng: random.Random) -> dict[str, Any]:
    fr = [0, 0.2, 0.5, 0.51, 0.505, 0.6, 0.705, 0.995, 0.125, 1, None, MISSING, rng.random()]
    d: dict[str, Any] = {}
    put(d, "tabSwitchAndFullscreenExitCount", rng.choice([0, 0, 1, 2, 3, 5, None, MISSING, 2.5]))
    put(d, "numTurns", rng.choice([0, 0, 3, 5, 6, 7, 8, 12, None, MISSING]))
    put(d, "slowResponseFraction", rng.choice(fr))
    put(d, "slowResponseFraction5s", rng.choice(fr))
    put(d, "slowResponseFraction7s", rng.choice(fr))
    put(d, "networkUnstable", rng.choice([True, False, False, None, MISSING]))
    put(d, "candidateTurnCount", rng.choice([0, 1, 2, 4, 5, 7, 8, 20, None, MISSING, 1.0]))
    put(d, "durationSeconds", rng.choice([0, 29, 30, 90, 150, 600, 1234.5, 2730, None, MISSING]))
    put(d, "latencyCv", rng.choice([None, MISSING, 0, 0.0395, 0.04, 0.1, 0.2, 0.2345, 0.0005, 0.03999, 1.5]))
    put(d, "multipleFacesInstances", rng.choice([0, 1, 2, 3, None, MISSING]))
    put(d, "virtualBackgroundInstances", rng.choice([0, 1, 4, None, MISSING]))
    return d


def integrity_verdict(rng: random.Random) -> dict[str, Any]:
    d: dict[str, Any] = {
        "label": rng.choice(["PASS", "CONCERNING"]),
        "reasonBullets": [text(rng, 1, 4) for _ in range(rng.randint(0, 2))],
        "score": rng.choice([0, 1, 1.5, 2, 2.0, 3, 4, 5, 2.5]),
        "status": rng.choice(["verified", "likelyTrue", "unclear", "inconsistent", "highRisk"]),
        "confidence": rng.choice([0.5, 0.65, 0.85, 0.7000000000000001, 1]),
        "summary": rng.choice(["", text(rng, 1, 8)]),
        "topEvidence": [text(rng, 1, 3) for _ in range(rng.randint(0, 3))],
        "topConcerns": [text(rng, 1, 3) for _ in range(rng.randint(0, 3))],
        "appliedRules": [{"rule": "r", "effect": "e"}] if rng.random() < 0.5 else [],
    }
    return d
