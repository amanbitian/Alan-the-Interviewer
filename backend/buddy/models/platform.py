"""Platform (non-Buddy) tables that Buddy code reads or writes.

Ported from server/domain/entities/*.ts — ONLY the primary keys and the columns
the Buddy services touch (server/services/alan, server/services/alan_interview,
server/services/admin/AlanMonitoringService, server/services/admin/AlanAiPromptService),
keeping the hosted class / table / column names. In the hosted build these
tables are owned by the wider Vetting Engine; locally `create_all` makes a
minimal version of each so the Buddy flows can run standalone.
"""
from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Optional, TypedDict

from sqlalchemy import JSON, DateTime, Integer, SmallInteger, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import LongText, utcnow


# ── Enums the ported columns rely on (server/domain/enums/*.ts) ─────────────
class ChallengeTypeKey(str, enum.Enum):
    AUTOMATED_PRACTICAL_TEST = "AUTOMATED_PRACTICAL_TEST"
    MULTIPLE_CHOICE_QUESTIONS = "MULTIPLE_CHOICE_QUESTIONS"
    AUTOMATED_CODING_CHALLENGE = "AUTOMATED_CODING_CHALLENGE"
    BUDDY_INTERVIEW = "ALAN_INTERVIEW"
    VIDEO_QnA = "VIDEO_QnA"
    TWA = "TWA"
    RLHF = "RLHF"
    AI_BASED_VETTING = "AI_BASED_VETTING"


class ChallengeProctoringType(str, enum.Enum):
    NONE = "NONE"
    SCREEN = "SCREEN"
    FULL = "FULL"


class ChallengePassScoreType(str, enum.Enum):
    PERCENTAGE = "PERCENTAGE"
    SCORE = "SCORE"


class VideoRecordingStatus(str, enum.Enum):
    INITIATED = "INITIATED"
    RECORDING_STARTED = "RECORDING_STARTED"
    RECORDING_STOPPED = "RECORDING_STOPPED"
    UPLOADED = "UPLOADED"
    FAILED = "FAILED"
    PAUSED = "PAUSED"


class VideoRecordingType(str, enum.Enum):
    ACC = "ACC"
    APT = "APT"
    MCQ = "MCQ"
    VIDEO_QnA = "VIDEO_QnA"
    TWA = "TWA"
    RLHF = "RLHF"
    ABV = "ABV"
    BUDDY_INTERVIEW = "ALAN_INTERVIEW"


# ── dv2_challenge.alan_configuration JSON shape ─────────────────────────────
class BuddyDomainInterviewConfig(TypedDict, total=False):
    """Domain-expertise interview config. When present with a non-empty `domain`
    AND `application`, the challenge is a candidate for Buddy's domain track
    (M1/M4/M5 swap to the `*_domain` prompt keys). Both strings are required —
    M1 domain writes its whole script around the pair. Presence alone does NOT
    switch the track: the challenge must ALSO have all three domain prompts
    active in `alan_brain_prompts` (see services/buddy/DomainTrackResolver)."""

    domain: str  # e.g. "Business Intelligence engineering"
    application: str  # e.g. "Apache Superset"
    # Optional per-challenge override of the M5 domain hiring policy. Unset keys
    # fall back to DEFAULT_DOMAIN_HIRING_POLICY. Hand-set only — re-saving the
    # challenge from the admin editor rewrites alan_configuration and clears it.
    hiring_policy: dict[str, Any]


class BuddyConfiguration(TypedDict, total=False):
    """Per-challenge Buddy config stored in `dv2_challenge.alan_configuration`.
    NULL when no Buddy config has been set for the challenge."""

    embed_job_description: bool
    domain_interview: BuddyDomainInterviewConfig


# ── Entities ────────────────────────────────────────────────────────────────
class UserListV4(Base):
    __tablename__ = "user_list_v4"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(50), nullable=False)
    full_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)


class AdminUserV4(Base):
    __tablename__ = "admin_user_v4"

    # Only the PK is touched by Buddy (reviewer / policy creator relations).
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)


class DeveloperDetail(Base):
    __tablename__ = "developer_detail"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    resume: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    years_of_experience: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    linkedin_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    github_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Populated by supply-flow's resume-parser pipeline. Stored as a JSON
    # *string* in a TEXT column (callers json.loads it).
    parsed_resume_data: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Profile country, as the hosted platform writes it (M5 v4 Location v2 reads
    # both): `country` is the legacy free-text column holding full names such
    # as "India"; `country_id` → `tpm_countries` is the reference the
    # onboarding flow maintains. See DeveloperDetailRepository.
    country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    country_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Profile picture (object path / URL). The Tier 4 face check compares it
    # with a webcam frame from the interview; null → NO_REFERENCE.
    avatar: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class TpmCountries(Base):
    """`tpm_countries` — the platform's country reference table. Only the
    columns `DeveloperDetailRepository.getProfileCountryByUserId` joins on."""

    __tablename__ = "tpm_countries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # ISO-3166 alpha-2.
    code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class Dv2ChallengeType(Base):
    __tablename__ = "dv2_challenge_type"

    challenge_type_id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    type_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # ChallengeTypeKey value.
    type_key: Mapped[str] = mapped_column(String(255), nullable=False)


class Dv2Challenge(Base):
    __tablename__ = "dv2_challenge"

    challenge_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    challenge_type_id: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    challenge_name: Mapped[str] = mapped_column(String(255), nullable=False)
    challenge_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    challenge_duration: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=0, server_default="0"
    )
    challenge_version_id: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    active: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1, server_default="1")
    total_problems: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_cases: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    icon: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    use_problem_duration: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=0, server_default="0"
    )
    no_of_random_problems: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    challenge_stable_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    use_waiting_room: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # ChallengeProctoringType value.
    proctoring_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default=ChallengeProctoringType.NONE.value
    )
    is_vetsmith_cloned_flow_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # BuddyConfiguration shape, e.g. {"embed_job_description": true}.
    alan_configuration: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    challenge_type: Mapped[Optional["Dv2ChallengeType"]] = relationship(
        primaryjoin="foreign(Dv2Challenge.challenge_type_id) == Dv2ChallengeType.challenge_type_id",
        lazy="select",
        viewonly=True,
    )


class Dv2ChallengePassScore(Base):
    """Joined by Dv2ChallengeRepository.getActiveChallengeData (admin Buddy
    challenge list)."""

    __tablename__ = "dv2_challenge_pass_score"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    challenge_id: Mapped[int] = mapped_column(Integer, nullable=False)
    pass_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # total of correct answers to pass
    pass_problems: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # ChallengePassScoreType value.
    pass_criteria_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=ChallengePassScoreType.SCORE.value,
        server_default=ChallengePassScoreType.SCORE.value,
    )


class Dv2TrackChallenge(Base):
    __tablename__ = "dv2_track_challenge"

    track_challenge_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    challenge_id: Mapped[int] = mapped_column(Integer, nullable=False)
    submit_id: Mapped[int] = mapped_column(Integer, nullable=False)
    current_step: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=1, server_default="1"
    )
    randomized_problems: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    # tinyint(1); TS types it boolean.
    solution_submitted: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=0, server_default="0"
    )
    bypass: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=0, server_default="0")


class Dv2ChallengeSubmit(Base):
    __tablename__ = "dv2_challenge_submit"

    submit_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    challenge_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # ms2_job.id — stamped by Buddy SessionService.createSession when provided.
    job_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Challenge duration in minutes.
    challenge_duration: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=0, server_default="0"
    )
    submit_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Dv2TrackChallengeSession(Base):
    __tablename__ = "dv2_track_challenge_session"

    track_session_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    track_challenge_id: Mapped[int] = mapped_column(Integer, nullable=False)
    problem_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    start_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    stop_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Ms2Job(Base):
    """There is no plain `title` column — only `public_title`."""

    __tablename__ = "ms2_job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    public_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class Ms2JobDetails(Base):
    __tablename__ = "ms2_job_details"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # FK to ms2_job.id (UNIQUE) — the join key from Dv2ChallengeSubmit.job_id.
    job_id: Mapped[int] = mapped_column(Integer, nullable=False)
    summarised_public_description: Mapped[Optional[str]] = mapped_column(LongText, nullable=True)


class VideoRecording(Base):
    """Buddy's interview recording row is keyed by
    `type = ALAN_INTERVIEW` + `reference = track_challenge_id`."""

    __tablename__ = "vetting_video_recording"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(String(255), nullable=False)
    recording_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    recording_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Duration of the video in seconds.
    video_length: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # VideoRecordingStatus value.
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    # VideoRecordingType value.
    type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    reference: Mapped[int] = mapped_column(Integer, nullable=False)
    created_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, server_default=func.current_timestamp()
    )


__all__ = [
    "TpmCountries",
    "BuddyConfiguration",
    "BuddyDomainInterviewConfig",
    "ChallengePassScoreType",
    "ChallengeProctoringType",
    "ChallengeTypeKey",
    "VideoRecordingStatus",
    "VideoRecordingType",
    "AdminUserV4",
    "DeveloperDetail",
    "Dv2Challenge",
    "Dv2ChallengePassScore",
    "Dv2ChallengeSubmit",
    "Dv2ChallengeType",
    "Dv2TrackChallenge",
    "Dv2TrackChallengeSession",
    "Ms2Job",
    "Ms2JobDetails",
    "UserListV4",
    "VideoRecording",
]
