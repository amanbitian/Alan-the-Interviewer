"""Port of server/services/alan/brain/RoleResolver.ts.

Role resolver — maps free-text role titles (from LinkedIn / resume parser)
to PRD role_key values.

Covers all 44 GDPval occupations + 5 custom adjacent overlays from the PRD.
Resolution is deterministic: keyword matching, longest match wins, no LLM.

Faithful port of role_resolver.py (via the TS port) — keyword lists kept
verbatim so the brain team can iterate on the Python file and we mechanically
sync.

Usage:
    from buddy.services.buddy.brain.role_resolver import resolve_role
    resolve_role('Senior Data Scientist')     # → 'data_scientist'
    resolve_role('Staff Software Engineer')   # → 'software_developer'
    resolve_role('Yoga Instructor')           # → 'general'
"""
from __future__ import annotations

import re
from typing import Optional, TypedDict

RoleKey = str

# [role_key, keywords[]] — order within keywords: most specific first.
ROLE_KEYWORDS: tuple[tuple[RoleKey, tuple[str, ...]], ...] = (
    # ── Custom adjacent ───────────────────────────────────────────────────────
    (
        "data_scientist",
        (
            "data scientist",
            "machine learning engineer",
            "ml engineer",
            "ai engineer",
            "data science",
            "research scientist",
            "applied scientist",
            "nlp engineer",
            "computer vision engineer",
            "data analyst",
            "analytics engineer",
            "quantitative analyst",
            "quant analyst",
            "business intelligence",
            "bi analyst",
            "bi developer",
        ),
    ),
    (
        "software_developer",
        (
            "software engineer",
            "software developer",
            "swe",
            "sde",
            "backend engineer",
            "frontend engineer",
            "full stack",
            "fullstack",
            "web developer",
            "mobile developer",
            "ios developer",
            "android developer",
            "platform engineer",
            "infrastructure engineer",
            "devops engineer",
            "site reliability engineer",
            "sre",
            "cloud engineer",
            "embedded engineer",
            "firmware engineer",
            "systems engineer",
            "qa engineer",
            "test engineer",
            "automation engineer",
            "developer",
            "programmer",
            "coder",
        ),
    ),
    (
        "product_manager",
        (
            "product manager",
            "product management",
            "pm",
            "apm",
            "gpm",
            "senior pm",
            "director of product",
            "vp product",
            "head of product",
            "product lead",
            "product owner",
            "growth pm",
            "technical pm",
        ),
    ),
    (
        "designer",
        (
            "ux designer",
            "ui designer",
            "product designer",
            "visual designer",
            "interaction designer",
            "experience designer",
            "graphic designer",
            "brand designer",
            "motion designer",
            "design lead",
            "design manager",
            "head of design",
            "ux researcher",
            "user researcher",
        ),
    ),
    (
        "stem_generalist",
        (
            "civil engineer",
            "electrical engineer",
            "chemical engineer",
            "aerospace engineer",
            "structural engineer",
            "manufacturing engineer",
            "process engineer",
            "quality engineer",
            "environmental engineer",
            "biomedical engineer",
            "materials engineer",
            "robotics engineer",
            "controls engineer",
            "network engineer",
            "hardware engineer",
            "rf engineer",
            "research engineer",
            "r&d engineer",
        ),
    ),
    (
        "medicine_general",
        (
            "physician",
            "doctor",
            "md",
            "surgeon",
            "specialist",
            "medical officer",
            "general practitioner",
            "gp",
            "internist",
            "cardiologist",
            "radiologist",
            "psychiatrist",
            "neurologist",
            "dermatologist",
            "oncologist",
            "obstetrician",
            "pediatrician",
            "anesthesiologist",
            "pathologist",
            "emergency physician",
            "clinical officer",
            "medical director",
        ),
    ),
    (
        "nurse_general",
        (
            "nurse",
            "rn",
            "registered nurse",
            "nurse practitioner",
            "np",
            "clinical nurse",
            "charge nurse",
            "nursing",
            "lpn",
            "lvn",
            "midwife",
            "healthcare assistant",
            "care assistant",
        ),
    ),
    # ── GDPval: Real Estate ────────────────────────────────────────────────────
    (
        "real_estate_broker",
        (
            "real estate broker",
            "broker owner",
            "managing broker",
            "designated broker",
        ),
    ),
    (
        "real_estate_agent",
        (
            "real estate agent",
            "real estate sales",
            "realtor",
            "property agent",
            "leasing agent",
            "lettings agent",
        ),
    ),
    (
        "property_manager",
        (
            "property manager",
            "community manager",
            "hoa manager",
            "facility manager",
            "facilities manager",
            "building manager",
            "asset manager",
            "property management",
        ),
    ),
    (
        "concierge",
        (
            "concierge",
            "guest services",
            "front desk agent",
            "hotel concierge",
            "resident services",
        ),
    ),
    (
        "rental_clerk",
        (
            "rental clerk",
            "counter clerk",
            "rental agent",
            "leasing clerk",
            "car rental",
        ),
    ),
    # ── GDPval: Manufacturing ──────────────────────────────────────────────────
    (
        "industrial_engineer",
        (
            "industrial engineer",
            "lean engineer",
            "operations engineer",
            "continuous improvement",
            "six sigma",
            "industrial engineering",
        ),
    ),
    (
        "mechanical_engineer",
        (
            "mechanical engineer",
            "mechanical design",
            "product engineer",
            "cad engineer",
            "thermal engineer",
            "hvac engineer",
            "mechanical engineering",
        ),
    ),
    (
        "production_supervisor",
        (
            "production supervisor",
            "manufacturing supervisor",
            "line supervisor",
            "shift supervisor",
            "plant supervisor",
            "operations supervisor",
            "warehouse supervisor",
        ),
    ),
    (
        "buyer_purchasing_agent",
        (
            "buyer",
            "purchasing agent",
            "procurement specialist",
            "sourcing specialist",
            "supply chain specialist",
            "category manager",
            "strategic sourcing",
        ),
    ),
    (
        "shipping_inventory_clerk",
        (
            "shipping clerk",
            "receiving clerk",
            "inventory clerk",
            "warehouse clerk",
            "logistics coordinator",
            "inventory control",
            "stock controller",
            "fulfillment associate",
        ),
    ),
    # ── GDPval: Professional, Scientific, Technical ───────────────────────────
    (
        "lawyer",
        (
            "lawyer",
            "attorney",
            "counsel",
            "solicitor",
            "advocate",
            "legal counsel",
            "associate attorney",
            "partner attorney",
            "litigation",
            "corporate counsel",
            "in-house counsel",
        ),
    ),
    (
        "accountant_auditor",
        (
            "accountant",
            "auditor",
            "cpa",
            "chartered accountant",
            "ca",
            "financial accountant",
            "management accountant",
            "tax accountant",
            "internal auditor",
            "external auditor",
            "forensic accountant",
            "controller",
            "comptroller",
        ),
    ),
    (
        "it_manager",
        (
            "it manager",
            "it director",
            "head of it",
            "vp engineering",
            "director of engineering",
            "engineering manager",
            "cto",
            "chief technology officer",
            "head of engineering",
            "computer and information systems manager",
        ),
    ),
    (
        "project_management_specialist",
        (
            "project manager",
            "program manager",
            "scrum master",
            "agile coach",
            "delivery manager",
            "pmo",
            "project coordinator",
            "project management",
            "release manager",
            "engagement manager",
        ),
    ),
    # ── GDPval: Government ─────────────────────────────────────────────────────
    (
        "compliance_officer",
        (
            "compliance officer",
            "compliance manager",
            "regulatory affairs",
            "risk and compliance",
            "compliance analyst",
            "compliance specialist",
            "aml analyst",
            "kyc analyst",
            "ethics officer",
        ),
    ),
    (
        "admin_services_manager",
        (
            "administrative services manager",
            "office manager",
            "operations manager",
            "admin manager",
            "chief of staff",
            "executive assistant manager",
            "facilities coordinator",
        ),
    ),
    (
        "social_worker",
        (
            "social worker",
            "case manager",
            "counselor",
            "family counselor",
            "school counselor",
            "child welfare",
            "community worker",
            "support worker",
            "mental health counselor",
        ),
    ),
    (
        "police_supervisor",
        (
            "police supervisor",
            "detective supervisor",
            "sergeant",
            "lieutenant",
            "police lieutenant",
            "law enforcement supervisor",
        ),
    ),
    (
        "recreation_worker",
        (
            "recreation worker",
            "recreation coordinator",
            "camp counselor",
            "activity coordinator",
            "sports coordinator",
            "youth worker",
        ),
    ),
    # ── GDPval: Health Care ────────────────────────────────────────────────────
    (
        "medical_health_services_manager",
        (
            "medical manager",
            "health services manager",
            "hospital administrator",
            "clinic manager",
            "healthcare manager",
            "practice manager",
            "health administrator",
        ),
    ),
    (
        "medical_secretary",
        (
            "medical secretary",
            "medical administrative assistant",
            "medical receptionist",
            "patient coordinator",
            "clinic coordinator",
            "health unit coordinator",
        ),
    ),
    (
        "office_admin_supervisor",
        (
            "office supervisor",
            "administrative supervisor",
            "admin support supervisor",
            "team leader admin",
        ),
    ),
    # ── GDPval: Finance and Insurance ─────────────────────────────────────────
    (
        "financial_manager",
        (
            "financial manager",
            "finance manager",
            "head of finance",
            "finance director",
            "vp finance",
            "cfo",
            "chief financial officer",
            "treasurer",
            "finance lead",
        ),
    ),
    (
        "financial_analyst",
        (
            "financial analyst",
            "investment analyst",
            "equity analyst",
            "credit analyst",
            "portfolio analyst",
            "fp&a analyst",
            "fp&a manager",
            "budget analyst",
            "valuation analyst",
        ),
    ),
    (
        "personal_financial_advisor",
        (
            "financial advisor",
            "financial planner",
            "wealth manager",
            "financial consultant",
            "investment advisor",
            "cfp",
        ),
    ),
    (
        "securities_sales_agent",
        (
            "securities sales",
            "stockbroker",
            "financial sales",
            "commodities broker",
            "trading sales",
            "institutional sales",
        ),
    ),
    (
        "customer_service_representative",
        (
            "customer service",
            "customer support",
            "customer success",
            "client support",
            "helpdesk",
            "help desk",
            "support agent",
            "support specialist",
            "service representative",
        ),
    ),
    # ── GDPval: Retail Trade ──────────────────────────────────────────────────
    (
        "pharmacist",
        (
            "pharmacist",
            "pharmacy manager",
            "clinical pharmacist",
            "retail pharmacist",
            "dispensary",
            "pharmd",
        ),
    ),
    (
        "retail_supervisor",
        (
            "retail supervisor",
            "store supervisor",
            "floor supervisor",
            "retail team lead",
            "department supervisor",
        ),
    ),
    (
        "general_operations_manager",
        (
            "general manager",
            "operations manager",
            "gm",
            "store manager",
            "branch manager",
            "site manager",
            "regional manager",
            "district manager",
        ),
    ),
    (
        "private_investigator",
        (
            "private investigator",
            "private detective",
            "investigator",
            "fraud investigator",
            "insurance investigator",
        ),
    ),
    # ── GDPval: Wholesale Trade ───────────────────────────────────────────────
    (
        "sales_manager",
        (
            "sales manager",
            "head of sales",
            "vp sales",
            "director of sales",
            "sales director",
            "regional sales manager",
            "territory manager",
        ),
    ),
    (
        "sales_representative_technical",
        (
            "technical sales",
            "solutions engineer",
            "sales engineer",
            "pre-sales engineer",
            "technical account manager",
            "sales representative technical",
        ),
    ),
    (
        "sales_representative_general",
        (
            "sales representative",
            "account executive",
            "account manager",
            "business development",
            "bdr",
            "sdr",
            "inside sales",
            "field sales",
            "sales associate",
            "sales consultant",
        ),
    ),
    (
        "sales_supervisor_non_retail",
        ("sales supervisor", "sales team lead", "non-retail sales supervisor"),
    ),
    (
        "order_clerk",
        (
            "order clerk",
            "order processor",
            "order management",
            "order entry",
            "order coordinator",
        ),
    ),
    # ── GDPval: Information ───────────────────────────────────────────────────
    (
        "editor",
        (
            "editor",
            "content editor",
            "copy editor",
            "managing editor",
            "editorial manager",
            "proofreader",
            "technical editor",
        ),
    ),
    (
        "journalist_reporter",
        (
            "journalist",
            "reporter",
            "news analyst",
            "correspondent",
            "news editor",
            "broadcast journalist",
        ),
    ),
    (
        "producer_director",
        (
            "executive producer",
            "creative director",
            "film director",
            "tv producer",
            "content producer",
            "show producer",
            "broadcast producer",
            "news producer",
        ),
    ),
    (
        "audio_video_technician",
        (
            "audio technician",
            "video technician",
            "av technician",
            "sound engineer",
            "broadcast technician",
            "media technician",
        ),
    ),
    (
        "film_video_editor",
        (
            "film editor",
            "video editor",
            "post-production",
            "editor film",
            "editor video",
            "motion graphics",
        ),
    ),
)


_NON_TOKEN_CHARS = re.compile(r"[^a-z0-9 &/]")


def _tokenise(text: str) -> list[str]:
    """Tokenise: lowercase, strip punctuation (keep & and /), split on whitespace.
    Mirrors role_resolver.py:_tokenise."""
    return [t for t in _NON_TOKEN_CHARS.sub(" ", text.lower()).split() if t]


def _keyword_matches(keyword: str, title_tokens: list[str]) -> bool:
    """Whether a keyword phrase appears as a contiguous token sequence in the
    title token list. Avoids substring false-positives (e.g. 'cto' inside
    'instructor')."""
    kw_tokens = [t for t in keyword.split() if t]
    n = len(kw_tokens)
    i = 0
    while i + n <= len(title_tokens):
        ok = True
        for j in range(n):
            if title_tokens[i + j] != kw_tokens[j]:
                ok = False
                break
        if ok:
            return True
        i += 1
    return False


def _kw_token_count(kw: str) -> int:
    return len([t for t in kw.split() if t])


def resolve_role(role_text: Optional[str]) -> str:
    """Map a free-text job title to a PRD role_key. Returns 'general' if no
    keyword matches. Score = sum of token-counts of matched keywords; longer
    keyword phrases score higher (more specific). Ties broken by list order."""
    if not role_text:
        return "general"
    tokens = _tokenise(role_text)

    best_key = "general"
    best_score = 0

    for role_key, keywords in ROLE_KEYWORDS:
        score = 0
        for kw in keywords:
            if _keyword_matches(kw, tokens):
                score += _kw_token_count(kw)
        if score > best_score:
            best_score = score
            best_key = role_key

    return best_key


class RoleResolution(TypedDict):
    roleKey: str
    score: int
    matched: list[str]


def resolve_role_with_confidence(role_text: Optional[str]) -> RoleResolution:
    """Extended version returning score and matched keywords — useful for debugging."""
    if not role_text:
        return {"roleKey": "general", "score": 0, "matched": []}
    tokens = _tokenise(role_text)

    best_key = "general"
    best_score = 0
    best_matched: list[str] = []

    for role_key, keywords in ROLE_KEYWORDS:
        matched = [kw for kw in keywords if _keyword_matches(kw, tokens)]
        score = sum(_kw_token_count(kw) for kw in matched)
        if score > best_score:
            best_score = score
            best_key = role_key
            best_matched = list(matched)

    return {"roleKey": best_key, "score": best_score, "matched": best_matched}
