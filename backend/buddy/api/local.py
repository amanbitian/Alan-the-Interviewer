"""Local-only endpoints — replace what the hosted platform / admin tooling
provided (login, candidate profiles, Buddy challenges, assignments, health).

Data lands in the same platform tables the ported Buddy services read
(`user_list_v4`, `developer_detail`, `dv2_challenge`, `dv2_challenge_type`,
`dv2_track_challenge`, `dv2_challenge_submit`, `ms2_job`, `ms2_job_details`),
so the Buddy flows run exactly as they do against the hosted platform.

Conventions:
* A candidate's free-text resume (typed or extracted from an uploaded PDF) is
  stored in `developer_detail.parsed_resume_data` (JSON string) under
  `resume_text`, next to `full_name` / `summary` / `country_full_name`, merged
  with any structured `parsedResumeData` (the supply-flow parser shape —
  `experiences`, `education`, ... — which enables Buddy's deterministic claim
  path). Without structured entries Buddy's LLM claim extraction reads the text.
* A challenge's job (`ms2_job` + `ms2_job_details`, used for the job title /
  `embed_job_description`) uses `ms2_job.id == challenge_id`. Assignments stamp
  `dv2_challenge_submit.job_id` with it when the job row exists.
* A challenge is usable by Buddy when its `challenge_type_id` is the
  `ALAN_INTERVIEW` type (assertBuddyInterviewTrack); `alan_configuration`
  (`{"embed_job_description": bool, "domain_interview": {"domain", "application"}}`)
  drives the job-description embed and the domain track (DomainTrackResolver).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import io
import json
import logging
import os
import re
import time
from datetime import datetime
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Body, Depends, File, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buddy.api.auth import generate_token, get_current_user, require_admin
from buddy.api.common import RateLimiterMemory, require_user_id, respond_raw, to_jsonable, too_many_requests
from buddy.api.document_text import extract_document_text, read_document_upload
from buddy.config import get_properties
from buddy.db import db_session
from buddy.errors import BadRequestError, ForbiddenError, NotFoundError, UnauthorizedError
from buddy.security import sign_media_url, verify_password
from buddy.old_names import current_media_url
from buddy.models.platform import (
    ChallengeTypeKey,
    DeveloperDetail,
    Dv2Challenge,
    Dv2ChallengeSubmit,
    Dv2ChallengeType,
    Dv2TrackChallenge,
    Ms2Job,
    Ms2JobDetails,
    UserListV4,
)

logger = logging.getLogger("buddy.api.local")

router = APIRouter(prefix="/api/local", tags=["Local"])

# System prompts the general track cannot run without (health "missingKeys").
CORE_SYSTEM_PROMPT_KEYS = ["m1_plan", "m4_evaluator_fast", "m5_scorer", "m5_scorer_summary"]


# ── request bodies ───────────────────────────────────────────────────────────
class _Body(BaseModel):
    model_config = ConfigDict(extra="ignore")


class LocalLoginBody(_Body):
    userId: Optional[int] = Field(default=None, gt=0)
    email: Optional[str] = None
    admin: Optional[bool] = None
    # Required when auth is enabled (B6): checked against alan_local_credentials.
    password: Optional[str] = None


class LocalCandidateBody(_Body):
    email: Optional[str] = None
    fullName: Optional[str] = None
    resumeText: Optional[str] = None
    linkedinUrl: Optional[str] = None
    githubUrl: Optional[str] = None
    summary: Optional[str] = None
    yearsOfExperience: Optional[int] = None
    country: Optional[str] = None
    parsedResumeData: Optional[dict[str, Any]] = None


class LocalChallengeBody(_Body):
    challengeName: Optional[str] = None
    challengeDescription: Optional[str] = None
    # Minutes (dv2_challenge.challenge_duration).
    challengeDuration: Optional[int] = Field(default=None, ge=0)
    alanConfiguration: Optional[dict[str, Any]] = None
    jobTitle: Optional[str] = None
    jobDescription: Optional[str] = None
    active: Optional[bool] = None


class LocalQuestionReviewBody(_Body):
    """The role form as it stands, saved or not."""
    alanConfiguration: dict[str, Any]
    jobDescription: Optional[str] = None
    # True starts writing whatever is missing; false only asks how far it is.
    start: bool = False


class LocalDifficultyBody(_Body):
    """Per-candidate difficulty (difficulty_layers.py). Omitted or null = use
    the challenge's setting."""
    overall: Optional[str] = None
    interview: Optional[str] = None
    coding: Optional[str] = None
    # Coding topics (CODING_TOPICS ids) for this candidate; empty = the challenge's.
    codingTopics: Optional[list[str]] = None
    # "on" | "off" — the coding round for this candidate; null = the challenge's.
    codingRound: Optional[str] = None
    # Interview length in minutes (15-120); null = the challenge's.
    durationMinutes: Optional[int] = None


class LocalAssignmentBody(_Body):
    userId: int = Field(gt=0)
    challengeId: int = Field(gt=0)
    difficulty: Optional[LocalDifficultyBody] = None


# ── candidates ───────────────────────────────────────────────────────────────
def _load_parsed(dev: Optional[DeveloperDetail]) -> dict[str, Any]:
    if dev is None or not dev.parsed_resume_data:
        return {}
    try:
        decoded = json.loads(dev.parsed_resume_data)
        return decoded if isinstance(decoded, dict) else {"resume_text": dev.parsed_resume_data}
    except (TypeError, ValueError):
        # Legacy plain text in the column.
        return {"resume_text": dev.parsed_resume_data}


def avatar_url(avatar: Optional[str]) -> Optional[str]:
    """Browser URL for `developer_detail.avatar`. As on the hosted platform the
    column holds a bare file name that lives under `avatar/` (here: under
    `media_dir/avatar/`); a value that is already a URL or a media path passes
    through. Mirrors how the Tier 4 face check resolves the same column."""
    value = (avatar or "").strip()
    if not value:
        return None
    if re.match(r"^(https?:)?//", value):
        return value
    # Buddy Tech (B6): media URLs handed to the browser are HMAC-signed.
    value = current_media_url(value)
    if value.startswith("/api/buddy/media/"):
        return sign_media_url(value)
    return sign_media_url(f"/api/buddy/media/{value if '/' in value else 'avatar/' + value}")


def candidate_view(user: UserListV4, dev: Optional[DeveloperDetail]) -> dict[str, Any]:
    parsed = _load_parsed(dev)
    return {
        "userId": user.id,
        "email": user.email,
        "fullName": user.full_name,
        "resumeText": parsed.get("resume_text"),
        "resumeUrl": sign_media_url(dev.resume) if dev else None,
        "linkedinUrl": dev.linkedin_url if dev else None,
        "githubUrl": dev.github_url if dev else None,
        "summary": dev.summary if dev else None,
        "yearsOfExperience": dev.years_of_experience if dev else None,
        "country": (dev.country if dev is not None and dev.country else None) or parsed.get("country_full_name"),
        "avatarUrl": avatar_url(dev.avatar if dev else None),
        "parsedResumeData": parsed or None,
    }


def _get_dev(s: Session, user_id: int) -> Optional[DeveloperDetail]:
    return s.scalars(select(DeveloperDetail).where(DeveloperDetail.user_id == user_id).limit(1)).first()


def upsert_candidate(s: Session, data: dict[str, Any], user_id: Optional[int] = None) -> dict[str, Any]:
    """Create (user_id None) or partially update a candidate from a dict using
    the API keys (`email`, `fullName`, `resumeText`, ...)."""
    if user_id is None:
        email = (data.get("email") or "").strip()
        if not email:
            raise BadRequestError("email is required")
        existing = s.scalars(select(UserListV4).where(UserListV4.email == email).limit(1)).first()
        if existing is not None:
            raise BadRequestError(f"A candidate with email {email} already exists (userId={existing.id})")
        user = UserListV4(email=email, full_name=data.get("fullName"))
        s.add(user)
        s.flush()
    else:
        user = s.get(UserListV4, user_id)
        if user is None:
            raise NotFoundError(f"Candidate {user_id} not found")
        if data.get("email"):
            user.email = data["email"].strip()
        if "fullName" in data:
            user.full_name = data["fullName"]

    dev = _get_dev(s, user.id)
    if dev is None:
        dev = DeveloperDetail(user_id=user.id)
        s.add(dev)
    for key, column in (
        ("linkedinUrl", "linkedin_url"),
        ("githubUrl", "github_url"),
        ("summary", "summary"),
        ("yearsOfExperience", "years_of_experience"),
        ("resumeUrl", "resume"),
    ):
        if key in data:
            setattr(dev, column, data[key])

    parsed = _load_parsed(dev)
    if data.get("parsedResumeData") is not None:
        # Structured resume replaces the previous structure but keeps the text.
        text = parsed.get("resume_text")
        parsed = dict(data["parsedResumeData"])
        if text and "resume_text" not in parsed:
            parsed["resume_text"] = text
    if "resumeText" in data:
        if data["resumeText"]:
            parsed["resume_text"] = data["resumeText"]
        else:
            parsed.pop("resume_text", None)
    if "country" in data:
        # The profile country lives in two places, as on the hosted platform:
        # `developer_detail.country` (what M5 v4 Location v2 compares with the
        # country the candidate SAYS they are in) and the parsed résumé's
        # `country_full_name` (what the tiered location signals read).
        dev.country = data["country"] or None
        if data["country"]:
            parsed["country_full_name"] = data["country"]
        else:
            parsed.pop("country_full_name", None)
    if user.full_name:
        parsed["full_name"] = parsed.get("full_name") or user.full_name
    if dev.summary and not parsed.get("summary"):
        parsed["summary"] = dev.summary
    dev.parsed_resume_data = json.dumps(parsed) if parsed else None
    s.flush()
    return candidate_view(user, dev)


def _bearer_admin(request: Request) -> bool:
    """True when the request already carries a valid admin token."""
    try:
        from buddy.api.auth import _extract_token, decode_token

        token = _extract_token(request)
        return bool(token) and bool(decode_token(token).get("admin"))
    except Exception:  # noqa: BLE001
        return False


# Password guesses allowed per device and minute.
_login_limiter = RateLimiterMemory(points=10, duration_seconds=60)


def _password_login(body: "LocalLoginBody") -> dict[str, Any]:
    """Auth enabled (B6): email + password against alan_local_credentials; the
    admin flag comes from the credential row, never from the request."""
    from buddy.models.buddy import BuddyLocalCredential

    if not body.email or not body.password:
        raise UnauthorizedError("Email and password are required")
    with db_session() as s:
        user = s.scalars(select(UserListV4).where(UserListV4.email == body.email.strip()).limit(1)).first()
        cred = s.get(BuddyLocalCredential, user.id) if user is not None else None
        if user is None or cred is None or not verify_password(body.password, cred.password_hash):
            raise UnauthorizedError("Invalid email or password")
        user_id, admin = user.id, bool(cred.is_admin)
    return {"token": generate_token(user_id, admin=admin), "userId": user_id, "admin": admin}


@router.post("/login")
def local_login(request: Request, body: Optional[LocalLoginBody] = Body(None)):
    """Issues a JWT for a local user (creates the user if the email is new).

    With auth enabled (`BUDDY_AUTH_DISABLED=false`) the open login is closed:
    either `email` + `password` must match a credential row (created by
    `scripts/create_admin.py`), or the caller already holds an admin token
    (an admin may mint tokens for other users, e.g. to open a candidate view).
    """
    body = body or LocalLoginBody()
    if not get_properties().auth_disabled:
        if body.password is not None or not _bearer_admin(request):
            if body.password and not _login_limiter.consume(request.client.host if request.client else "?"):
                return too_many_requests()
            return respond_raw(_password_login(body))
    with db_session() as s:
        user: Optional[UserListV4] = None
        if body.userId is not None:
            user = s.get(UserListV4, body.userId)
            if user is None:
                user = UserListV4(id=body.userId, email=body.email or f"user{body.userId}@local.test")
                s.add(user)
                s.flush()
        elif body.email:
            email = body.email.strip()
            user = s.scalars(select(UserListV4).where(UserListV4.email == email).limit(1)).first()
            if user is None:
                user = UserListV4(email=email)
                s.add(user)
                s.flush()
        else:
            user = s.get(UserListV4, 1)
            if user is None:
                user = UserListV4(id=1, email="candidate@local.test")
                s.add(user)
                s.flush()
        user_id = user.id
    # Auth disabled: admin unless asked otherwise (local default). Auth enabled
    # (an admin minting a token for someone): non-admin unless asked.
    admin = bool(body.admin) if body.admin is not None else get_properties().auth_disabled
    return respond_raw({"token": generate_token(user_id, admin=admin), "userId": user_id, "admin": admin})


@router.get("/candidates")
def list_candidates(user: dict = Depends(require_admin)):
    with db_session() as s:
        users = list(s.scalars(select(UserListV4).order_by(UserListV4.id.asc())))
        devs = {d.user_id: d for d in s.scalars(select(DeveloperDetail))}
        data = [candidate_view(u, devs.get(u.id)) for u in users]
    return respond_raw(data)


@router.post("/candidates")
def create_candidate(body: LocalCandidateBody = Body(...), user: dict = Depends(require_admin)):
    with db_session() as s:
        data = upsert_candidate(s, body.model_dump(exclude_unset=True))
    return respond_raw(data)


class DeleteCandidateBody(_Body):
    # The candidate's full name (or "#<id>" when they have none), typed to confirm.
    confirm: str = Field(min_length=1, max_length=120)


@router.post("/candidates/{userId}/delete")
def delete_candidate_data(userId: int, body: DeleteCandidateBody = Body(...), user: dict = Depends(require_admin)):
    """Local addition: permanently delete a candidate and everything Buddy holds
    about them (buddy/privacy.py). The body must repeat their name."""
    from buddy.privacy import delete_candidate

    with db_session() as s:
        row = s.get(UserListV4, userId)
        if row is None:
            raise NotFoundError(f"Candidate {userId} not found")
        expected = (row.full_name or "").strip() or f"#{userId}"
    if body.confirm.strip().casefold() != expected.casefold():
        raise BadRequestError("Type the candidate's name exactly to confirm the deletion")
    return respond_raw(delete_candidate(userId, actor_user_id=user.get("userId")))


class RedeemInviteBody(_Body):
    token: str = Field(min_length=10, max_length=200)


@router.post("/assignments/{trackChallengeId}/invite")
def create_assignment_invite(trackChallengeId: int, user: dict = Depends(require_admin)):
    """Local addition: a fresh invite link for this assignment (buddy/invites.py).
    The link is shown once; only its hash is stored."""
    from buddy.invites import create_invite

    from buddy.services.buddy import invite_preparation

    invite = create_invite(trackChallengeId, created_by=user.get("userId"))
    return respond_raw({**invite, "preparation": invite_preparation.request(trackChallengeId)})


@router.delete("/assignments/{trackChallengeId}/invite")
def revoke_assignment_invite(trackChallengeId: int, user: dict = Depends(require_admin)):
    from buddy.invites import revoke_invites

    return respond_raw({"revoked": revoke_invites(trackChallengeId)})


@router.post("/invite/redeem")
def redeem_invite(body: RedeemInviteBody = Body(...)):
    """Public: a candidate opening their invite link gets a candidate-only token."""
    from buddy.invites import redeem

    return respond_raw(redeem(body.token))


@router.get("/privacy")
def privacy_view(user: dict = Depends(require_admin)):
    """Retention periods in force and the latest deletions."""
    from buddy.privacy import backup_note, deletion_log, settings

    return respond_raw({"retention": settings(), "deletions": deletion_log(), "backupNote": backup_note()})


@router.get("/sessions/{sessionId}/report_versions")
def report_versions(sessionId: str, user: dict = Depends(require_admin)):
    """Local addition: the reports this session had before its latest rescoring."""
    from buddy.assessment.history import list_versions

    return respond_raw(list_versions(sessionId))


@router.get("/candidates/{userId}")
def get_candidate(userId: int, user: dict = Depends(get_current_user)):
    _require_self_or_admin(user, userId)
    with db_session() as s:
        u = s.get(UserListV4, userId)
        if u is None:
            raise NotFoundError(f"Candidate {userId} not found")
        data = candidate_view(u, _get_dev(s, userId))
    return respond_raw(data)


@router.put("/candidates/{userId}")
def update_candidate(userId: int, body: LocalCandidateBody = Body(...), user: dict = Depends(get_current_user)):
    _require_self_or_admin(user, userId)
    with db_session() as s:
        data = upsert_candidate(s, body.model_dump(exclude_unset=True), user_id=userId)
    return respond_raw(data)


def extract_resume_text(filename: str, content_type: Optional[str], content: bytes) -> str:
    """PDF / .docx / text → plain text (see `buddy.api.document_text`)."""
    return extract_document_text(filename, content_type, content)


@router.post("/candidates/{userId}/resume")
def upload_candidate_resume(userId: int, file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    """Multipart `file` (pdf / docx / txt / md, at most 10 MB): extracts the text
    into the candidate's resume fields and keeps the original under
    `media_dir/resumes/<userId>/`."""
    _require_self_or_admin(user, userId)
    filename, content, text = read_document_upload(file, "resume")

    rel = f"resumes/{userId}/{filename}"
    target = get_properties().media_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)

    with db_session() as s:
        data = upsert_candidate(s, {"resumeText": text, "resumeUrl": f"/api/buddy/media/{rel}"}, user_id=userId)
    return respond_raw(data)


@router.post("/documents/extract_text")
def extract_uploaded_document_text(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    """Multipart `file` (pdf / docx / txt / md, at most 10 MB) → its text. Nothing
    is stored: the Challenges form puts the text into the job description box,
    where it can be read and edited before the challenge is saved."""
    filename, _content, text = read_document_upload(file, "job description")
    return respond_raw({"filename": filename, "text": text, "chars": len(text)})


AVATAR_EXTENSION_BY_MIME = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_AVATAR_BYTES = 5 * 1024 * 1024


@router.post("/candidates/{userId}/avatar")
def upload_candidate_avatar(userId: int, file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    """Multipart `file` (jpeg / png / webp, ≤ 5 MB): the candidate's profile
    picture. Stored under `media_dir/avatar/` with its bare file name in
    `developer_detail.avatar`, as the hosted platform stores it — the reference
    image the Tier 4 face check compares the interview webcam frame with.
    (Local replacement for the platform's profile-photo upload.)"""
    _require_self_or_admin(user, userId)
    content = file.file.read()
    if not content:
        raise BadRequestError("profile picture file is empty")
    if len(content) > MAX_AVATAR_BYTES:
        raise BadRequestError("profile picture exceeds the 5 MB limit")
    mime = (file.content_type or "").lower().split(";")[0].strip()
    extension = AVATAR_EXTENSION_BY_MIME.get(mime)
    if extension is None:
        match = re.search(r"\.(jpe?g|png|webp)$", os.path.basename(file.filename or ""), re.I)
        extension = {"jpeg": "jpg"}.get(match.group(1).lower(), match.group(1).lower()) if match else None
    if extension is None:
        raise BadRequestError("Only JPEG, PNG and WebP profile pictures are supported")

    with db_session() as s:
        target_user = s.get(UserListV4, userId)
        if target_user is None:
            raise NotFoundError(f"Candidate {userId} not found")
        name = f"{userId}-{int(time.time() * 1000)}.{extension}"
        target = get_properties().media_dir / "avatar" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        dev = _get_dev(s, userId)
        if dev is None:
            dev = DeveloperDetail(user_id=userId)
            s.add(dev)
        dev.avatar = name
        s.flush()
        data = candidate_view(target_user, dev)
    return respond_raw(data)


# ── challenges ───────────────────────────────────────────────────────────────
def ensure_buddy_challenge_type(s: Session) -> int:
    row = s.scalars(
        select(Dv2ChallengeType).where(Dv2ChallengeType.type_key == ChallengeTypeKey.BUDDY_INTERVIEW.value).limit(1)
    ).first()
    if row is None:
        # SMALLINT PK: SQLite only auto-increments INTEGER PKs, so assign it.
        next_id = int(s.scalar(select(func.max(Dv2ChallengeType.challenge_type_id))) or 0) + 1
        row = Dv2ChallengeType(
            challenge_type_id=next_id,
            type_name="Buddy Interview",
            type_key=ChallengeTypeKey.BUDDY_INTERVIEW.value,
        )
        s.add(row)
        s.flush()
    return int(row.challenge_type_id)


def challenge_view(s: Session, c: Dv2Challenge) -> dict[str, Any]:
    job = s.get(Ms2Job, c.challenge_id)
    details = (
        s.scalars(select(Ms2JobDetails).where(Ms2JobDetails.job_id == job.id).limit(1)).first() if job else None
    )
    return {
        "challengeId": c.challenge_id,
        "challengeName": c.challenge_name,
        "challengeDescription": c.challenge_description,
        "challengeDuration": c.challenge_duration,
        "active": bool(c.active),
        "alanConfiguration": c.alan_configuration,
        "jobId": job.id if job else None,
        "jobTitle": job.public_title if job else None,
        "jobDescription": details.summarised_public_description if details else None,
    }


def _upsert_job(s: Session, job_id: int, title: Optional[str], description: Optional[str], data: dict) -> None:
    if "jobTitle" not in data and "jobDescription" not in data:
        return
    job = s.get(Ms2Job, job_id)
    if job is None:
        job = Ms2Job(id=job_id)
        s.add(job)
    if "jobTitle" in data:
        job.public_title = title
    if "jobDescription" in data:
        details = s.scalars(select(Ms2JobDetails).where(Ms2JobDetails.job_id == job_id).limit(1)).first()
        if details is None:
            details = Ms2JobDetails(id=job_id, job_id=job_id)
            s.add(details)
        details.summarised_public_description = description
    s.flush()
    # Assignments made before this challenge had a job row carry no job id, so
    # their sessions would plan without the job description (and "auto"
    # difficulty would fall back to its default). Link them now.
    for submit in s.scalars(
        select(Dv2ChallengeSubmit).where(Dv2ChallengeSubmit.challenge_id == job_id, Dv2ChallengeSubmit.job_id.is_(None))
    ):
        submit.job_id = job_id
    s.flush()


def upsert_challenge(s: Session, data: dict[str, Any], challenge_id: Optional[int] = None) -> dict[str, Any]:
    type_id = ensure_buddy_challenge_type(s)
    if challenge_id is None:
        name = (data.get("challengeName") or "").strip()
        if not name:
            raise BadRequestError("challengeName is required")
        config = data.get("alanConfiguration")
        if config is None:
            config = {"embed_job_description": bool(data.get("jobDescription"))}
        c = Dv2Challenge(
            challenge_type_id=type_id,
            challenge_name=name,
            challenge_description=data.get("challengeDescription"),
            challenge_duration=data.get("challengeDuration") if data.get("challengeDuration") is not None else 25,
            challenge_version_id=1,
            active=0 if data.get("active") is False else 1,
            total_problems=1,
            total_cases=0,
            alan_configuration=config,
        )
        s.add(c)
        s.flush()
        c.challenge_stable_id = str(c.challenge_id)
    else:
        c = s.get(Dv2Challenge, challenge_id)
        if c is None:
            raise NotFoundError(f"Challenge {challenge_id} not found")
        # Keep the challenge usable by Buddy (assertBuddyInterviewTrack).
        c.challenge_type_id = type_id
        if data.get("challengeName"):
            c.challenge_name = data["challengeName"].strip()
        if "challengeDescription" in data:
            c.challenge_description = data["challengeDescription"]
        if data.get("challengeDuration") is not None:
            c.challenge_duration = data["challengeDuration"]
        if "alanConfiguration" in data:
            c.alan_configuration = data["alanConfiguration"]
        if data.get("active") is not None:
            c.active = 1 if data["active"] else 0
    s.flush()
    _upsert_job(s, c.challenge_id, data.get("jobTitle"), data.get("jobDescription"), data)
    return challenge_view(s, c)


@router.get("/challenges")
def list_challenges(user: dict = Depends(get_current_user)):
    with db_session() as s:
        type_id = ensure_buddy_challenge_type(s)
        rows = list(
            s.scalars(
                select(Dv2Challenge)
                .where(Dv2Challenge.challenge_type_id == type_id)
                .order_by(Dv2Challenge.challenge_id.asc())
            )
        )
        if not user.get("admin"):
            # A candidate sees only the challenges assigned to them, without the
            # interview configuration (a question bank is not for their eyes).
            mine = set(s.scalars(select(Dv2TrackChallenge.challenge_id)
                                 .where(Dv2TrackChallenge.user_id == require_user_id(user))))
            rows = [c for c in rows if c.challenge_id in mine]
        data = [challenge_view(s, c) for c in rows]
        if not user.get("admin"):
            data = [{**d, "alanConfiguration": None} for d in data]
    return respond_raw(data)


@router.post("/challenges")
def create_challenge(body: LocalChallengeBody = Body(...), user: dict = Depends(require_admin)):
    with db_session() as s:
        data = upsert_challenge(s, body.model_dump(exclude_unset=True))
    _invalidate_prompt_store()
    _warm_auto_question_bank((data or {}).get("challengeId") if isinstance(data, dict) else None)
    return respond_raw(data)


@router.put("/challenges/{challengeId}")
def update_challenge(challengeId: int, body: LocalChallengeBody = Body(...), user: dict = Depends(require_admin)):
    with db_session() as s:
        data = upsert_challenge(s, body.model_dump(exclude_unset=True), challenge_id=challengeId)
    _invalidate_prompt_store()
    _warm_auto_question_bank(challengeId)
    return respond_raw(data)


@router.post("/question_review")
def question_review(body: LocalQuestionReviewBody = Body(...), user: dict = Depends(require_admin)):
    """The questions of a role with their expected points and follow-ups, for
    the role form. Admin only. Poll it: writing them takes a minute or two."""
    from buddy.services.buddy.brain import question_review as review

    return respond_raw(review.review(body.alanConfiguration, body.jobDescription, start=body.start))


def _warm_auto_question_bank(challenge_id: Any) -> None:
    """Local addition (improved mode): when the challenge is saved, write the
    job's question bank (`question_bank: "auto"`) and the follow-ups for its
    questions (also for a recruiter's own list) in the background, so the first
    candidate does not wait for them (both are cached)."""
    def work() -> None:
        try:
            from buddy.config import get_properties
            from buddy.services.buddy.brain.plan_generator import PlanGenerator

            if not get_properties().improved:
                return
            with db_session() as s:
                tc_config = s.get(Dv2Challenge, challenge_id)
                cfg = getattr(tc_config, "alan_configuration", None) if tc_config is not None else None
                details = s.scalars(select(Ms2JobDetails.summarised_public_description)
                                    .where(Ms2JobDetails.job_id == challenge_id).limit(1)).first()
            if isinstance(cfg, str):
                import json as _json

                cfg = _json.loads(cfg)
            domain = (cfg or {}).get("domain_interview") if isinstance(cfg, dict) else None
            if not (isinstance(cfg, dict) and isinstance(domain, dict)):
                return
            from buddy.services.buddy.brain import bank_probes, what_if
            from buddy.services.buddy.brain.question_bank import question_bank

            planner, label = PlanGenerator(), f"challenge-{challenge_id}"
            bank = question_bank(cfg)
            if cfg.get("question_bank") == "auto" and isinstance(details, str) and details.strip():
                bank = planner._auto_question_bank({"jobDescription": details.strip(), "claims": {}}, domain, cfg, label)
            if bank and bank_probes.enabled():
                what_if.prepare_role(planner.brain, [q["question"] for q in bank], cfg, domain.get("domain") or "", label)
        except Exception:  # noqa: BLE001 - the interview writes it on demand instead
            logger.warning("[local] auto question bank warm-up skipped", exc_info=True)

    import threading

    threading.Thread(target=work, daemon=True).start()


def _invalidate_prompt_store() -> None:
    """alan_configuration is cached by PromptStore; drop it after an edit."""
    try:
        from buddy.container import Container
        from buddy.services.buddy.brain.prompt_store import PromptStore

        Container.get(PromptStore).invalidate()
    except Exception:  # noqa: BLE001
        logger.debug("[local] PromptStore invalidate skipped", exc_info=True)


def _require_self_or_admin(user: dict, user_id: int) -> None:
    """Local fix: a candidate may only read or change their own record."""
    if user.get("admin"):
        return
    if require_user_id(user) != user_id:
        raise ForbiddenError("You can only access your own candidate record")


# ── assignments ──────────────────────────────────────────────────────────────
def assignment_view(
    tc: Dv2TrackChallenge, submit: Optional[Dv2ChallengeSubmit], s: Optional[Session] = None
) -> dict[str, Any]:
    view = {
        "trackChallengeId": tc.track_challenge_id,
        "submitId": tc.submit_id,
        "challengeId": tc.challenge_id,
        "userId": tc.user_id,
        "jobId": submit.job_id if submit else None,
        "solutionSubmitted": bool(tc.solution_submitted),
        "submitTime": to_jsonable(submit.submit_time) if submit else None,
    }
    if s is not None:
        view.update(_difficulty_view(s, tc))
        # Local addition: the latest invite link's state (buddy/invites.py).
        from buddy.invites import _view as _invite_view
        from buddy.models.buddy.buddy_invite import BuddyInvite

        inv = s.scalars(select(BuddyInvite).where(BuddyInvite.track_challenge_id == tc.track_challenge_id)
                        .order_by(BuddyInvite.created_at.desc()).limit(1)).first()
        view["invite"] = _invite_view(inv, utc_now()) if inv is not None else None
    return view


def _difficulty_view(s: Session, tc: Dv2TrackChallenge) -> dict[str, Any]:
    """The candidate's own difficulty settings and what the interview will use."""
    from buddy.models.buddy.buddy_assignment_difficulty import BuddyAssignmentDifficulty
    from buddy.services.buddy import difficulty_layers

    from buddy.services.buddy import coding_round
    from buddy.tech.constants import normalize_coding_topics

    from buddy.services.buddy import assignment_options

    row = s.get(BuddyAssignmentDifficulty, tc.track_challenge_id)
    layers = {layer: (getattr(row, layer) if row else None) for layer in difficulty_layers.LAYERS}
    candidate_topics = list((row.coding_topics if row else None) or [])
    options = {"codingRound": row.coding_round if row else None, "durationMinutes": row.duration_minutes if row else None}
    challenge = s.get(Dv2Challenge, tc.challenge_id)
    config = (challenge.alan_configuration if challenge else None) or {}
    job_text = difficulty_layers.job_text_for_challenge(s, tc.challenge_id)
    config = assignment_options.apply_assignment_options(config, options, job_text,
                                                         challenge.challenge_duration if challenge else None)
    if isinstance(config, dict) and coding_round.settings(config):
        config = coding_round.apply_coding_round(config, job_text, challenge.challenge_duration if challenge else None)
    resolved = difficulty_layers.resolve_layers(config, layers, job_text)
    tech = config.get("technical_interview") if isinstance(config, dict) else None
    summary = assignment_options.effective_summary(config)
    has_coding = summary["hasCodingRound"]
    return {
        "difficulty": {**layers, "codingTopics": candidate_topics, **options},
        "effectiveDifficulty": {
            "interview": resolved["interview"]["value"],
            "interviewSource": resolved["interview"]["source"],
            # A role without a coding round has no coding level to use.
            "coding": resolved["coding"]["value"] if has_coding else None,
            "codingSource": resolved["coding"]["source"] if has_coding else None,
            "hasCodingRound": has_coding,
            # The topics the coding problems come from ([] = standard choice).
            "codingTopics": (candidate_topics or normalize_coding_topics(tech.get("coding_topics"))) if has_coding else [],
            "codingTopicsSource": ("candidate" if candidate_topics else "challenge") if has_coding else None,
            # Local addition: coding round on/off and the interview length this candidate gets.
            "codingRoundSource": "candidate" if options["codingRound"] else "challenge",
            "durationMinutes": summary["minutes"] or (challenge.challenge_duration if challenge else None),
            "durationSource": "candidate" if options["durationMinutes"] else "challenge",
        },
    }


def create_assignment(s: Session, user_id: int, challenge_id: int) -> dict[str, Any]:
    if s.get(UserListV4, user_id) is None:
        raise NotFoundError(f"Candidate {user_id} not found")
    challenge = s.get(Dv2Challenge, challenge_id)
    if challenge is None:
        raise NotFoundError(f"Challenge {challenge_id} not found")
    job = s.get(Ms2Job, challenge_id)
    submit = Dv2ChallengeSubmit(
        user_id=user_id,
        challenge_id=challenge_id,
        job_id=job.id if job else None,
        challenge_duration=challenge.challenge_duration or 0,
    )
    s.add(submit)
    s.flush()
    tc = Dv2TrackChallenge(
        user_id=user_id,
        challenge_id=challenge_id,
        submit_id=submit.submit_id,
        current_step=1,
        solution_submitted=0,
        bypass=0,
    )
    s.add(tc)
    s.flush()
    return assignment_view(tc, submit, s)


@router.post("/assignments")
def post_assignment(body: LocalAssignmentBody = Body(...), user: dict = Depends(require_admin)):
    from buddy.services.buddy import difficulty_layers

    with db_session() as s:
        data = create_assignment(s, body.userId, body.challengeId)
        if body.difficulty is not None:
            difficulty_layers.set_assignment_layers(s, data["trackChallengeId"], body.difficulty.model_dump())
            s.flush()
            tc = s.get(Dv2TrackChallenge, data["trackChallengeId"])
            data.update(_difficulty_view(s, tc))
    return respond_raw(data)


@router.get("/coding-topics")
def get_coding_topics(user: dict = Depends(require_admin)):
    """The coding topics a team can choose, with how many approved coding
    problems the bank has for each, by difficulty (1-5)."""
    from sqlalchemy import select as _select

    from buddy.tech.constants import CODING_TOPICS, problem_coding_topics
    from buddy.tech.models import TechProblem
    from buddy.tech.problem_bank import seed_problem_bank

    seed_problem_bank()
    counts = {k: {} for k in CODING_TOPICS}
    with db_session() as s:
        for row in s.scalars(_select(TechProblem).where(TechProblem.status == "approved", TechProblem.kind == "coding")):
            if (row.extra or {}).get("blueprintOnly"):
                continue
            for topic in problem_coding_topics(row.topics):
                counts[topic][str(row.difficulty)] = counts[topic].get(str(row.difficulty), 0) + 1
    return respond_raw([{"id": k, "label": v["label"], "problems": sum(counts[k].values()), "byDifficulty": counts[k]}
                        for k, v in CODING_TOPICS.items()])


@router.put("/assignments/{trackChallengeId}/difficulty")
def put_assignment_difficulty(
    trackChallengeId: int, body: LocalDifficultyBody = Body(...), user: dict = Depends(require_admin)
):
    """Set one candidate's overall / interview / coding difficulty. It is read
    when the interview plan is made, so set it before the candidate starts."""
    from buddy.services.buddy import difficulty_layers

    with db_session() as s:
        tc = s.get(Dv2TrackChallenge, trackChallengeId)
        if tc is None:
            raise NotFoundError(f"Assignment {trackChallengeId} not found")
        difficulty_layers.set_assignment_layers(s, trackChallengeId, body.model_dump())
        s.flush()
        data = _difficulty_view(s, tc)
    return respond_raw(data)


@router.get("/assignments")
def list_assignments(userId: Optional[int] = Query(default=None), user: dict = Depends(get_current_user)):
    if not user.get("admin"):
        userId = require_user_id(user)  # a candidate sees only their own assignments
    with db_session() as s:
        stmt = select(Dv2TrackChallenge).order_by(Dv2TrackChallenge.track_challenge_id.desc())
        if userId is not None:
            stmt = stmt.where(Dv2TrackChallenge.user_id == userId)
        rows = list(s.scalars(stmt))
        submits = {
            sub.submit_id: sub
            for sub in s.scalars(
                select(Dv2ChallengeSubmit).where(Dv2ChallengeSubmit.submit_id.in_([r.submit_id for r in rows] or [-1]))
            )
        }
        data = [assignment_view(r, submits.get(r.submit_id), s) for r in rows]
    return respond_raw(data)


# ── health ───────────────────────────────────────────────────────────────────
def probe_llm(timeout: float = 3.0) -> dict[str, Any]:
    props = get_properties()
    if props.llm.runtime == "amd_dual_gpu":
        from buddy.amd_runtime import probe_amd

        return probe_amd(props.llm, timeout)
    base_url = props.llm.base_url.rstrip("/")
    out: dict[str, Any] = {
        "baseUrl": base_url,
        "reachable": False,
        "models": [],
        "defaultModel": props.llm.default_model,
        "fastModel": props.llm.fast_model,
        "error": None,
    }
    headers = {"Authorization": f"Bearer {props.llm.api_key}"} if props.llm.api_key else {}
    try:
        resp = httpx.get(f"{base_url}/models", headers=headers, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
        out["reachable"] = True
        out["models"] = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict) and m.get("id")]
    except Exception as err:  # noqa: BLE001
        out["error"] = str(err)
    if not out["models"]:
        # Ollama's native listing (base URL without the /v1 suffix).
        root = re.sub(r"/v1/?$", "", base_url)
        try:
            resp = httpx.get(f"{root}/api/tags", timeout=timeout)
            resp.raise_for_status()
            out["reachable"] = True
            out["models"] = [m.get("name") for m in resp.json().get("models", []) if m.get("name")]
            out["error"] = None
        except Exception:  # noqa: BLE001
            pass
    if out["reachable"]:
        names = set(out["models"])
        out["defaultModelAvailable"] = props.llm.default_model in names
        out["fastModelAvailable"] = props.llm.fast_model in names
    return out


def _whisper_available() -> bool:
    try:
        from buddy.services.buddy.speech_to_text_service import SpeechToTextService

        return bool(SpeechToTextService.is_whisper_installed())
    except Exception:  # noqa: BLE001
        try:
            import faster_whisper  # noqa: F401

            return True
        except Exception:  # noqa: BLE001
            return False


def _effective_stt_provider() -> str:
    try:
        from buddy.services.buddy.speech_to_text_service import SpeechToTextService

        return SpeechToTextService.effective_provider()
    except Exception:  # noqa: BLE001
        configured = (get_properties().speech.stt_provider or "").lower()
        return "whisper" if configured in ("whisper", "auto") and _whisper_available() else "client"


def _jobs_summary() -> dict[str, Any]:
    try:
        from buddy.models.buddy import BuddyLocalJob
        from buddy.queues import workers_running

        with db_session() as s:
            rows = s.execute(select(BuddyLocalJob.status, func.count()).group_by(BuddyLocalJob.status)).all()
        return {"workers": workers_running(), "byStatus": {status: int(n) for status, n in rows}}
    except Exception as err:  # noqa: BLE001
        return {"error": str(err)}


def expected_prompt_keys() -> list[str]:
    keys = list(CORE_SYSTEM_PROMPT_KEYS)
    try:
        from scripts.seed import load_default_prompts

        for p in load_default_prompts():
            # Prompts with a `requires:` (the Tier 4 vision checks) are optional
            # switches, not required keys — see `fraud_stack_status`.
            if p["category"] == "system_prompt" and p["prompt_key"] not in keys and not p.get("requires"):
                keys.append(p["prompt_key"])
    except Exception:  # noqa: BLE001
        pass
    return keys


def fraud_stack_status(active_keys: list[str]) -> dict[str, Any]:
    """Which M5 v4 fraud-stack layers are switched on for a standard-track
    session with no challenge-specific prompt rows, and what each still needs."""
    import shutil

    from buddy.services.buddy.brain.tier4.face.face_verify_config import is_face_verify_configured

    props = get_properties()
    vision_model = props.llm.vision_model
    face_cfg = props.face_verify.as_dict()
    rd = props.reality_defender.as_dict()
    try:
        face_models = bool(is_face_verify_configured(face_cfg))
    except Exception:  # noqa: BLE001
        face_models = False
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import PIL  # noqa: F401

        face_runtime = True
    except Exception:  # noqa: BLE001
        face_runtime = False
    return {
        "tieredScoring": "m5_scorer_lightweight" in active_keys,
        "locationV2": "m5_location_extractor" in active_keys,
        "scorecard": "m5_scorer_summary" in active_keys,
        "visionModel": vision_model,
        "faceVerification": "m5_tier4_face" in active_keys,
        "backgroundAnalysis": "m5_tier4_curtain" in active_keys,
        "screenRecordingAnalysis": "m5_tier4_video" in active_keys,
        "faceModels": {
            "directory": str(props.face_verify.models_dir),
            "present": face_models,
            "runtimeInstalled": face_runtime,
        },
        "voiceAnalysis": {
            "apiKeyConfigured": bool(rd.get("apiKey")),
            "enabled": bool(rd.get("apiKey")) and rd.get("enabled") is not False,
            "ffmpegAvailable": shutil.which("ffmpeg") is not None,
        },
    }


def _stt_status() -> dict[str, Any]:
    """`provider` is the effective one ("whisper" | "client"); `configuredProvider`
    is BUDDY_STT_PROVIDER ("auto" | "whisper" | "client"). Also says whether the
    Whisper model is loaded, so "is recognition local and ready" is one glance."""
    try:
        from buddy.container import Container
        from buddy.services.buddy.speech_to_text_service import SpeechToTextService

        return Container.get(SpeechToTextService).status()
    except Exception:  # noqa: BLE001
        return {
            "provider": "client",
            "configuredProvider": get_properties().speech.stt_provider,
            "whisperAvailable": _whisper_available(),
        }


@router.get("/_pid")
def local_pid():
    """Which process serves this port (start-up uses it to avoid running job
    workers in a process that lost the port; see main.py)."""
    import os as _os

    return respond_raw({"pid": _os.getpid()})


@router.get("/health")
def local_health():
    from buddy.assessment.readiness import admission, guard_status
    from buddy.models.buddy import BuddyBrainPrompt
    from buddy.tech.sandbox import Sandbox

    props = get_properties()
    with db_session() as s:
        active = sorted(
            set(
                s.scalars(
                    select(BuddyBrainPrompt.prompt_key).where(
                        BuddyBrainPrompt.category == "system_prompt", BuddyBrainPrompt.is_active == 1
                    )
                )
            )
        )
        counts = {
            "candidates": int(s.scalar(select(func.count()).select_from(UserListV4)) or 0),
            "challenges": int(s.scalar(select(func.count()).select_from(Dv2Challenge)) or 0),
            "assignments": int(s.scalar(select(func.count()).select_from(Dv2TrackChallenge)) or 0),
        }
    missing = [k for k in expected_prompt_keys() if k not in active]
    return respond_raw(
        {
            "llm": probe_llm(),
            "stt": _stt_status(),
            "tts": {"provider": props.speech.tts_provider},
            "codeRunner": Sandbox().readiness(),
            "prompts": {"activeKeys": active, "missingKeys": missing},
            "fraudStack": fraud_stack_status(active),
            "counts": counts,
            "jobs": _jobs_summary(),
            "authDisabled": props.auth_disabled,
            "allowRemote": props.allow_remote,
            "fidelityMode": props.fidelity_mode,
            "offline": guard_status(),
            "admission": {k: v for k, v in admission().items() if k != "models"},
            "time": to_jsonable(utc_now()),
        }
    )


# ── per-reply audio timing ───────────────────────────────────────────────────
@router.get("/sessions/{sessionId}/audio_timing")
def session_audio_timing_view(sessionId: str, user: dict = Depends(require_admin)):
    """Where the silence before each of Buddy's replies went (end-of-speech wait,
    speech recognition, model, voice start). Read by the session review page."""
    from buddy.services.buddy.local_turn_timing_service import session_audio_timing

    return respond_raw({**session_audio_timing(sessionId), "stt": _stt_status()})


@router.get("/sessions/{sessionId}/technical_problems")
def session_technical_problems_view(sessionId: str, user: dict = Depends(require_admin)):
    """Microphone and voice failures during the interview, for the reviewer."""
    from buddy.services.buddy.technical_problems import session_problems

    return respond_raw(session_problems(sessionId))


@router.get("/sessions/{sessionId}/transcript_check")
def session_transcript_check_view(sessionId: str, user: dict = Depends(require_admin)):
    """The answers a second listen understood differently. The first call starts it."""
    from buddy.services.buddy.transcript_check import session_check

    return respond_raw(session_check(sessionId))


# ── jobs ─────────────────────────────────────────────────────────────────────
@router.get("/jobs")
def local_jobs(user: dict = Depends(require_admin)):
    """Durable job rows (`alan_local_jobs`, roadmap B3), most recent first."""
    from buddy.queues import job_history

    return respond_raw(
        [
            {
                "id": j.id,
                "queue": j.queue,
                "jobId": j.job_id,
                "name": j.processor,
                "sessionId": j.subject_id,
                "status": j.status,
                "attempts": j.max_attempts,  # BullMQ naming: the configured maximum
                "maxAttempts": j.max_attempts,
                "attemptsMade": j.attempts_made,
                "error": j.error,
                "createdAt": to_jsonable(j.created_at),
                "enqueuedAt": to_jsonable(j.created_at),
                "startedAt": to_jsonable(j.started_at),
                "nextRunAt": to_jsonable(j.next_run_at),
                "finishedAt": to_jsonable(j.finished_at),
            }
            for j in job_history()
        ]
    )
