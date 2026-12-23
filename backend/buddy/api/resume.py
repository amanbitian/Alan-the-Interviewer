"""Resume workspace routes. All document and job reads are owner-scoped."""
from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import delete, select

from buddy.api.auth import get_current_user
from buddy.config import get_properties
from buddy.db import db_session
from buddy.errors import BadRequestError, ForbiddenError, NotFoundError, ServiceUnavailableError
from buddy.models.platform import Dv2Challenge, Ms2Job, Ms2JobDetails
from buddy.models.resume import ResumeDocument, ResumeMarketSnapshot, ResumeRun, ResumeVersion
from buddy.services.resume import assessment, exports, workspace
from buddy.services.resume.documents import MAX_BYTES, MAX_CHARS, clean_text


def _enabled() -> None:
    if not get_properties().resume_enabled:
        raise NotFoundError("The resume workspace is disabled.")


class PrivateJson(JSONResponse):
    def __init__(self, *args, headers=None, **kwargs):
        super().__init__(*args, headers={**(headers or {}), "Cache-Control": "no-store"}, **kwargs)


router = APIRouter(prefix="/api", dependencies=[Depends(_enabled)], default_response_class=PrivateJson)
User = Annotated[dict, Depends(get_current_user)]
Text = Annotated[str, StringConstraints(max_length=MAX_CHARS)]
Level = Literal["", "student", "entry", "mid", "senior", "lead", "executive"]


class CreateBody(BaseModel):
    name: str = Field(default="Untitled resume", max_length=180)
    text: Text = ""
    confirmed: bool = False


class AnalysisBody(BaseModel):
    revision: int = Field(ge=1)
    role: str = Field(default="", max_length=120)
    level: Level = ""
    locale: str = Field(default="", max_length=80)
    semantic: bool = True
    jd: str = Field(default="", max_length=16_000)
    challengeId: int | None = Field(default=None, ge=1)
    snapshotId: UUID | None = None
    force: bool = False


class RevisionBody(BaseModel):
    revision: int = Field(ge=1)


class RewriteBody(RevisionBody):
    lineIds: list[Annotated[str, StringConstraints(pattern=r"^L[1-9][0-9]{0,5}$")]] = Field(min_length=1, max_length=8)
    semantic: bool = True
    force: bool = False


class EditBody(RevisionBody):
    text: Text
    confirmed: bool = False
    suggestionIds: list[Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}:L[1-9][0-9]{0,5}$")]] = Field(default_factory=list, max_length=40)


class RestoreBody(RevisionBody):
    target: int = Field(ge=1)


class ExportBody(RevisionBody):
    format: Literal["pdf", "docx"]
    template: Literal["classic", "compact"] = "classic"


class Posting(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    employer: str = Field(default="", max_length=160)
    description: str = Field(min_length=10, max_length=12_000)


class SnapshotBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    asOf: date
    location: str = Field(default="", max_length=100)
    level: Level = ""
    postings: list[Posting] = Field(min_length=1, max_length=250)


def _owner(user: dict) -> int:
    # Before the admin bootstrap completes, the local UI is authenticated as
    # Buddy's default user. Keep one workspace for that same private install.
    if get_properties().auth_disabled and user.get("admin"):
        return 1
    return int(user["userId"])


def _ok(data):
    return {"success": True, "data": data}


def _latest_report(session, document_id: str, version: int) -> dict | None:
    row = session.scalar(select(ResumeRun).where(ResumeRun.document_id == document_id, ResumeRun.kind == "analysis",
                         ResumeRun.revision == version, ResumeRun.result.is_not(None), ResumeRun.cancelled.is_(False))
                         .order_by(ResumeRun.created_at.desc()).limit(1))
    return row.result if row else None


@router.get("/resumes")
def list_resumes(user: User):
    with db_session() as session:
        rows = session.scalars(select(ResumeDocument).where(ResumeDocument.owner_id == _owner(user)).order_by(
            ResumeDocument.updated_at.desc()).limit(100))
        return _ok([workspace.document_view(row) for row in rows])


@router.post("/resumes", status_code=201)
def upload_resume(user: User, file: UploadFile = File(...)):
    return _ok(workspace.upload(_owner(user), file.filename or "", file.file.read(MAX_BYTES + 1)))


@router.post("/resumes/new", status_code=201)
def new_resume(body: CreateBody, user: User):
    return _ok(workspace.create(_owner(user), body.name, body.text, body.confirmed))


@router.get("/resumes/{document_id}")
def get_resume(document_id: UUID, user: User):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        version = workspace.revision(session, document)
        recent = session.scalars(select(ResumeRun).where(ResumeRun.document_id == document.id,
                                ResumeRun.revision == version.number).order_by(ResumeRun.created_at.desc()).limit(10))
        # Resume pending work after a refresh without transferring old reports.
        jobs = [{key: value for key, value in workspace.job_view(session, row).items() if key != "result"} for row in recent]
        return _ok({**workspace.document_view(document, version), "jobs": jobs})


@router.get("/resumes/{document_id}/original")
def download_original(document_id: UUID, user: User):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        path = workspace.original_path(document)
        if not path.is_file():
            raise NotFoundError("The original file is unavailable.")
        return FileResponse(path, filename=document.filename, media_type="application/octet-stream",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


def _analysis(document_id: UUID, body: AnalysisBody, user: dict, *, match_required: bool = False):
    settings = body.model_dump(mode="json", exclude={"force", "snapshotId"})
    settings["jd"] = clean_text(settings["jd"])
    if body.challengeId and settings["jd"]:
        raise BadRequestError("Choose a challenge or paste a job description.")
    with db_session() as session:
        workspace.owned(session, str(document_id), _owner(user))
        if body.challengeId:
            if not user.get("admin"):
                raise ForbiddenError("An admin can select a job from a Buddy challenge.")
            challenge = session.get(Dv2Challenge, body.challengeId)
            if challenge is None:
                raise NotFoundError("Challenge not found.")
            job = session.get(Ms2Job, body.challengeId)
            details = session.scalar(select(Ms2JobDetails).where(Ms2JobDetails.job_id == body.challengeId).limit(1))
            description = (details.summarised_public_description if details else None) or challenge.challenge_description
            if not description:
                raise BadRequestError("This challenge has no job description.")
            settings["jd"] = clean_text(description)[:16_000]
            settings["role"] = body.role or (job.public_title if job else None) or challenge.challenge_name or ""
        if body.snapshotId:
            snapshot = session.get(ResumeMarketSnapshot, str(body.snapshotId))
            if snapshot is None or snapshot.owner_id != _owner(user):
                raise NotFoundError("Market snapshot not found.")
            settings["snapshot"] = workspace.snapshot_view(snapshot)
    if match_required and not settings["jd"]:
        raise BadRequestError("Choose a challenge or paste a job description.")
    return _ok(workspace.start_run(_owner(user), str(document_id), "analysis", settings, force=body.force))


@router.post("/resumes/{document_id}/analyze", status_code=202)
def analyze(document_id: UUID, body: AnalysisBody, user: User):
    return _analysis(document_id, body, user)


@router.post("/resumes/{document_id}/match", status_code=202)
def match(document_id: UUID, body: AnalysisBody, user: User):
    return _analysis(document_id, body, user, match_required=True)


@router.get("/resumes/{document_id}/report")
def report(document_id: UUID, user: User, revision: int | None = Query(default=None, ge=1)):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        return _ok(_latest_report(session, document.id, revision or document.revision))


@router.get("/resumes/{document_id}/ats")
def ats_report(document_id: UUID, user: User):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        extraction = document.extraction
    if not extraction:
        return _ok(assessment.ats(None, []))
    pages = extraction["pages"] if extraction["metadata"].get("pageLocations") else None
    return _ok(assessment.ats(extraction, assessment.spans_for(extraction["text"], pages)))


@router.post("/resumes/{document_id}/rewrite", status_code=202)
def rewrite(document_id: UUID, body: RewriteBody, user: User):
    settings = body.model_dump(exclude={"force"})
    settings["lineIds"] = sorted(set(settings["lineIds"]))
    return _ok(workspace.start_run(_owner(user), str(document_id), "rewrite", settings, force=body.force))


@router.post("/resumes/{document_id}/rewrite/{run_id}/{line_id}/dismiss")
def dismiss_suggestion(document_id: UUID, run_id: UUID, line_id: str, user: User):
    return _ok(workspace.dismiss_suggestion(_owner(user), str(document_id), str(run_id), line_id))


@router.post("/resumes/{document_id}/validate")
def validate(document_id: UUID, body: EditBody, user: User):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        previous = workspace.revision(session, document, body.revision)
    text = clean_text(body.text)
    checks = assessment.deterministic(assessment.spans_for(text))
    return _ok({**workspace.validate_text(previous, text), "checks": checks})


@router.patch("/resumes/{document_id}/content")
def save(document_id: UUID, body: EditBody, user: User):
    return _ok(workspace.save(_owner(user), str(document_id), body.revision, body.text, body.confirmed, body.suggestionIds))


@router.get("/resumes/{document_id}/versions")
def versions(document_id: UUID, user: User, page: int = Query(default=0, ge=0, le=10_000)):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        rows = session.scalars(select(ResumeVersion).where(ResumeVersion.document_id == document.id).order_by(
                               ResumeVersion.number.desc()).offset(page * 50).limit(50))
        return _ok([workspace.version_view(row, content=False) for row in rows])


@router.get("/resumes/{document_id}/versions/compare")
def compare(document_id: UUID, user: User, before: int = Query(ge=1), after: int = Query(ge=1)):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        delta = workspace.compare(session, document, before, after)
        reports = [_latest_report(session, document.id, value) for value in (before, after)]
        scores = [{key: (report.get(key) or {}).get("score") for key in ("quality", "ats", "jobMatch")} if report else None for report in reports]
        related = all(reports) and all(reports[0].get(key) == reports[1].get(key) for key in ("options", "model", "rubric"))
        return _ok({"diff": delta, "scores": scores, "comparable": bool(related)})


@router.post("/resumes/{document_id}/versions/restore")
def restore(document_id: UUID, body: RestoreBody, user: User):
    return _ok(workspace.restore(_owner(user), str(document_id), body.revision, body.target))


@router.post("/resumes/{document_id}/export")
def export(document_id: UUID, body: ExportBody, user: User):
    with db_session() as session:
        document = workspace.owned(session, str(document_id), _owner(user))
        version = workspace.revision(session, document, body.revision)
    try:
        data = exports.export(version.text, body.format, body.template)
    except ImportError:
        raise ServiceUnavailableError("The resume export libraries are missing. Install Buddy with the resume extra.") from None
    except ValueError as error:
        raise BadRequestError(str(error)) from None
    filename = f"{Path(document.filename).stem}-v{version.number}.{body.format}"
    return Response(data, media_type=exports.MIME[body.format], headers={"Cache-Control": "no-store",
                    "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


@router.delete("/resumes/{document_id}", status_code=204)
def delete_resume(document_id: UUID, user: User):
    workspace.remove(_owner(user), str(document_id))


@router.get("/resume-jobs/{run_id}")
def job(run_id: UUID, user: User):
    with db_session() as session:
        run = session.get(ResumeRun, str(run_id))
        if run is None:
            raise NotFoundError("Resume job not found.")
        workspace.owned(session, run.document_id, _owner(user))
        return _ok(workspace.job_view(session, run))


@router.post("/resume-jobs/{run_id}/cancel")
def cancel(run_id: UUID, user: User):
    return _ok(workspace.cancel(_owner(user), str(run_id)))


@router.get("/resume-market")
def list_snapshots(user: User):
    with db_session() as session:
        rows = session.scalars(select(ResumeMarketSnapshot).where(ResumeMarketSnapshot.owner_id == _owner(user)).order_by(
                               ResumeMarketSnapshot.created_at.desc()).limit(100))
        return _ok([workspace.snapshot_view(row) for row in rows])


@router.post("/resume-market", status_code=201)
def create_snapshot(body: SnapshotBody, user: User):
    if body.asOf > date.today():
        raise BadRequestError("Use the date the postings were collected.")
    seen = set()
    employers = set()
    hits = Counter()
    for posting in body.postings:
        key = assessment.normalized(posting.description)
        if key in seen:
            continue
        seen.add(key)
        if posting.employer.strip():
            employers.add(assessment.normalized(posting.employer))
        hits.update(assessment.skills_in(f"{posting.title}\n{posting.description}"))
    data = {"asOf": body.asOf.isoformat(), "location": body.location, "level": body.level, "jobCount": len(seen),
            "employerCount": len(employers), "frequencies": {skill: round(count / len(seen), 4) for skill, count in hits.items()}}
    with db_session() as session:
        snapshot = ResumeMarketSnapshot(owner_id=_owner(user), name=body.name.strip() or "Job posting sample", data=data)
        session.add(snapshot)
        session.flush()
        return _ok(workspace.snapshot_view(snapshot))


@router.delete("/resume-market/{snapshot_id}", status_code=204)
def delete_snapshot(snapshot_id: UUID, user: User):
    with db_session() as session:
        session.execute(delete(ResumeMarketSnapshot).where(ResumeMarketSnapshot.id == str(snapshot_id),
                        ResumeMarketSnapshot.owner_id == _owner(user)))
