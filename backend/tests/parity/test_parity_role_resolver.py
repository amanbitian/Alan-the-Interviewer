"""Parity: brain/RoleResolver.ts vs role_resolver.py — keyword table + both resolvers."""
from __future__ import annotations

import random
import re

from buddy.services.buddy.brain import role_resolver
from buddy.services.buddy.brain.role_resolver import resolve_role, resolve_role_with_confidence
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import VE_ROOT, normalize, requires_ts, ts_call_batch

MODULE = "server/services/alan/brain/RoleResolver"

SENIORITY = ["", "Senior ", "Sr. ", "Junior ", "Lead ", "Staff ", "Principal ", "Chief ", "Head of ", "Associate ", "VP, "]
CORES = [
    "Software Engineer", "Software Developer", "Data Scientist", "ML Engineer", "Machine Learning Engineer",
    "Data Analyst", "Business Analyst", "Product Manager", "Project Manager", "Accountant", "Auditor",
    "Financial Analyst", "Registered Nurse", "Nurse Practitioner", "Pharmacist", "Lawyer", "Paralegal",
    "Customer Service Representative", "Sales Manager", "Sales Representative", "Real Estate Agent",
    "Film Editor", "Video Editor", "Post-Production Coordinator", "Motion Graphics Designer", "Graphic Designer",
    "UX Designer", "Mechanical Engineer", "Civil Engineer", "Electrical Engineer", "Industrial Engineer",
    "Pharmacy Technician", "Medical Secretary", "Administrative Assistant", "Executive Assistant",
    "HR Manager", "Recruiter", "Compliance Officer", "Investment Banker", "Personal Financial Advisor",
    "Securities Trader", "Police Officer", "Detective", "Journalist", "Editor", "News Analyst", "Reporter",
    "Producer", "Director", "Audio and Video Technician", "Broadcast Technician", "Concierge", "Shipping Clerk",
    "Order Clerk", "Buyer", "Purchasing Agent", "Procurement Specialist", "Supply Chain Manager",
    "Computer and Information Systems Manager", "IT Manager", "Network Administrator", "DevOps Engineer",
    "Site Reliability Engineer", "Full Stack Developer", "Frontend Developer", "Backend Engineer",
    "Mobile Developer", "QA Engineer", "Test Engineer", "Social Worker", "Child, Family and School Social Worker",
    "Counselor", "Private Detective", "First-Line Supervisor", "General and Operations Manager", "CEO", "CTO",
    "Yoga Instructor", "Chef", "Barista", "Pilot", "Teacher", "Professor", "Research Scientist", "Applied Scientist",
    "NLP Engineer", "Computer Vision Engineer", "AI Engineer", "Data Engineer", "Analytics Engineer",
    "Customer Success Manager", "Account Executive", "Wholesale Sales Rep", "Manufacturing Sales Rep",
    "Medical and Health Services Manager", "Registered nurse (ICU)", "Lawyer / Attorney", "R&D Engineer",
    "Engineer & Analyst", "Editor-in-Chief", "Video/Film editor", "Software Eng.", "SWE", "SDE II",
]
SUFFIX = ["", " II", " III", " (Remote)", " - Contract", ", Platform", " @ Google", " | AI", " / Team Lead", "!!"]
NOISE = ["", "  ", "\t", "\n", " ", "—", "-", "_", ".", "&", "/", "é", "ı", "İ", "K", "ﬁ"]


def _titles() -> list[str]:
    rng = random.Random(7)
    out = [
        "", " ", "general", "Yoga Instructor", "instructor", "cto", "C.T.O.", "data  scientist", "DATA SCIENTIST",
        "data-scientist", "data_scientist", "dataScientist", "film editor film editor", "post production",
        "post-production", "editor film", "İnstructor", "ﬁlm editor", "Ｄata Scientist", "data scientist",
        "data scientist", "ml​engineer", "machine learning engineer data scientist ai engineer",
    ]
    for _ in range(1200):
        r = rng.random()
        if r < 0.75:
            t = rng.choice(SENIORITY) + rng.choice(CORES) + rng.choice(SUFFIX)
            if rng.random() < 0.3:
                t = t.upper() if rng.random() < 0.5 else t.lower()
            if rng.random() < 0.2:
                i = rng.randint(0, len(t))
                t = t[:i] + rng.choice(NOISE) + t[i:]
        elif r < 0.9:
            # combine two roles
            t = rng.choice(CORES) + rng.choice([" and ", " / ", " & ", ", "]) + rng.choice(CORES)
        else:
            alphabet = "abcdefghijklmnopqrstuvwxyz &/-.,()" + "éü中"
            t = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 30)))
        out.append(t)
    return out


def _ts_keyword_table() -> list[tuple[str, list[str]]]:
    src = (VE_ROOT / (MODULE + ".ts")).read_text()
    body = src[src.index("const ROLE_KEYWORDS"): src.index("];\n\n/**\n * Tokenise")]
    body = re.sub(r"//[^\n]*", "", body)
    table: list[tuple[str, list[str]]] = []
    for m in re.finditer(r"\[\s*'([a-z_]+)',\s*\[(.*?)\]\s*,?\s*\]", body, re.S):
        kws = re.findall(r"'((?:[^'\\]|\\.)*)'", m.group(2))
        table.append((m.group(1), kws))
    return table


@requires_ts
def test_keyword_table_is_verbatim():
    ts_table = _ts_keyword_table()
    py_table = [(k, list(v)) for k, v in role_resolver.ROLE_KEYWORDS]
    assert len(ts_table) == len(py_table) and len(ts_table) > 40
    assert ts_table == py_table


@requires_ts
def test_resolve_role_matches_typescript():
    titles = _titles() + [None]
    ts = ts_call_batch(MODULE, "resolveRole", [[t] for t in titles])
    assert [resolve_role(t) for t in titles] == ts
    # sanity: the corpus actually reaches many role keys
    assert len(set(ts)) > 30


@requires_ts
def test_resolve_role_with_confidence_matches_typescript():
    titles = _titles() + [None]
    ts = ts_call_batch_ext(MODULE, "resolveRoleWithConfidence", [[t] for t in titles])
    for t, expected in zip(titles, ts):
        assert normalize(resolve_role_with_confidence(t)) == expected, t
