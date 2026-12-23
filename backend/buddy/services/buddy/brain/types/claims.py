"""Port of server/services/alan/brain/types/claims.ts.

Brain claim graph types — pydantic models for runtime validation.

These are the canonical claim shape produced by M0 (claim_extractor) and
consumed by every downstream brain module. Stored as JSON on
`alan_profile_snapshots.claims_json`.

Naming: camelCase across the wire (LLM is prompted to emit camelCase JSON).
Diverges from the Python brain's snake_case shape — translation is owned
by the prompt strings + parser, not callers.

Usage (rule 6): `safe_parse(Claims, raw)` → `{"success", "data"|"error"}`;
`parse(Claims, raw)` → dict or raises.
"""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import StrictInt, StrictStr

from buddy.services.buddy.brain.types._zod import JsInt, ZodModel, parse, safe_parse  # noqa: F401

Importance = Literal["high", "medium", "low"]


class Identity(ZodModel):
    name: StrictStr
    currentLocation: Optional[StrictStr]
    currentRoleStatus: Optional[StrictStr]
    noticePeriod: Optional[StrictStr]


class EducationClaim(ZodModel):
    ZOD_OPTIONAL = frozenset({"notableProjects"})

    institution: StrictStr
    degree: Optional[StrictStr]
    major: Optional[StrictStr]
    startYear: Optional[JsInt]
    endYear: Optional[JsInt]
    notableProjects: Optional[StrictStr] = None
    importance: Importance


class EmploymentClaim(ZodModel):
    ZOD_OPTIONAL = frozenset(
        {"teamOrFunction", "seniorityLevel", "employmentType", "keyResponsibilities", "description"}
    )

    company: Optional[StrictStr]
    title: Optional[StrictStr]
    startDate: Optional[StrictStr]  # YYYY-MM
    endDate: Optional[StrictStr]  # YYYY-MM | "present"
    teamOrFunction: Optional[StrictStr] = None
    seniorityLevel: Optional[StrictStr] = None
    employmentType: Optional[Literal["fullTime", "contract", "partTime", "internship", "unknown"]] = None
    keyResponsibilities: Optional[StrictStr] = None
    description: Optional[StrictStr] = None
    importance: Importance


class CredentialClaim(ZodModel):
    name: StrictStr
    issuer: Optional[StrictStr]
    year: Optional[JsInt]


class SeniorityChange(ZodModel):
    """pv2.0 BC-032 — derived seniority change between consecutive employments.
    Fabricators sometimes lower titles to mask a forced exit; genuine
    candidates change roles for stated reasons. Surface every change so M1
    can probe it neutrally.
    """

    kind: Literal["TITLE_REGRESSION", "TITLE_JUMP"]
    fromCompany: Optional[StrictStr]
    fromTitle: Optional[StrictStr]
    toCompany: Optional[StrictStr]
    toTitle: Optional[StrictStr]


class Claims(ZodModel):
    """The canonical claims object. Brain modules accept and return this shape.
    Persisted on alan_profile_snapshots.claims_json.
    """

    ZOD_OPTIONAL = frozenset({"summary", "headline", "seniorityChanges"})
    ZOD_NOT_NULL = frozenset({"seniorityChanges"})

    candidateName: StrictStr
    appliedRole: StrictStr
    identity: Identity
    education: List[EducationClaim]
    employment: List[EmploymentClaim]
    credentials: List[CredentialClaim]
    timelineFlags: List[StrictStr]
    # pv2.0 BC-032 — resume summary blurb (≤600 chars after trimming).
    summary: Optional[StrictStr] = None
    # pv2.0 BC-032 — resume headline (≤200 chars after trimming).
    headline: Optional[StrictStr] = None
    # pv2.0 BC-032 — derived list of TITLE_REGRESSION / TITLE_JUMP.
    seniorityChanges: Optional[List[SeniorityChange]] = None


class TimelineIssue(ZodModel):
    """Chronology engine output, fed into M1 plan generator."""

    ZOD_OPTIONAL = frozenset({"note"})
    ZOD_NOT_NULL = frozenset({"note"})

    rule: Literal[
        "CHR-001",
        "CHR-002",
        "CHR-003",
        "CHR-004",
        "CHR-005",
        "CHR-006",
        "CHR-007",
        "CHR-008",
        "CHR-009",
        "CHR-010",  # pv2.2 BC-032 — future start_date
        "CHR-011",  # pv2.2 BC-032 — recent trailing gap (3-12 mo)
        "CHR-012",  # pv2.2 BC-032 — concurrent present employments
    ]
    severity: Literal["high", "medium", "low"]
    description: StrictStr
    note: Optional[StrictStr] = None


IdentitySchema = Identity
EducationClaimSchema = EducationClaim
EmploymentClaimSchema = EmploymentClaim
CredentialClaimSchema = CredentialClaim
SeniorityChangeSchema = SeniorityChange
ClaimsSchema = Claims
TimelineIssueSchema = TimelineIssue
