"""Storage and background operations for the private resume workspace."""
from __future__ import annotations

import hashlib
import re
from math import isclose
from difflib import unified_diff
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from buddy.api.common import iso
from buddy.config import get_properties
from buddy.db import db_session
from buddy.errors import BadRequestError, ConflictError, NotFoundError, TooManyRequestsError
from buddy.locks import held
from buddy.models._common import new_uuid
from buddy.models.buddy.buddy_local_job import BuddyLocalJob
from buddy.models.resume import ResumeDocument, ResumeMarketSnapshot, ResumeRun, ResumeSemanticCache, ResumeVersion
from buddy.queues import LIVE_STATUSES, RESUME_ANALYSIS_QUEUE, RESUME_QUEUES, RESUME_REWRITE_QUEUE, enqueue_job
from buddy.services.resume import assessment, semantic
from buddy.services.resume.documents import FORMATS, MAX_BYTES, MAX_CHARS, clean_text, parse_upload
from buddy.timeutil import utc_now


def owned(session: Session, document_id: str, owner: int) -> ResumeDocument:
    document = session.get(ResumeDocument, document_id)
    if document is None or document.owner_id != owner:
        raise NotFoundError("Resume not found.")
    return document


def revision(session: Session, document: ResumeDocument, number: int | None = None) -> ResumeVersion:
    version = session.scalar(select(ResumeVersion).where(ResumeVersion.document_id == document.id,
                                                         ResumeVersion.number == (number or document.revision)))
    if version is None:
        raise NotFoundError("Resume version not found.")
    return version


def version_view(version: ResumeVersion, *, content: bool = True) -> dict:
    info = {"revision": version.number, "createdAt": iso(version.created_at),
            "summary": version.provenance.get("summary", ""), "contentHash": version.content_hash}
    if not content:
        return info
    spans = assessment.spans_for(version.text)
    work_lines = [{"lineId": item["id"], "line": item["line"], "text": item["text"]} for item in spans
                  if item["section"] in assessment.WORK and not item["heading"] and item["bullet"]]
    return {**info, "text": version.text, "provenance": version.provenance.get("lines", {}), "workLines": work_lines}


def document_view(document: ResumeDocument, version: ResumeVersion | None = None) -> dict:
    return {"id": document.id, "name": document.filename, "format": document.original_format, "revision": document.revision,
            "originalAvailable": bool(document.original_format), "createdAt": iso(document.created_at), "updatedAt": iso(document.updated_at),
            **({"version": version_view(version)} if version is not None else {})}


def original_path(document: ResumeDocument) -> Path:
    if document.original_format is None:
        raise NotFoundError("This resume was created in the editor.")
    return get_properties().data_dir / "resume-originals" / f"{document.id}.{document.original_format}"


def _source_lines(text: str, source: str, revision_number: int, confirmed: bool) -> dict:
    return {span["id"]: _line_source(span, source, revision_number, confirmed) for span in assessment.spans_for(text)}


def _line_source(span: dict, source: str, number: int, confirmed: bool) -> dict:
    data = {"source": source, "revision": number, "confirmed": confirmed, "lineId": span["id"]}
    # The guided builder prints both measurements next to the derived number.
    # Recompute before persisting that derivation. Confirmation is user-supplied.
    derivation = re.search(r"\(from (\d+(?:\.\d+)?) to (\d+(?:\.\d+)?) ([^,()]{1,30}), (\d+(?:\.\d+)?)% (increase|decrease)\)", span["text"])
    if not confirmed or derivation is None:
        return data
    before, after, unit, percent, direction = derivation.groups()
    a, b = float(before), float(after)
    computed = 100 * (b - a) / a if a > 0 else 0
    if computed and direction == ("increase" if computed > 0 else "decrease") and isclose(abs(computed), float(percent), abs_tol=0.051):
        data["derivation"] = {"method": "percent_change", "before": a, "after": b, "unit": unit, "percent": float(percent), "direction": direction}
    return data


def _write_version(document: ResumeDocument, text: str, sources: dict, summary: str) -> ResumeVersion:
    return ResumeVersion(document_id=document.id, number=document.revision, text=text, content_hash=semantic.digest(text),
                         provenance={"lines": sources, "summary": summary})


def _find_upload(session: Session, owner: int, checksum: str) -> ResumeDocument | None:
    return session.scalar(select(ResumeDocument).where(ResumeDocument.owner_id == owner, ResumeDocument.original_hash == checksum))


def upload(owner: int, filename: str, raw: bytes) -> dict:
    name = re.split(r"[/\\]", filename)[-1].strip()
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    fmt = Path(name).suffix.casefold().lstrip(".")
    if not raw or len(raw) > MAX_BYTES or fmt not in FORMATS:
        raise BadRequestError("Choose a PDF, DOCX, TXT, or Markdown file of up to 8 MB.")
    checksum = hashlib.sha256(raw).hexdigest()
    with db_session() as session:
        existing = _find_upload(session, owner, checksum)
        if existing is not None:
            return document_view(existing, revision(session, existing))
    try:
        extraction = parse_upload(raw, fmt)
    except (ValueError, UnicodeError) as error:
        raise BadRequestError(str(error) if fmt in {"pdf", "docx"} else "The text file must use UTF-8 encoding.") from None
    with held(f"resume-upload:{owner}:{checksum}", wait_s=5):
        path = None
        try:
            with db_session() as session:
                existing = _find_upload(session, owner, checksum)
                if existing is not None:
                    return document_view(existing, revision(session, existing))
                document = ResumeDocument(id=new_uuid(), owner_id=owner, filename=name[:180], original_hash=checksum,
                                          original_format=fmt, extraction=extraction, revision=1)
                path = original_path(document)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                text = extraction["text"]
                first = _write_version(document, text, _source_lines(text, "original", 1, False), "Uploaded document")
                session.add(document)
                session.flush()
                session.add(first)
                session.flush()
                return document_view(document, first)
        except Exception:
            if path is not None:
                path.unlink(missing_ok=True)
            raise


def create(owner: int, name: str, text: str, confirmed: bool) -> dict:
    text = clean_text(text)
    if text and not confirmed:
        raise BadRequestError("Confirm that the content reflects facts you supplied.")
    with db_session() as session:
        document = ResumeDocument(id=new_uuid(), owner_id=owner, filename=name.strip()[:180] or "Untitled resume", revision=1)
        first = _write_version(document, text, _source_lines(text, "user", 1, confirmed), "Created in Buddy")
        session.add(document)
        session.flush()
        session.add(first)
        session.flush()
        return document_view(document, first)


def _safe_copyedit(original: str, proposal: str) -> bool:
    return assessment.normalized(original).rstrip(". ,;") == assessment.normalized(proposal).rstrip(". ,;") or rule_rewrite(original) == proposal


def rule_rewrite(original: str) -> str:
    replacements = {
        "responsible for maintaining ": "Maintained ", "responsible for developing ": "Developed ",
        "responsible for managing ": "Managed ", "responsible for testing ": "Tested ",
        "responsible for writing ": "Wrote ", "responsible for supporting ": "Supported ",
    }
    return next((after + original[len(before):] for before, after in replacements.items() if original.casefold().startswith(before)), original)


def _rewrite_support(original: str, proposal: str) -> str:
    if not proposal or proposal == original or len(proposal) < 4:
        return "unavailable"
    def numbers(value: str) -> set[str]:
        return {assessment.normalized(found) for found in assessment.NUMBERS.findall(value)}

    if numbers(proposal) != numbers(original) or assessment.skills_in(proposal) != assessment.skills_in(original):
        return "blocked"
    if _safe_copyedit(original, proposal):
        return "supported"
    ownership = re.compile(r"\b(?:led|owned|directed|headed|founded|architected|spearheaded|single-handedly)\b", re.I)
    outcomes = re.compile(r"\b(?:increased|reduced|saved|generated|accelerated|improved|grew|cut|boosted|eliminated)\b", re.I)
    for pattern in (ownership, outcomes):
        if {item.casefold() for item in pattern.findall(proposal)} - {item.casefold() for item in pattern.findall(original)}:
            return "blocked"
    return "confirmation_required"


def validate_text(previous: ResumeVersion, text: str) -> dict:
    prior = assessment.spans_for(previous.text)
    incoming = assessment.spans_for(text)
    by_text = {assessment.normalized(span["text"]): span for span in prior}
    changed = []
    sources = {}
    for span in incoming:
        match = by_text.get(assessment.normalized(span["text"]))
        if match is not None:
            sources[span["id"]] = previous.provenance.get("lines", {}).get(match["id"],
                {"source": "user", "revision": previous.number, "confirmed": True, "lineId": match["id"]})
        elif span["heading"]:
            sources[span["id"]] = {"source": "formatting", "revision": previous.number + 1, "confirmed": False, "lineId": span["id"]}
        else:
            changed.append({"lineId": span["id"], "text": span["text"]})
    return {"requiresConfirmation": bool(changed), "changedLines": changed, "provenance": sources}


def save(owner: int, doc_id: str, base: int, text: str, confirmed: bool, suggestion_ids: list[str] | None = None) -> dict:
    text = clean_text(text)
    if len(text) > MAX_CHARS:
        raise BadRequestError("Resume text is too long.")
    with held(f"resume:{doc_id}", wait_s=5), db_session() as session:
        document = owned(session, doc_id, owner)
        if document.revision != base:
            raise ConflictError("This draft changed. Open the latest version before saving.")
        previous = revision(session, document)
        if previous.text == text:
            return document_view(document, previous)
        validation = validate_text(previous, text)
        sources = validation["provenance"]
        approved = {}
        for key in suggestion_ids or []:
            run_id, _, line_id = key.partition(":")
            run = session.get(ResumeRun, run_id)
            if run and run.document_id == doc_id and run.revision == base and run.kind == "rewrite" and run.result:
                for suggestion in run.result["suggestions"]:
                    if suggestion["lineId"] == line_id and suggestion["status"] == "supported" and not suggestion.get("dismissed"):
                        approved[(line_id, assessment.normalized(suggestion["proposal"]))] = key
        for span in validation["changedLines"]:
            line_id = span["lineId"]
            key = approved.get((line_id, assessment.normalized(span["text"])))
            if key:
                sources[span["lineId"]] = {"source": "supported_edit", "revision": base, "confirmed": False,
                                            "lineId": line_id, "suggestionId": key}
            elif confirmed:
                sources[span["lineId"]] = _line_source({**span, "id": span["lineId"]}, "user", base + 1, True)
            else:
                raise ConflictError("Confirm new or changed claims before saving this version.")
        document.revision += 1
        next_version = _write_version(document, text, sources, "Saved edits")
        session.add(next_version)
        session.flush()
        return document_view(document, next_version)


def compare(session: Session, document: ResumeDocument, first: int, second: int) -> str:
    older, newer = revision(session, document, first), revision(session, document, second)
    return "\n".join(unified_diff(older.text.splitlines(), newer.text.splitlines(), f"Version {first}", f"Version {second}", lineterm=""))


def restore(owner: int, doc_id: str, base: int, target: int) -> dict:
    with held(f"resume:{doc_id}", wait_s=5), db_session() as session:
        document = owned(session, doc_id, owner)
        if base != document.revision:
            raise ConflictError("This draft changed. Open the latest version before restoring.")
        old = revision(session, document, target)
        if old.number == document.revision:
            return document_view(document, old)
        document.revision += 1
        restored = _write_version(document, old.text, old.provenance.get("lines", {}), f"Restored version {target}")
        session.add(restored)
        session.flush()
        return document_view(document, restored)


def remove(owner: int, doc_id: str) -> None:
    path = None
    with held(f"resume:{doc_id}", wait_s=5):
        with db_session() as session:
            document = owned(session, doc_id, owner)
            if document.original_format:
                path = original_path(document)
            run_ids = select(ResumeRun.id).where(ResumeRun.document_id == doc_id)
            session.execute(delete(BuddyLocalJob).where(BuddyLocalJob.queue.in_(RESUME_QUEUES), BuddyLocalJob.subject_id.in_(run_ids)))
            for model in (ResumeRun, ResumeVersion, ResumeSemanticCache):
                session.execute(delete(model).where(model.document_id == doc_id))
            session.delete(document)
        if path:
            path.unlink(missing_ok=True)


def job_view(session: Session, run: ResumeRun) -> dict:
    job = session.scalar(select(BuddyLocalJob).where(BuddyLocalJob.queue.in_(RESUME_QUEUES), BuddyLocalJob.subject_id == run.id))
    state = "cancelled" if run.cancelled else "completed" if run.result is not None else job.status if job else "failed"
    return {"id": run.id, "revision": run.revision, "kind": run.kind, "status": state, "attempts": job.attempts if job else 0,
            "createdAt": iso(run.created_at), "result": run.result if state == "completed" else None,
            "error": "Resume processing failed. Run it again to retry." if state == "failed" else None}


def analysis_options(settings: dict) -> dict:
    return {name: settings[name] for name in ("role", "level", "locale", "semantic", "challengeId") if name in settings} | {
        "jd": "" if settings.get("challengeId") else settings.get("jd", ""),
        "snapshotId": (settings.get("snapshot") or {}).get("id"),
    }


def start_run(owner: int, doc_id: str, kind: str, settings: dict, *, force: bool = False) -> dict:
    queue = RESUME_REWRITE_QUEUE if kind == "rewrite" else RESUME_ANALYSIS_QUEUE
    with held(f"resume:{doc_id}", wait_s=5), db_session() as session:
        document = owned(session, doc_id, owner)
        if settings["revision"] != document.revision:
            raise ConflictError("Open the latest version before starting this operation.")
        current = revision(session, document)
        if not current.text and kind == "rewrite":
            raise BadRequestError("Add some resume content first.")
        settings = {**settings, "modelConfig": semantic.model_config()}
        key = semantic.digest([current.content_hash, current.number, kind, settings])
        existing = session.scalar(select(ResumeRun).where(ResumeRun.document_id == doc_id, ResumeRun.cache_key == key,
                                                          ResumeRun.cancelled.is_(False)).order_by(ResumeRun.created_at.desc()).limit(1))
        if existing:
            status = job_view(session, existing)
            # Local fix: a report finished while the model was unavailable is
            # "partial"; asking again runs it again (checks that already
            # succeeded come from the semantic cache, so only the missing ones run).
            partial = bool((existing.result or {}).get("partial"))
            if status["status"] in LIVE_STATUSES or status["status"] == "completed" and not force and not partial:
                return status
        queue_size = session.scalar(select(BuddyLocalJob.id).where(BuddyLocalJob.queue.in_(RESUME_QUEUES),
                                    BuddyLocalJob.status.in_(LIVE_STATUSES)).offset(29).limit(1))
        if queue_size:
            raise TooManyRequestsError("The local resume queue is full. Try again after a job finishes.")
        run = ResumeRun(id=new_uuid(), document_id=doc_id, revision=current.number, kind=kind, cache_key=key, settings=settings)
        session.add(run)
        session.flush()
        enqueue_job(queue, None, run.id, job_id=run.id, attempts=2, backoff_ms=2500, transaction=session)
        return job_view(session, run)


def cancel(owner: int, run_id: str) -> dict:
    with db_session() as session:
        run = session.get(ResumeRun, run_id)
        if run is None:
            raise NotFoundError("Resume job not found.")
        doc_id = owned(session, run.document_id, owner).id
    with held(f"resume:{doc_id}", wait_s=5), db_session() as session:
        owned(session, doc_id, owner)
        run = session.get(ResumeRun, run_id)
        if run is None:
            raise NotFoundError("Resume job not found.")
        if run.result is None:
            run.cancelled = True
            session.execute(update(BuddyLocalJob).where(BuddyLocalJob.queue.in_(RESUME_QUEUES), BuddyLocalJob.subject_id == run_id,
                            BuddyLocalJob.status == "waiting").values(status="cancelled", finished_at=utc_now()))
        return job_view(session, run)


def dismiss_suggestion(owner: int, doc_id: str, run_id: str, line_id: str) -> dict:
    with held(f"resume:{doc_id}", wait_s=5), db_session() as session:
        owned(session, doc_id, owner)
        run = session.get(ResumeRun, run_id)
        if run is None or run.document_id != doc_id or run.kind != "rewrite" or not run.result:
            raise NotFoundError("Resume suggestion not found.")
        suggestions = run.result["suggestions"]
        if not any(s["lineId"] == line_id for s in suggestions):
            raise NotFoundError("Resume suggestion not found.")
        run.result = {**run.result, "suggestions": [{**s, "dismissed": True} if s["lineId"] == line_id else s for s in suggestions]}
        return job_view(session, run)


def _market_result(snapshot: dict, spans: list[dict]) -> dict:
    data = snapshot["data"]
    skills = data["frequencies"]
    profile = assessment.professional(spans)
    work = [s for s in profile if s["section"] in assessment.WORK]
    entries = []
    for skill, frequency in sorted(skills.items(), key=lambda item: (-item[1], item[0]))[:25]:
        contextual = [s["id"] for s in work if skill in assessment.skills_in(s["text"])]
        any_hits = [s["id"] for s in profile if skill in assessment.skills_in(s["text"])]
        entries.append({"skill": skill, "frequency": frequency, "evidence": (contextual or any_hits)[:4],
                        "status": "supported" if contextual else "mentioned" if any_hits else "not_evidenced"})
    total = sum(item["frequency"] for item in entries)
    matched = sum(item["frequency"] * assessment.FACTORS[item["status"]] for item in entries)
    return {"id": snapshot["id"], "name": snapshot["name"], "asOf": data["asOf"], "location": data["location"],
            "level": data["level"], "jobCount": data["jobCount"], "employerCount": data["employerCount"],
            "score": round(100 * matched / total) if total else None, "skills": entries}


def _report(run: ResumeRun, version: ResumeVersion, extraction: dict | None, snapshot: dict | None, cancelled) -> dict:
    settings = run.settings
    original = extraction if version.number == 1 else None
    pages = original["pages"] if original and original["metadata"].get("pageLocations") else None
    spans = assessment.spans_for(version.text, pages)
    original_spans = spans if version.number == 1 else assessment.spans_for(
        extraction["text"], extraction["pages"] if extraction["metadata"].get("pageLocations") else None) if extraction else []
    checks = assessment.deterministic(spans, role=settings["role"], level=settings["level"], page_count=len(pages) if pages else None)
    bullet_feedback = []
    if settings["semantic"] and version.text:
        model_checks, bullet_feedback = semantic.evaluate(run.document_id, assessment.professional(spans), settings, cancelled)
        checks.extend(model_checks)
    keys = {(item["category"], item["name"]): item for item in checks}
    checks = [keys.get((category, name)) or assessment.check(category, name, None) for category, names in assessment.CHECKS.items() for name in names]
    target = settings.get("jd", "")
    matcher = (lambda rows, content: semantic.adjudicate(rows, content, cancelled)) if settings["semantic"] else None
    job = assessment.match_job(target, spans, matcher) if target and not cancelled() else None
    # Model checks that were asked for but did not come back (model unavailable,
    # unusable reply): the report is partial and is redone on the next request.
    missing_model = [c["name"] for c in checks if c["status"] == "failed"] if settings["semantic"] else []
    return {"revision": version.number, "partial": bool(missing_model), "missingModelChecks": missing_model,
            "quality": assessment.quality(checks), "checks": checks, "spans": spans,
            "ats": assessment.ats(extraction, original_spans), "jobMatch": job,
            "market": _market_result(snapshot, spans) if snapshot else None, "bulletFeedback": bullet_feedback,
            "model": settings["modelConfig"] if settings["semantic"] else None,
            "deterministicOnly": not settings["semantic"], "rubric": assessment.RUBRIC_VERSION, "options": analysis_options(settings),
            "target": {key: settings.get(key) for key in ("role", "level", "locale", "challengeId")}}


def _suggestions(run: ResumeRun, version: ResumeVersion, cancelled) -> dict:
    spans = assessment.professional(assessment.spans_for(version.text))
    chosen = [span for span in spans if span["id"] in run.settings["lineIds"] and span["section"] in assessment.WORK]
    suggestions = semantic.rewrite(chosen, cancelled) if run.settings["semantic"] and chosen else {}
    output = []
    # Review suggestions against the exact saved line, including its unredacted
    # source, before offering an applicable change.
    source = {s["id"]: s["text"] for s in assessment.spans_for(version.text)}
    for span in chosen:
        line_id = span["id"]
        original = source[line_id]
        proposed = suggestions.get(line_id, {})
        proposal = proposed.get("text") or rule_rewrite(original)
        status = _rewrite_support(original, proposal)
        output.append({"id": f"{run.id}:{line_id}", "lineId": line_id, "original": original,
                       "proposal": proposal if status in {"supported", "confirmation_required"} else None, "status": status,
                       "question": proposed.get("question") or "What did you do, and what changed as a result?"})
    return {"revision": version.number, "suggestions": output}


def process_resume_job(run_id: str) -> None:
    def cancelled() -> bool:
        with db_session() as transaction:
            current = transaction.get(ResumeRun, run_id)
            return current is None or current.cancelled

    with db_session() as session:
        run = session.get(ResumeRun, run_id)
        if run is None or run.cancelled or run.result is not None:
            return
        document = session.get(ResumeDocument, run.document_id)
        if document is None:
            return
        saved = revision(session, document, run.revision)
        extraction = document.extraction
        snapshot = run.settings.get("snapshot")
    try:
        result = _suggestions(run, saved, cancelled) if run.kind == "rewrite" else _report(run, saved, extraction, snapshot, cancelled)
    except Exception:
        raise RuntimeError("Resume processing failed.") from None
    with held(f"resume:{run.document_id}", wait_s=5), db_session() as session:
        current = session.get(ResumeRun, run_id)
        if current is not None and not current.cancelled and current.result is None:
            current.result = result


def snapshot_view(snapshot: ResumeMarketSnapshot) -> dict:
    return {"id": snapshot.id, "name": snapshot.name, "createdAt": iso(snapshot.created_at), "data": snapshot.data}
