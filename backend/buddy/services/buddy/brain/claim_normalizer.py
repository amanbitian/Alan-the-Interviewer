"""Port of server/services/alan/brain/ClaimNormalizer.ts.

Normalises persisted BuddyClaim rows + BuddyProfileSnapshot.raw_profile into
the canonical brain Claims shape (buddy.services.buddy.brain.types.claims).

Two paths:
  1. Preferred: BuddyProfileSnapshot.claims_json is populated (M0 brain output
     or future ClaimExtractionService upgrade). Validated via ClaimsSchema.
  2. Fallback: build a minimal Claims dict from BuddyClaim rows. Lossy
     compared to M0 but keeps brain modules functional until the upstream
     extractor is upgraded.

Also pulls timeline issues from BuddyTimelineIssue for plan generation.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any, Optional

from pydantic import ValidationError
from sqlalchemy import select

from buddy.db import db_session
from buddy.models.buddy.buddy_claim import BuddyClaim
from buddy.models.buddy.buddy_profile_snapshot import BuddyProfileSnapshot
from buddy.models.buddy.buddy_timeline_issue import BuddyTimelineIssue
from buddy.services.buddy.brain.types._zod import safe_parse
from buddy.services.buddy.brain.types.claims import ClaimsSchema

logger = logging.getLogger("buddy.claim_normalizer")


class ClaimNormalizer:
    def load_claims(self, session: Any) -> dict[str, Any]:
        """`session` is a BuddyInterviewSession entity (uses `id`,
        `profile_snapshot_id`, `role_applied`)."""
        with db_session() as s:
            if session.profile_snapshot_id:
                snapshot = s.get(BuddyProfileSnapshot, session.profile_snapshot_id)
                # JS truthiness: any object (even `{}`) is truthy.
                if snapshot is not None and snapshot.claims_json is not None and snapshot.claims_json != "":
                    parsed = safe_parse(ClaimsSchema, snapshot.claims_json)
                    if parsed["success"]:
                        return parsed["data"]
                    err = parsed["error"]
                    issues = err.errors() if isinstance(err, ValidationError) else [str(err)]
                    logger.warning(
                        "[ClaimNormalizer] claims_json on snapshot failed schema validation; "
                        "falling back to BuddyClaim rows %s",
                        {"sessionId": session.id, "issues": issues[:3]},
                    )

            claims = list(
                s.execute(select(BuddyClaim).where(BuddyClaim.session_id == session.id)).scalars().all()
            )

            # pv2.0 BC-032 — pull raw profile summary/headline if present, since
            # fabricators write claims into those fields. We need them on the M1
            # user message so the prompt's CLAIM-GRAPH FIELDS TO READ rule fires.
            # Also retrieve rawProfile so we can recover candidate name from the
            # structured resume when no identity claim was emitted (GPT-4o's
            # extraction prompt doesn't ask for candidate_name, so it usually
            # isn't present in BuddyClaim rows — fallback otherwise renders as
            # literal "Candidate" in interview questions).
            summary: Optional[str] = None
            headline: Optional[str] = None
            raw_profile: Optional[dict[str, Any]] = None
            if session.profile_snapshot_id:
                snapshot = s.get(BuddyProfileSnapshot, session.profile_snapshot_id)
                raw_profile = snapshot.raw_profile if snapshot is not None else None
                summary = _string_field(raw_profile, "summary", "about")
                headline = _string_field(raw_profile, "headline", "tagline")
                # `.length` / `.slice` count UTF-16 code units in TS.
                if summary and _js_len(summary) > 600:
                    summary = _js_slice(summary, 0, 600) + "…"
                if headline and _js_len(headline) > 200:
                    headline = _js_slice(headline, 0, 200) + "…"

        candidate_name = _extract_candidate_name(claims) or _name_from_raw_profile(raw_profile) or "Candidate"

        employment_claims = [
            {
                "company": _string_field(c.normalized, "company_name", "company"),
                "title": _string_field(c.normalized, "title"),
                "startDate": _string_field(c.normalized, "start_date"),
                "endDate": _string_field(c.normalized, "end_date"),
                "description": _string_field(c.normalized, "description", "summary"),
                "keyResponsibilities": _string_field(c.normalized, "responsibilities", "key_responsibilities"),
                "importance": _claim_importance(c.importance),
            }
            for c in claims
            if c.category == "employment"
        ]

        return {
            "candidateName": candidate_name,
            "appliedRole": session.role_applied if session.role_applied is not None else "general",
            "identity": {
                "name": candidate_name,
                "currentLocation": None,
                "currentRoleStatus": None,
                "noticePeriod": None,
            },
            "summary": summary,
            "headline": headline,
            "seniorityChanges": _detect_seniority_changes(employment_claims),
            "education": [
                {
                    "institution": _string_field(c.normalized, "institution_name", "institution") or "Unknown",
                    "degree": _string_field(c.normalized, "degree"),
                    "major": _string_field(c.normalized, "major", "program"),
                    "startYear": _number_field(c.normalized, "start_year"),
                    "endYear": _number_field(c.normalized, "end_year"),
                    "importance": _claim_importance(c.importance),
                }
                for c in claims
                if c.category == "education"
            ],
            "employment": employment_claims,
            "credentials": [
                {
                    "name": _first_non_null(_string_field(c.normalized, "name"), c.subtype),
                    "issuer": _string_field(c.normalized, "issuer"),
                    "year": _number_field(c.normalized, "year"),
                }
                for c in claims
                if c.category == "credential"
            ],
            "timelineFlags": [],
        }

    def load_timeline_issues(self, session_id: str) -> list[dict[str, Any]]:
        with db_session() as s:
            rows = list(
                s.execute(select(BuddyTimelineIssue).where(BuddyTimelineIssue.session_id == session_id))
                .scalars()
                .all()
            )
            issues: list[dict[str, Any]] = []
            for r in rows:
                legacy_type = getattr(r, "type", None) or ""
                severity_raw = getattr(r, "severity", None)
                severity = str(severity_raw if severity_raw is not None else "medium").lower()
                description = getattr(r, "description", None)
                description = description if description is not None else ""
                rule = _map_legacy_type_to_chr_rule(legacy_type)
                if rule and severity in ("high", "medium", "low"):
                    issues.append({"rule": rule, "severity": severity, "description": description})
            return issues


def _map_legacy_type_to_chr_rule(legacy_type: str) -> Optional[str]:
    return _LEGACY_TYPE_TO_CHR_RULE.get(legacy_type)


_LEGACY_TYPE_TO_CHR_RULE: dict[str, str] = {
    "employment_overlap": "CHR-001",
    "concurrent_multi_employment": "CHR-001",
    "timeline_gap": "CHR-002",
    "sub_tenure_jumps": "CHR-003",
    "yoe_inconsistency": "CHR-004",
    "implausible_progression": "CHR-005",
    "education_employment_overlap": "CHR-006",
    # pv2.2 BC-032 — new ChronologyEngineService types
    "future_start_date": "CHR-010",
    "recent_trailing_gap": "CHR-011",
    "concurrent_present_employment": "CHR-012",
}

# pv2.0 BC-032 — derive title regression / title jump signals between
# consecutive employments. Ports `_detect_seniority_changes` from
# ai_interviewer_brain/prompt_plan_generator.py. Rank is inferred from
# substrings; absence of seniority terms = neutral (no signal).
_RE_FLAGS = re.IGNORECASE | re.ASCII
SENIORITY_RANK: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\b(chief|cxo|cto|cio|ceo|cmo|cfo|coo|founder|co-?founder)\b", _RE_FLAGS), 8),
    (re.compile(r"\b(vp|vice president)\b", _RE_FLAGS), 7),
    (re.compile(r"\b(director|head of)\b", _RE_FLAGS), 6),
    (re.compile(r"\b(principal|staff)\b", _RE_FLAGS), 5),
    (
        re.compile(
            r"\b(senior manager|sr manager|engineering manager|sr\.? director|associate director)\b",
            _RE_FLAGS,
        ),
        5,
    ),
    (re.compile(r"\b(senior|sr\.?|lead)\b", _RE_FLAGS), 4),
    (re.compile(r"\b(manager|mgr)\b", _RE_FLAGS), 4),
    (re.compile(r"\b(mid|mid[- ]level)\b", _RE_FLAGS), 3),
    (re.compile(r"\b(junior|jr\.?|associate)\b", _RE_FLAGS), 2),
    (re.compile(r"\b(intern|trainee|apprentice|graduate)\b", _RE_FLAGS), 1),
]


def _title_rank(title: Optional[str]) -> int:
    if not title:
        return 0
    for pattern, rank in SENIORITY_RANK:
        if pattern.search(title):
            return rank
    return 3  # neutral mid-level if no seniority keyword matched


def _detect_seniority_changes(employment_claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(employment_claims) < 2:
        return []
    # Order by start_date ASC so consecutive comparisons reflect career order.
    # TS uses `sa.localeCompare(sb)` (ICU collation), not code-point order.
    ordered = sorted(
        employment_claims,
        key=lambda e: _locale_compare_key(e.get("startDate") if e.get("startDate") is not None else ""),
    )
    out: list[dict[str, Any]] = []
    for i in range(1, len(ordered)):
        prev = ordered[i - 1]
        curr = ordered[i]
        prev_rank = _title_rank(prev.get("title"))
        curr_rank = _title_rank(curr.get("title"))
        if prev_rank == 0 or curr_rank == 0:
            continue
        if curr_rank < prev_rank:
            out.append(
                {
                    "kind": "TITLE_REGRESSION",
                    "fromCompany": prev.get("company"),
                    "fromTitle": prev.get("title"),
                    "toCompany": curr.get("company"),
                    "toTitle": curr.get("title"),
                }
            )
        elif curr_rank - prev_rank >= 3:
            out.append(
                {
                    "kind": "TITLE_JUMP",
                    "fromCompany": prev.get("company"),
                    "fromTitle": prev.get("title"),
                    "toCompany": curr.get("company"),
                    "toTitle": curr.get("title"),
                }
            )
    return out


# ICU root collation order of printable ASCII, as V8's `String.prototype.localeCompare`
# (default locale, no options) sorts it: punctuation/symbols < digits < letters, letters
# compared case-insensitively first ("a" < "B"), lowercase before uppercase on a tie.
_ICU_ASCII_ORDER = " _-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$0123456789abcdefghijklmnopqrstuvwxyz"
_ICU_PRIMARY = {ch: i for i, ch in enumerate(_ICU_ASCII_ORDER)}


def _locale_compare_key(s: str) -> tuple:
    """Sort key reproducing `a.localeCompare(b)` ordering: primary weights (base
    letters, case- and accent-blind), then accents (secondary), then case (tertiary).
    Exact for ASCII (dates, titles); non-ASCII is approximated via NFD decomposition."""
    primary: list[int] = []
    secondary: list[int] = []
    tertiary: list[int] = []
    for ch in unicodedata.normalize("NFD", s):
        if unicodedata.combining(ch):
            secondary.append(ord(ch))
            continue
        low = ch.lower() if len(ch.lower()) == 1 else ch
        primary.append(_ICU_PRIMARY.get(low, 1000 + ord(low)))
        secondary.append(0)
        tertiary.append(0 if ch == low else 1)
    return (primary, secondary, tertiary)


def _js_len(s: str) -> int:
    """JS `str.length` (UTF-16 code units)."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def _js_slice(s: str, start: int, end: int) -> str:
    """JS `str.slice(start, end)` on UTF-16 code units."""
    return s.encode("utf-16-le", "surrogatepass")[2 * start : 2 * end].decode("utf-16-le", "surrogatepass")


def _first_non_null(*values: Any) -> Any:
    for v in values:
        if v is not None:
            return v
    return None


def _string_field(obj: Optional[dict[str, Any]], *keys: str) -> Optional[str]:
    if not isinstance(obj, dict):
        return None
    for k in keys:
        v = obj.get(k)
        if isinstance(v, str) and len(v) > 0:
            return v
    return None


_DIGITS = re.compile(r"[0-9]+")


def _number_field(obj: Optional[dict[str, Any]], *keys: str) -> Optional[float]:
    if not isinstance(obj, dict):
        return None
    for k in keys:
        v = obj.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
        if isinstance(v, str) and _DIGITS.fullmatch(v):
            return int(v, 10)
    return None


def _claim_importance(importance: Optional[str]) -> str:
    if importance in ("high", "medium", "low"):
        return importance  # type: ignore[return-value]
    return "medium"


def _extract_candidate_name(claims: list[Any]) -> Optional[str]:
    for c in claims:
        name = _string_field(c.normalized, "candidate_name", "name", "full_name")
        if name:
            return name
    return None


def _name_from_raw_profile(raw_profile: Optional[dict[str, Any]]) -> Optional[str]:
    """Recover candidate name from the snapshot's raw_profile when no identity
    claim row carries it. Two reasons this is needed:
     1. GPT-4o's ClaimExtractionService prompt asks for employment/education/
        credentials only — it doesn't extract candidate names — so a session
        extracted via the legacy LLM path has no identity claim row.
     2. Even on the deterministic path the name is already in raw_profile;
        reading from there is the same source of truth as the normalizer.
    """
    if not raw_profile:
        return None
    parsed = raw_profile.get("parsedResume")
    parsed = parsed if parsed is not None else {}
    full = _string_field(parsed, "full_name")
    if full:
        return full
    first = _string_field(parsed, "first_name")
    last = _string_field(parsed, "last_name")
    if first or last:
        return " ".join(p for p in (first, last) if p)
    app = raw_profile.get("applicationData")
    app = app if app is not None else {}
    app_name = _string_field(app, "fullName")
    if app_name:
        return app_name
    return None
