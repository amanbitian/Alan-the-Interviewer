"""Parity: brain/TuringResumeNormalizer.ts `normalize` vs turing_resume_normalizer.py."""
from __future__ import annotations

import random

from buddy.services.buddy.brain.turing_resume_normalizer import TuringResumeNormalizer
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MODULE = "server/services/alan/brain/TuringResumeNormalizer"

TITLES = [
    "Software Engineer", "Senior Software Engineer", "Sr. Developer", "Jr Developer", "Junior Analyst",
    "Intern", "Engineering Intern", "Trainee", "VP of Engineering", "Vice President, Sales", "Director",
    "Head of Product", "Head, Data", "Engineering Manager", "Lead Engineer", "Principal Scientist",
    "Staff Engineer", "  ", "", None, "CTO", "éjunior dev", "Ｓenior", "internship coordinator",
    "Seniority Analyst", "junior.", "jr.", "SR", "Data Scientist 🚀",
]
COMPANIES = ["Acme", "  Google  ", "", None, "Turing", "Meta Platforms", "Ünïcode GmbH", "株式会社",
             "\ufeffBOM Corp\u00a0", "\x1cSep\x1c", "\x85", "\u3000"]
EMP_TYPES = [None, "", "\x1cfull", "Full-time", "full time", "Contract", "Part-time", "Internship", "Freelance", "  FULL  ", "Self-employed"]
SCHOOLS = ["MIT", "Stanford University", "", None, "  IIT Bombay "]
DEGREES = ["BSc", "Master of Science", "", None, "PhD"]
FIELDS = ["Computer Science", "", None, "Physics"]


def _date(rng: random.Random):
    r = rng.random()
    if r < 0.18:
        return None
    if r < 0.24:
        return rng.choice([{}, [], "2020-01", {"year": None}, {"month": 3}, {"year": "2019"}, {"year": "2019", "month": "7"},
                           {"year": "20x", "month": 1}, {"year": " 2018 ", "month": " 4"}, {"year": 2019.0, "month": 3.0},
                           {"year": 2019.5, "month": 3}, {"year": 99, "month": 1}, {"year": 2020, "month": 12, "day": 3},
                           {"year": "", "month": ""}, {"year": True, "month": 1}, {"year": "2021abc", "month": "02x"},
                           {"year": 12345, "month": 123}])
    d = {"year": rng.randint(1995, 2027)}
    if rng.random() < 0.85:
        d["month"] = rng.randint(1, 12)
    if rng.random() < 0.2:
        d["day"] = rng.randint(1, 28)
    return d


def _exp(rng: random.Random):
    if rng.random() < 0.03:
        return rng.choice([{}, {"title": "Solo"}])
    e = {
        "company": rng.choice(COMPANIES),
        "title": rng.choice(TITLES),
        "starts_at": _date(rng),
        "ends_at": _date(rng),
        "description": rng.choice([None, "", "   ", "Built things.", "x" * rng.randint(1, 50), "Led •  migrations\nto k8s"]),
        "location": rng.choice([None, "", "Remote", "Berlin, DE"]),
    }
    if rng.random() < 0.8:
        e["employment_type"] = rng.choice(EMP_TYPES)
    return e


def _edu(rng: random.Random):
    return {
        "school": rng.choice(SCHOOLS),
        "degree_name": rng.choice(DEGREES),
        "field_of_study": rng.choice(FIELDS),
        "starts_at": _date(rng),
        "ends_at": _date(rng),
    }


def _cert(rng: random.Random):
    return {
        "name": rng.choice(["AWS SAA", "", None, "  CKA "]),
        "authority": rng.choice(["Amazon", "", None]),
        "display_source": rng.choice(["coursera.org", "", None]),
        "starts_at": _date(rng),
    }


def _profile(rng: random.Random):
    r = rng.random()
    if r < 0.04:
        return rng.choice([{}, {"parsedResume": None}, {"parsedResume": []}, {"parsedResume": "x"},
                           {"parsedResume": {}}, {"parsedResume": {"experiences": "nope"}}])
    pr = {
        "experiences": [_exp(rng) for _ in range(rng.randint(0, 5))],
        "education": [_edu(rng) for _ in range(rng.randint(0, 3))],
    }
    if rng.random() < 0.6:
        pr["certifications"] = [_cert(rng) for _ in range(rng.randint(0, 3))]
    for k, choices in {
        "full_name": ["Ada Lovelace", "", "  ", None, " José  Ñúñez ", "\ufeff", "\x1f"],
        "first_name": ["Ada", "", None],
        "last_name": ["Lovelace", None, "  "],
        "city": ["London", "", None],
        "state": ["England", None],
        "country_full_name": ["United Kingdom", "", None],
        "headline": [None, "Builder", "h" * 250, "  "],
        "summary": [None, "", "Summary text.", "s" * 700, "😀" * 650],
    }.items():
        if rng.random() < 0.7:
            pr[k] = rng.choice(choices)
    prof = {"parsedResume": pr}
    if rng.random() < 0.5:
        prof["applicationData"] = rng.choice([
            None, {}, {"fullName": "App Name", "summary": "App summary"}, {"fullName": "  "}, {"summary": "a" * 610},
        ])
    if rng.random() < 0.6:
        prof["roleApplied"] = rng.choice(["Data Scientist", "", None, 42])
    return prof


@requires_ts
def test_turing_resume_normalize_matches_typescript():
    rng = random.Random(4242)
    cases = [[_profile(rng)] for _ in range(600)]
    ts = ts_call_batch_ext(MODULE, "new:TuringResumeNormalizer.normalize", cases)
    svc = TuringResumeNormalizer()
    non_null = 0
    for (prof,), expected in zip(cases, ts):
        got = svc.normalize(prof)
        assert normalize(got) == expected, prof
        non_null += expected is not None and "__error__" not in expected
    assert non_null > 300
