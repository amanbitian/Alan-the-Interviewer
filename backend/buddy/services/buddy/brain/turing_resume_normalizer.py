"""Port of server/services/alan/brain/TuringResumeNormalizer.ts.

Deterministic resume → claims normalizer.

Replaces the GPT-4o `ClaimExtractionService` LLM call for sessions where
Turing's resume parser has already produced structured JSON
(`rawProfile.parsedResume`). Mirrors ai_interviewer_brain/input_schema.py
`_normalize_turing()`.

Returns (dict):
  - `claimsJson`            — camelCase Claims shape persisted to
                              `alan_profile_snapshots.claims_json`. Validated
                              against `ClaimsSchema`.
  - `llmShapeClaims`        — snake_case rows in the exact shape
                              `ClaimExtractionService.persist_claims()` expects
                              (LlmExtractedClaim). Lets us write `BuddyClaim`
                              rows from deterministic data so all downstream
                              consumers (ReportAssemblerService,
                              ContradictionService, EvidenceExtractionService,
                              etc.) keep working without code changes.
  - `llmShapeTimelineNodes` — analogous snake_case timeline-node rows for
                              `persist_timeline_nodes()`.

Returns `None` when the input doesn't carry a usable parsed resume — the
caller falls back to the existing GPT-4o extraction path.

Why this is safe vs. the GPT-4o path:
  - Same upstream source (Turing parser JSON), just no LLM round trip.
  - All employers/educations/credentials surface — GPT-4o sometimes drops
    older entries silently.
  - Bullet text (`description`) is preserved verbatim instead of being
    re-emitted by an LLM that may compress or omit it.
  - Output is deterministic — same resume produces the same plan input
    across runs.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional, TypedDict, Union

from buddy.services.buddy.brain.types._zod import safe_parse
from buddy.services.buddy.brain.types.claims import ClaimsSchema
from buddy.services.buddy.types.enums import ClaimCategory, ClaimImportance


class LlmShapeClaim(TypedDict, total=False):
    """Mirrors LlmExtractedClaim in ClaimExtractionService."""

    claim_id: str
    category: str  # ClaimCategory value
    subtype: str
    claim_text: str
    normalized: dict[str, Any]
    source_origin: str
    source_field: Optional[str]
    source_text: Optional[str]
    importance: str  # ClaimImportance value
    verification_strategy: Optional[dict[str, Any]]


class LlmShapeTimelineNode(TypedDict, total=False):
    """Mirrors LlmExtractedTimelineNode in ClaimExtractionService."""

    node_id: str
    type: str
    label: str
    start_date: str
    end_date: Optional[str]


class NormalizedResume(TypedDict):
    claimsJson: dict[str, Any]
    llmShapeClaims: list[LlmShapeClaim]
    llmShapeTimelineNodes: list[LlmShapeTimelineNode]


class TuringResumeNormalizer:
    def normalize(self, raw_profile: dict[str, Any]) -> Optional[NormalizedResume]:
        parsed_resume = _pick_object(raw_profile, "parsedResume")
        application_data = _pick_object(raw_profile, "applicationData")
        role_applied = raw_profile.get("roleApplied") if isinstance(raw_profile.get("roleApplied"), str) else None

        if parsed_resume is None:
            return None

        pr = parsed_resume
        experiences = pr.get("experiences") if isinstance(pr.get("experiences"), list) else []
        educations = pr.get("education") if isinstance(pr.get("education"), list) else []
        certifications = pr.get("certifications") if isinstance(pr.get("certifications"), list) else []

        # A resume that's just a name with zero structured entries is not enough
        # for deterministic plan generation — let GPT-4o try to pull something
        # out of the freeform fields instead.
        if len(experiences) == 0 and len(educations) == 0:
            return None

        name = (
            _non_empty(pr.get("full_name"))
            or _join_names(pr.get("first_name"), pr.get("last_name"))
            or _non_empty(application_data.get("fullName") if application_data else None)
            or "Candidate"
        )

        current_location = _join_non_empty(
            [_non_empty_or_null(pr.get(k)) for k in ("city", "state", "country_full_name")]
        )

        # Most-recent employment is index 0 by Turing parser convention. End-date
        # 'present' → still employed; anything else → between roles. Matches
        # Python _normalize_turing.
        sorted_experiences = experiences
        current_role_status: Optional[str] = None
        if len(sorted_experiences) > 0:
            most_recent = sorted_experiences[0]
            most_recent_end = _format_date(_get(most_recent, "ends_at"))
            current_role_status = "employed" if most_recent_end == "present" else "between_roles"

        # ── Employment ────────────────────────────────────────────────────────
        employment_camel: list[dict[str, Any]] = []
        employment_llm: list[LlmShapeClaim] = []
        for idx, exp in enumerate(sorted_experiences):
            start_date = _format_date(_get(exp, "starts_at"))
            end_date = _format_date(_get(exp, "ends_at"))
            employment_type = _map_employment_type(_get(exp, "employment_type"))
            seniority = _infer_seniority(_get(exp, "title"))
            importance = ClaimImportance.HIGH.value if idx == 0 else ClaimImportance.MEDIUM.value
            description = _non_empty_or_null(_get(exp, "description"))
            company = _non_empty_or_null(_get(exp, "company"))
            title = _non_empty_or_null(_get(exp, "title"))
            location = _non_empty_or_null(_get(exp, "location"))

            employment_camel.append(
                {
                    "company": company,
                    "title": title,
                    "startDate": start_date,
                    "endDate": end_date,
                    "employmentType": employment_type,
                    "seniorityLevel": seniority,
                    "description": description,
                    "keyResponsibilities": description,
                    "importance": importance,
                }
            )

            employment_llm.append(
                {
                    "claim_id": f"clm_employment_{idx + 1:02d}",
                    "category": ClaimCategory.EMPLOYMENT.value,
                    "subtype": "role",
                    "claim_text": f"{title if title is not None else 'Role'} at "
                    f"{company if company is not None else 'Unknown'} ({start_date} – {end_date})",
                    "normalized": {
                        "company_name": company,
                        "title": title,
                        "start_date": start_date,
                        "end_date": end_date,
                        "employment_type": employment_type,
                        "seniority": seniority,
                        "description": description,
                        "responsibilities": description,
                        "location": location,
                        "importance": importance,
                    },
                    "source_origin": "parsed_resume",
                    "source_field": "experiences",
                    "source_text": description,
                    "importance": importance,
                    "verification_strategy": None,
                }
            )

        # ── Education ────────────────────────────────────────────────────────
        education_camel: list[dict[str, Any]] = []
        education_llm: list[LlmShapeClaim] = []
        for idx, edu in enumerate(educations):
            institution = _non_empty(_get(edu, "school")) or "Unknown"
            degree = _non_empty_or_null(_get(edu, "degree_name"))
            major = _non_empty_or_null(_get(edu, "field_of_study"))
            start_year = _pick_year(_get(edu, "starts_at"))
            end_year = _pick_year(_get(edu, "ends_at"))

            education_camel.append(
                {
                    "institution": institution,
                    "degree": degree,
                    "major": major,
                    "startYear": start_year,
                    "endYear": end_year,
                    "importance": ClaimImportance.HIGH.value,
                }
            )

            education_llm.append(
                {
                    "claim_id": f"clm_education_{idx + 1:02d}",
                    "category": ClaimCategory.EDUCATION.value,
                    "subtype": "degree",
                    "claim_text": f"{degree if degree is not None else 'Degree'}"
                    f"{f' in {major}' if major else ''} at {institution}",
                    "normalized": {
                        "institution_name": institution,
                        "degree": degree,
                        "major": major,
                        "start_year": start_year,
                        "end_year": end_year,
                        "importance": ClaimImportance.HIGH.value,
                    },
                    "source_origin": "parsed_resume",
                    "source_field": "education",
                    "source_text": None,
                    "importance": ClaimImportance.HIGH.value,
                    "verification_strategy": None,
                }
            )

        # ── Credentials ──────────────────────────────────────────────────────
        credential_camel: list[dict[str, Any]] = []
        credential_llm: list[LlmShapeClaim] = []
        for idx, cert in enumerate(certifications):
            cert_name = _non_empty(_get(cert, "name")) or "Unknown"
            issuer = _non_empty_or_null(_get(cert, "authority"))
            if issuer is None:
                issuer = _non_empty_or_null(_get(cert, "display_source"))
            year = _pick_year(_get(cert, "starts_at"))

            credential_camel.append({"name": cert_name, "issuer": issuer, "year": year})

            credential_llm.append(
                {
                    "claim_id": f"clm_credential_{idx + 1:02d}",
                    "category": ClaimCategory.CREDENTIAL.value,
                    "subtype": "certification",
                    "claim_text": cert_name + (f" ({issuer})" if issuer else ""),
                    "normalized": {"name": cert_name, "issuer": issuer, "year": year},
                    "source_origin": "parsed_resume",
                    "source_field": "certifications",
                    "source_text": None,
                    "importance": ClaimImportance.MEDIUM.value,
                    "verification_strategy": None,
                }
            )

        # ── Timeline nodes (employment + education only; gaps/overlaps are
        #    computed downstream by ChronologyEngineService from these). ──────
        timeline_nodes: list[LlmShapeTimelineNode] = []
        node_idx = 0
        for exp in sorted_experiences:
            start_date = _format_date(_get(exp, "starts_at"))
            end_date = _format_date(_get(exp, "ends_at"))
            if not start_date or start_date == "present":
                continue
            label = (
                f"{_non_empty(_get(exp, 'title')) or 'Role'} at "
                f"{_non_empty(_get(exp, 'company')) or 'Unknown'}"
            )
            node_idx += 1
            timeline_nodes.append(
                {
                    "node_id": f"node_employment_{node_idx:02d}",
                    "type": "employment",
                    "label": label,
                    "start_date": start_date,
                    "end_date": end_date,
                }
            )
        node_idx = 0
        for edu in educations:
            start_year = _pick_year(_get(edu, "starts_at"))
            end_year = _pick_year(_get(edu, "ends_at"))
            if start_year is None:
                continue
            start_date = f"{_js_num_str(start_year).rjust(4, '0')}-01"
            end_date = f"{_js_num_str(end_year).rjust(4, '0')}-12" if end_year is not None else None
            label = (
                f"{_non_empty(_get(edu, 'degree_name')) or 'Degree'} at "
                f"{_non_empty(_get(edu, 'school')) or 'Unknown'}"
            )
            node_idx += 1
            timeline_nodes.append(
                {
                    "node_id": f"node_education_{node_idx:02d}",
                    "type": "education",
                    "label": label,
                    "start_date": start_date,
                    "end_date": end_date,
                }
            )

        summary = _truncate(_non_empty_or_null(pr.get("summary")), 600)
        if summary is None:
            summary = _truncate(
                _non_empty_or_null(application_data.get("summary") if application_data else None), 600
            )
        headline = _truncate(_non_empty_or_null(pr.get("headline")), 200)

        claims_json: dict[str, Any] = {
            "candidateName": name,
            "appliedRole": role_applied if role_applied is not None else "general",
            "identity": {
                "name": name,
                "currentLocation": current_location,
                "currentRoleStatus": current_role_status,
                "noticePeriod": None,
            },
            "education": education_camel,
            "employment": employment_camel,
            "credentials": credential_camel,
            "timelineFlags": [],
            "summary": summary,
            "headline": headline,
            "seniorityChanges": [],
        }

        parsed_result = safe_parse(ClaimsSchema, claims_json)
        if not parsed_result["success"]:
            # Don't blow up here — caller treats None as "fall back to GPT-4o".
            return None
        parsed = parsed_result["data"]

        return {
            "claimsJson": parsed,
            "llmShapeClaims": [*employment_llm, *education_llm, *credential_llm],
            "llmShapeTimelineNodes": timeline_nodes,
        }


# ─── helpers ────────────────────────────────────────────────────────────────


def _get(obj: Any, key: str) -> Any:
    """`obj.key` on a parser entry that is normally an object (absent → None)."""
    return obj.get(key) if isinstance(obj, dict) else None


def _pick_object(obj: Optional[dict[str, Any]], key: str) -> Optional[dict[str, Any]]:
    if not obj:
        return None
    v = obj.get(key)
    # JS: `v && typeof v === 'object' && !Array.isArray(v)` — an empty object is truthy.
    if isinstance(v, dict):
        return v
    return None


def _non_empty(v: Any) -> Optional[str]:
    if not isinstance(v, str):
        return None
    t = _js_trim(v)
    return t if len(t) > 0 else None


def _non_empty_or_null(v: Any) -> Optional[str]:
    return _non_empty(v)


def _join_names(first: Any, last: Any) -> Optional[str]:
    parts = [p for p in (_non_empty(first), _non_empty(last)) if isinstance(p, str)]
    return " ".join(parts) if len(parts) > 0 else None


def _join_non_empty(parts: list[Optional[str]]) -> Optional[str]:
    kept = [p for p in parts if isinstance(p, str)]
    return ", ".join(kept) if len(kept) > 0 else None


# JS whitespace + line terminators (what `parseInt` / `String.prototype.trim` skip).
_JS_WS = "\t\n\x0b\x0c\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_JS_PARSE_INT = re.compile(rf"^[{_JS_WS}]*([+-]?[0-9]+)")


_JS_TRIM_CHARS = "\t\n\x0b\x0c\r \xa0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B)) + "\u2028\u2029\u202f\u205f\u3000\ufeff"


def _js_trim(s: str) -> str:
    """JS `String.prototype.trim` (Python's `strip()` also eats \x1c-\x1f/\x85 and keeps \ufeff)."""
    return s.strip(_JS_TRIM_CHARS)


def _js_to_string(v: Any) -> str:
    """JS `String(v)` for the values a parser can emit."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return _js_num_str(v)
    return str(v)


def _js_number(v: Any) -> float:
    """`typeof v === 'number' ? v : parseInt(String(v), 10)` (NaN on failure)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        # JS has one number type: a parsed `2019.0` IS 2019 (prints "2019", passes
        # `z.number().int()`), so integral floats collapse to int.
        if isinstance(v, float) and v.is_integer():
            return int(v)
        return v
    m = _JS_PARSE_INT.match(_js_to_string(v))
    return int(m.group(1)) if m else math.nan


def _is_finite(n: Union[int, float]) -> bool:
    return isinstance(n, int) or math.isfinite(n)


def _js_num_str(n: Union[int, float]) -> str:
    """JS `String(number)`: integral floats print without `.0`."""
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    return str(n)


def _format_date(d: Any) -> str:
    """Turing parser uses `{ year, month, day? }`. Returns `YYYY-MM`, or just
    `YYYY` when month is missing, or `'present'` when the object is absent.
    Mirrors Python `_format_date`."""
    if not d or not isinstance(d, (dict, list)):
        return "present"
    obj = d if isinstance(d, dict) else {}
    year = _js_number(obj.get("year"))
    month = _js_number(obj.get("month"))
    if _is_finite(year) and _is_finite(month):
        return f"{_js_num_str(year).rjust(4, '0')}-{_js_num_str(month).rjust(2, '0')}"
    if _is_finite(year):
        return _js_num_str(year)
    return "present"


def _pick_year(d: Any) -> Optional[Union[int, float]]:
    if not d or not isinstance(d, (dict, list)):
        return None
    obj = d if isinstance(d, dict) else {}
    year = _js_number(obj.get("year"))
    return year if _is_finite(year) else None


def _map_employment_type(raw: Any) -> str:
    """Maps free-text Turing employment_type → ClaimsSchema enum."""
    if not raw:
        return "fullTime"
    t = _js_trim(raw.lower())
    if "full" in t:
        return "fullTime"
    if "contract" in t:
        return "contract"
    if "part" in t:
        return "partTime"
    if "intern" in t:
        return "internship"
    return "unknown"


def _infer_seniority(title: Any) -> str:
    """Ports Python `_infer_seniority`. Returns enum value used by Python brain."""
    if not title:
        return "mid"
    t = title.lower()
    if re.search(r"\b(intern|internship|trainee)\b", t, re.ASCII):
        return "intern"
    if re.search(r"\b(junior|jr\.?)\b", t, re.ASCII):
        return "junior"
    if re.search(r"\b(vp|vice president)\b", t, re.ASCII):
        return "vp"
    if re.search(r"\bdirector\b", t, re.ASCII):
        return "director"
    if re.search(r"\b(manager|head of|head,)\b", t, re.ASCII):
        return "manager"
    if re.search(r"\b(lead|principal|staff|senior|sr\.?)\b", t, re.ASCII):
        return "senior"
    return "mid"


def _js_len(s: str) -> int:
    """JS `str.length` — UTF-16 code units (an astral char such as an emoji counts 2)."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def _js_slice(s: str, start: int, end: int) -> str:
    """JS `str.slice(start, end)` on UTF-16 code units (may split a surrogate pair,
    leaving a lone surrogate exactly as V8 does)."""
    b = s.encode("utf-16-le", "surrogatepass")
    return b[2 * start : 2 * end].decode("utf-16-le", "surrogatepass")


def _truncate(s: Optional[str], max_len: int) -> Optional[str]:
    if not s:
        return None
    return f"{_js_slice(s, 0, max_len)}…" if _js_len(s) > max_len else s
