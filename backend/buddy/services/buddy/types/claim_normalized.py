"""Port of server/services/alan/types/claim-normalized.ts.

Strongly-typed `normalized` JSON shapes for each claim category.
See supply-flow/frontend-v2/docs/buddy/technical-design.md §4.3a.
Documentation-only TypedDicts (rule 5) — the values are plain dicts.
"""
from __future__ import annotations

from typing import List, Literal, Optional, TypedDict, Union


class EmploymentNormalized(TypedDict, total=False):
    company_name: str
    title: str
    start_date: str
    end_date: Optional[str]
    location: Optional[str]
    employment_type: Literal["full_time", "part_time", "contract", "internship"]
    team: Optional[str]
    seniority: Optional[str]


class EducationNormalized(TypedDict, total=False):
    institution: str
    degree: str
    major: str
    graduation_year: int
    honors: Optional[str]
    project_thesis: Optional[str]


class IdentityNormalized(TypedDict, total=False):
    legal_name: str
    current_location: str
    timezone: str
    work_authorization: Optional[str]
    notice_period: Optional[str]
    current_employment_status: Literal["employed", "unemployed", "freelancing", "student"]


class CredentialNormalized(TypedDict, total=False):
    credential_type: Literal["certification", "license", "award"]
    name: str
    issuer: str
    year: Optional[int]


class RoleCapabilityNormalized(TypedDict, total=False):
    profession: str
    years_experience: float
    tools: List[str]
    domain: Optional[str]
    leadership: bool


ClaimNormalized = Union[
    EmploymentNormalized,
    EducationNormalized,
    IdentityNormalized,
    CredentialNormalized,
    RoleCapabilityNormalized,
]
