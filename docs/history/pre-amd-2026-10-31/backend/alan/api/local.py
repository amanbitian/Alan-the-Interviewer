"""Local-only endpoints — replace what the hosted platform / admin tooling
provided (login, candidate profiles, Alan challenges, assignments, health).

Data lands in the same platform tables the ported Alan services read
(`user_list_v4`, `developer_detail`, `dv2_challenge`, `dv2_challenge_type`,
`dv2_track_challenge`, `dv2_challenge_submit`, `ms2_job`, `ms2_job_details`),
so the Alan flows run exactly as they do against the hosted platform.

Conventions:
* A candidate's free-text resume (typed or extracted from an uploaded PDF) is
  stored in `developer_detail.parsed_resume_data` (JSON string) under
  `resume_text`, next to `full_name` / `summary` / `country_full_name`, merged
  with any structured `parsedResumeData` (the supply-flow parser shape —
  `experiences`, `education`, ... — which enables Alan's deterministic claim
  path). Without structured entries Alan's LLM claim extraction reads the text.
* A challenge's job (`ms2_job` + `ms2_job_details`, used for the job title /
  `embed_job_description`) uses `ms2_job.id == challenge_id`. Assignments stamp
  `dv2_challenge_submit.job_id` with it when the job row exists.
* A challenge is usable by Alan when its `challenge_type_id` is the
  `ALAN_INTERVIEW` type (assertAlanInterviewTrack); `alan_configuration`
  (`{"embed_job_description": bool, "domain_interview": {"domain", "application"}}`)
  drives the job-description embed and the domain track (DomainTrackResolver).
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Body, Depends, File, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from alan.api.auth import generate_token, get_current_user, require_admin
from alan.api.common import respond_raw, to_jsonable
from alan.config import get_properties
from alan.db import db_session
from alan.errors import BadRequestError, NotFoundError, UnauthorizedError
from alan.security import sign_media_url, verify_password
from alan.models.platform import (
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

logger = logging.getLogger("alan.api.local")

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


class LocalAssignmentBody(_Body):
    userId: int = Field(gt=0)
    challengeId: int = Field(gt=0)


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
        "country": parsed.get("country_full_name"),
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
        from alan.api.auth import _extract_token, decode_token

        token = _extract_token(request)
        return bool(token) and bool(decode_token(token).get("admin"))
    except Exception:  # noqa: BLE001
        return False


def _password_login(body: "LocalLoginBody") -> dict[str, Any]:
    """Auth enabled (B6): email + password against alan_local_credentials; the
    admin flag comes from the credential row, never from the request."""
    from alan.models.alan import AlanLocalCredential

    if not body.email or not body.password:
        raise UnauthorizedError("Email and password are required")
    with db_session() as s:
        user = s.scalars(select(UserListV4).where(UserListV4.email == body.email.strip()).limit(1)).first()
        cred = s.get(AlanLocalCredential, user.id) if user is not None else None
        if user is None or cred is None or not verify_password(body.password, cred.password_hash):
            raise UnauthorizedError("Invalid email or password")
        user_id, admin = user.id, bool(cred.is_admin)
    return {"token": generate_token(user_id, admin=admin), "userId": user_id, "admin": admin}


@router.post("/login")
def local_login(request: Request, body: Optional[LocalLoginBody] = Body(None)):
    """Issues a JWT for a local user (creates the user if the email is new).

    With auth enabled (`ALAN_AUTH_DISABLED=false`) the open login is closed:
    either `email` + `password` must match a credential row (created by
    `scripts/create_admin.py`), or the caller already holds an admin token
    (an admin may mint tokens for other users, e.g. to open a candidate view).
    """
    body = body or LocalLoginBody()
    if not get_properties().auth_disabled:
        if body.password is not None or not _bearer_admin(request):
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
def list_candidates(user: dict = Depends(get_current_user)):
    with db_session() as s:
        users = list(s.scalars(select(UserListV4).order_by(UserListV4.id.asc())))
        devs = {d.user_id: d for d in s.scalars(select(DeveloperDetail))}
        data = [candidate_view(u, devs.get(u.id)) for u in users]
    return respond_raw(data)


@router.post("/candidates")
def create_candidate(body: LocalCandidateBody = Body(...), user: dict = Depends(get_current_user)):
    with db_session() as s:
        data = upsert_candidate(s, body.model_dump(exclude_unset=True))
    return respond_raw(data)


@router.get("/candidates/{userId}")
def get_candidate(userId: int, user: dict = Depends(get_current_user)):
    with db_session() as s:
        u = s.get(UserListV4, userId)
        if u is None:
            raise NotFoundError(f"Candidate {userId} not found")
        data = candidate_view(u, _get_dev(s, userId))
    return respond_raw(data)


@router.put("/candidates/{userId}")
def update_candidate(userId: int, body: LocalCandidateBody = Body(...), user: dict = Depends(get_current_user)):
    with db_session() as s:
        data = upsert_candidate(s, body.model_dump(exclude_unset=True), user_id=userId)
    return respond_raw(data)


def extract_resume_text(filename: str, content_type: Optional[str], content: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith(".pdf") or (content_type or "").lower() == "application/pdf" or content[:5] == b"%PDF-":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        pages = [(page.extract_text() or "") for page in reader.pages]
        text = "\n\n".join(p.strip() for p in pages if p and p.strip())
    else:
        text = content.decode("utf-8", errors="replace")
    # Collapse runs of blank lines / trailing spaces left by PDF extraction.
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@router.post("/candidates/{userId}/resume")
def upload_candidate_resume(userId: int, file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    """Multipart `file` (pdf / txt / md): extracts the text into the candidate's
    resume fields and keeps the original under `media_dir/resumes/<userId>/`."""
    content = file.file.read()
    if not content:
        raise BadRequestError("resume file is empty")
    filename = os.path.basename(file.filename or "resume.txt")
    if not re.search(r"\.(pdf|txt|md|markdown)$", filename, re.I) and file.content_type not in (
        "application/pdf",
        "text/plain",
        "text/markdown",
    ):
        raise BadRequestError("Only .pdf, .txt and .md resumes are supported")
    try:
        text = extract_resume_text(filename, file.content_type, content)
    except Exception as err:  # noqa: BLE001
        raise BadRequestError(f"Could not read resume: {err}") from err
    if not text:
        raise BadRequestError("No text could be extracted from the resume (scanned PDF?)")

    rel = f"resumes/{userId}/{filename}"
    target = get_properties().media_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)

    with db_session() as s:
        data = upsert_candidate(s, {"resumeText": text, "resumeUrl": f"/api/alan/media/{rel}"}, user_id=userId)
    return respond_raw(data)


# ── challenges ───────────────────────────────────────────────────────────────
def ensure_alan_challenge_type(s: Session) -> int:
    row = s.scalars(
        select(Dv2ChallengeType).where(Dv2ChallengeType.type_key == ChallengeTypeKey.ALAN_INTERVIEW.value).limit(1)
    ).first()
    if row is None:
        # SMALLINT PK: SQLite only auto-increments INTEGER PKs, so assign it.
        next_id = int(s.scalar(select(func.max(Dv2ChallengeType.challenge_type_id))) or 0) + 1
        row = Dv2ChallengeType(
            challenge_type_id=next_id,
            type_name="Alan Interview",
            type_key=ChallengeTypeKey.ALAN_INTERVIEW.value,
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


def upsert_challenge(s: Session, data: dict[str, Any], challenge_id: Optional[int] = None) -> dict[str, Any]:
    type_id = ensure_alan_challenge_type(s)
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
        # Keep the challenge usable by Alan (assertAlanInterviewTrack).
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
        type_id = ensure_alan_challenge_type(s)
        rows = list(
            s.scalars(
                select(Dv2Challenge)
                .where(Dv2Challenge.challenge_type_id == type_id)
                .order_by(Dv2Challenge.challenge_id.asc())
            )
        )
        data = [challenge_view(s, c) for c in rows]
    return respond_raw(data)


@router.post("/challenges")
def create_challenge(body: LocalChallengeBody = Body(...), user: dict = Depends(require_admin)):
    with db_session() as s:
        data = upsert_challenge(s, body.model_dump(exclude_unset=True))
    _invalidate_prompt_store()
    return respond_raw(data)


@router.put("/challenges/{challengeId}")
def update_challenge(challengeId: int, body: LocalChallengeBody = Body(...), user: dict = Depends(require_admin)):
    with db_session() as s:
        data = upsert_challenge(s, body.model_dump(exclude_unset=True), challenge_id=challengeId)
    _invalidate_prompt_store()
    return respond_raw(data)


def _invalidate_prompt_store() -> None:
    """alan_configuration is cached by PromptStore; drop it after an edit."""
    try:
        from alan.container import Container
        from alan.services.alan.brain.prompt_store import PromptStore

        Container.get(PromptStore).invalidate()
    except Exception:  # noqa: BLE001
        logger.debug("[local] PromptStore invalidate skipped", exc_info=True)


# ── assignments ──────────────────────────────────────────────────────────────
def assignment_view(tc: Dv2TrackChallenge, submit: Optional[Dv2ChallengeSubmit]) -> dict[str, Any]:
    return {
        "trackChallengeId": tc.track_challenge_id,
        "submitId": tc.submit_id,
        "challengeId": tc.challenge_id,
        "userId": tc.user_id,
        "jobId": submit.job_id if submit else None,
        "solutionSubmitted": bool(tc.solution_submitted),
        "submitTime": to_jsonable(submit.submit_time) if submit else None,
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
    return assignment_view(tc, submit)


@router.post("/assignments")
def post_assignment(body: LocalAssignmentBody = Body(...), user: dict = Depends(get_current_user)):
    with db_session() as s:
        data = create_assignment(s, body.userId, body.challengeId)
    return respond_raw(data)


@router.get("/assignments")
def list_assignments(userId: Optional[int] = Query(default=None), user: dict = Depends(get_current_user)):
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
        data = [assignment_view(r, submits.get(r.submit_id)) for r in rows]
    return respond_raw(data)


# ── health ───────────────────────────────────────────────────────────────────
def probe_llm(timeout: float = 3.0) -> dict[str, Any]:
    props = get_properties()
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
        from alan.services.alan.speech_to_text_service import SpeechToTextService

        return bool(SpeechToTextService.is_whisper_installed())
    except Exception:  # noqa: BLE001
        try:
            import faster_whisper  # noqa: F401

            return True
        except Exception:  # noqa: BLE001
            return False


def _effective_stt_provider() -> str:
    try:
        from alan.services.alan.speech_to_text_service import SpeechToTextService

        return SpeechToTextService.effective_provider()
    except Exception:  # noqa: BLE001
        configured = (get_properties().speech.stt_provider or "").lower()
        return "whisper" if configured in ("whisper", "auto") and _whisper_available() else "client"


def _jobs_summary() -> dict[str, Any]:
    try:
        from alan.models.alan import AlanLocalJob
        from alan.queues import workers_running

        with db_session() as s:
            rows = s.execute(select(AlanLocalJob.status, func.count()).group_by(AlanLocalJob.status)).all()
        return {"workers": workers_running(), "byStatus": {status: int(n) for status, n in rows}}
    except Exception as err:  # noqa: BLE001
        return {"error": str(err)}


def expected_prompt_keys() -> list[str]:
    keys = list(CORE_SYSTEM_PROMPT_KEYS)
    try:
        from scripts.seed import load_default_prompts

        for p in load_default_prompts():
            if p["category"] == "system_prompt" and p["prompt_key"] not in keys:
                keys.append(p["prompt_key"])
    except Exception:  # noqa: BLE001
        pass
    return keys


@router.get("/health")
def local_health():
    from alan.models.alan import AlanBrainPrompt

    props = get_properties()
    with db_session() as s:
        active = sorted(
            set(
                s.scalars(
                    select(AlanBrainPrompt.prompt_key).where(
                        AlanBrainPrompt.category == "system_prompt", AlanBrainPrompt.is_active == 1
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
            # B11: `provider` is the effective one ("whisper" | "client");
            # `configuredProvider` is ALAN_STT_PROVIDER ("auto" | "whisper" | "client").
            "stt": {
                "provider": _effective_stt_provider(),
                "configuredProvider": props.speech.stt_provider,
                "whisperAvailable": _whisper_available(),
            },
            "tts": {"provider": props.speech.tts_provider},
            "prompts": {"activeKeys": active, "missingKeys": missing},
            "counts": counts,
            "jobs": _jobs_summary(),
            "authDisabled": props.auth_disabled,
            "allowRemote": props.allow_remote,
            "fidelityMode": props.fidelity_mode,
            "time": to_jsonable(datetime.utcnow()),
        }
    )


# ── jobs ─────────────────────────────────────────────────────────────────────
@router.get("/jobs")
def local_jobs(user: dict = Depends(get_current_user)):
    """Durable job rows (`alan_local_jobs`, roadmap B3), most recent first."""
    from alan.queues import job_history

    return respond_raw(
        [
            {
                "id": j.id,
                "queue": j.queue,
                "jobId": j.job_id,
                "name": j.processor,
                "sessionId": j.subject_id,
                "status": j.status,
                "attempts": j.max_attempts,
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
