"""Shared enums for the Buddy AI Interviewer feature.

Port of server/services/alan/types/enums.ts. Mirrors the values stored in the
`buddy_*` tables (MySQL ENUM columns are stored as String(64) in the Python port,
holding the enum *value*). See supply-flow/frontend-v2/docs/buddy/technical-design.md §3.5.
"""
from __future__ import annotations

import enum


class SessionStatus(str, enum.Enum):
    CREATED = "created"
    # Brain pre-interview pipeline running: M0 (claims), chronology, M1 (plan).
    # Transitions to CONSENT_PENDING once the plan is ready (or scaffold-fallback).
    # Frontend gates "Start Interview" CTA on status != PREPARING.
    PREPARING = "preparing"
    CONSENT_PENDING = "consent_pending"
    DEVICE_CHECK = "device_check"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    ABANDONED = "abandoned"


class PlanGenerationStatus(str, enum.Enum):
    """Tracks the M1 (Sonnet) plan generation job state."""

    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


class ClaimCategory(str, enum.Enum):
    IDENTITY = "identity"
    EDUCATION = "education"
    EMPLOYMENT = "employment"
    CREDENTIAL = "credential"
    ROLE_CAPABILITY = "role_capability"


class ClaimImportance(str, enum.Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ClaimStatus(str, enum.Enum):
    VERIFIED = "verified"
    LIKELY_TRUE = "likely_true"
    UNCLEAR = "unclear"
    INCONSISTENT = "inconsistent"
    HIGH_RISK = "high_risk"


class RecommendedAction(str, enum.Enum):
    PROCEED_TO_NEXT_STAGE = "proceed_to_next_stage"
    RECRUITER_REVIEW = "recruiter_review"
    MANUAL_TRUST_REVIEW = "manual_trust_review"
    REQUEST_ADDITIONAL_DOCUMENTATION = "request_additional_documentation"
    FOLLOWUP_INTERVIEW = "followup_interview"
    FRAUD_OPS_REVIEW = "fraud_ops_review"


class EvidenceDirection(str, enum.Enum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    UNCLEAR = "unclear"
    REQUIRES_FOLLOWUP = "requires_followup"


class TrackDimension(str, enum.Enum):
    IDENTITY_CONSISTENCY = "identity_consistency"
    LIVENESS = "liveness"
    EDUCATION = "education"
    EMPLOYMENT = "employment"
    TIMELINE_CONSISTENCY = "timeline_consistency"
    ROLE_CREDIBILITY = "role_credibility"
    JOB_DESCRIPTION_SCORE = "job_description_score"
    COMMUNICATION_CLARITY = "communication_clarity"
    # Domain-expertise track (Carlos rubric). Written only for sessions whose
    # interview_type is `domain_expertise_screen`; the authenticity dimensions
    # above are never written for those, and vice versa. (In the hosted MySQL
    # schema `alan_track_scores.dimension` is an ENUM and needed an ALTER for
    # these four values; DomainScoringPipeline writes them best-effort.)
    APPLICATION_PROFICIENCY = "application_proficiency"
    WORKFLOW_EXECUTION = "workflow_execution"
    SYSTEMATIC_DECOMPOSITION = "systematic_decomposition"
    OUTPUT_AND_VERIFICATION = "output_and_verification"


class ReviewerAction(str, enum.Enum):
    APPROVE_PROCEED = "approve_proceed"
    REJECT = "reject"
    ESCALATE = "escalate"
    REQUEST_REINTERVIEW = "request_reinterview"
    REQUEST_DOCUMENTATION = "request_documentation"
    ADD_NOTE = "add_note"


class Severity(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TurnRole(str, enum.Enum):
    INTERVIEWER = "interviewer"
    CANDIDATE = "candidate"


class MediaArtifactType(str, enum.Enum):
    AUDIO_CHUNK = "audio_chunk"
    SNAPSHOT = "snapshot"
    # M5 v4 (Nov 2026) — the candidate's shared screen, captured by the
    # candidate UI every 10 s for the first two minutes after screen share
    # starts, for the Tier 4 screen-recording analysis. (Upstream the column
    # is a MySQL ENUM and needs a migration first; locally it is a string.)
    SCREEN_SNAPSHOT = "screen_snapshot"


__all__ = [
    "SessionStatus",
    "PlanGenerationStatus",
    "ClaimCategory",
    "ClaimImportance",
    "ClaimStatus",
    "RecommendedAction",
    "EvidenceDirection",
    "TrackDimension",
    "ReviewerAction",
    "Severity",
    "TurnRole",
    "MediaArtifactType",
]
