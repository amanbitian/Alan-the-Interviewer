"""Local addition: the question bank under the magnifying glass (admin page "Question check").

    GET  /api/buddy/questions/coverage?role=&level=     how many questions each concept has, and what a job still needs
    GET  /api/buddy/questions/list?label=&area=&q=      the questions with their points and test results
    POST /api/buddy/questions/{id}/review               "I would ask this", or not. Not = it is no longer used
    POST /api/buddy/questions/{ref}/report              the button "Bad question" in a report
    GET  /api/buddy/questions/ratings                   40 answers to score without seeing Buddy's score
    POST /api/buddy/questions/ratings/{id}              one score from one person
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from buddy.api.auth import get_current_user, require_admin
from buddy.api.common import require_user_id, respond_raw
from buddy.db import db_session
from buddy.errors import NotFoundError
from buddy.models.buddy.buddy_learner import BuddyQuestionCheck
from buddy.services.buddy.blueprint import talk_bank
from buddy.services.buddy.coach import concepts, coverage
from buddy.services.buddy.questions import factory, ratings

router = APIRouter(prefix="/api/buddy/questions")
KINDS = {"skills": "skill", "cases": "case", "behaviour": "beh"}


class ReviewBody(BaseModel):
    verdict: Literal["would_ask", "would_not_ask"]
    note: str = Field(default="", max_length=1000)


class ReportBody(BaseModel):
    note: str = Field(default="", max_length=1000)
    sessionId: Optional[str] = Field(default=None, max_length=36)


class RatingBody(BaseModel):
    rater: str = Field(min_length=1, max_length=40)
    score: float = Field(ge=1, le=5)
    note: str = Field(default="", max_length=1000)


def _area_of(concept: Optional[str]) -> str:
    return (concepts.all_concepts().get(concept or "") or {}).get("area", "")


def _said(kinds: tuple[str, ...]) -> dict[str, list[dict]]:
    with db_session() as s:
        rows = s.scalars(select(BuddyQuestionCheck).where(BuddyQuestionCheck.kind.in_(kinds)).order_by(BuddyQuestionCheck.created_at)).all()
        out: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            out[row.question].append({"kind": row.kind, "verdict": row.verdict, "note": row.note, "at": row.created_at.isoformat() + "Z"})
    return out


def _all() -> list[tuple[str, dict, bool]]:
    """(kind, question, is it from the first bank)"""
    out = []
    for kind in KINDS:
        new = {r["id"] for r in factory.new_records(kind)}
        out += [(kind, record, record["id"] not in new) for record in talk_bank.every_record(kind)]
    return out


@router.get("/coverage")
def get_coverage(role: str = "ai_engineer", level: str = "senior", user: dict = Depends(require_admin)):
    return respond_raw({**coverage.table(), "role": role, "level": level, "needs": coverage.gaps(role, level)})


@router.get("/list")
def get_list(label: str = "", area: str = "", q: str = "", user: dict = Depends(require_admin)):
    labels, said, words, items = talk_bank.labels(), _said(("review", "report")), q.casefold().split(), []
    for kind, record, first in _all():
        mark = labels.get(record["id"]) or {"label": "first" if first else "draft"}
        text = record.get("question") or record.get("title") or record["parts"]["situation"]["question"]
        if (label and mark["label"] != label) or (area and _area_of(record.get("concept")) != area):
            continue
        if words and not all(word in f"{record['id']} {text}".casefold() for word in words):
            continue
        points = record.get("points") or [p for part in (record.get("parts") or {}).values() for p in part.get("points") or []]
        items.append({
            "id": record["id"], "kind": KINDS[kind], "concept": record.get("concept"), "conceptLabel": concepts.label(record["concept"]) if record.get("concept") else "",
            "family": record.get("family"), "level": record["difficulty"], "label": mark["label"], "why": mark.get("why") or [], "question": text,
            "points": [{key: p.get(key) for key in ("point", "probe", "core")} for p in points], "results": mark.get("results") or {},
            "critic": mark.get("critic"), "reviews": said.get(record["id"], []) + said.get(f"{KINDS[kind]}:{record['id']}", []),
        })
    return respond_raw({"items": items, "total": len(items)})


def _keep(user: dict, question: str, kind: str, verdict: str, note: str, session_id: Optional[str] = None, data: Any = None) -> None:
    with db_session() as s:
        s.add(BuddyQuestionCheck(question=question[:190], kind=kind, verdict=verdict, note=note, user_id=require_user_id(user), session_id=session_id, data=data))


@router.post("/{questionId}/review")
def review(questionId: str, body: ReviewBody, user: dict = Depends(require_admin)):
    if not any(record["id"] == questionId for _, record, _ in _all()):
        raise NotFoundError("This question does not exist.")
    _keep(user, questionId, "review", body.verdict, body.note)
    talk_bank.set_label(questionId, "live" if body.verdict == "would_ask" else "retired", body.note)
    return respond_raw({"ok": True})


@router.post("/{ref}/report")
def report(ref: str, body: ReportBody, user: dict = Depends(get_current_user)):
    _keep(user, ref, "report", "bad", body.note, body.sessionId)
    return respond_raw({"ok": True})


@router.get("/ratings")
def get_ratings(rater: str = "", user: dict = Depends(require_admin)):
    return respond_raw(ratings.sheet(rater))


@router.post("/ratings/{itemId}")
def rate(itemId: str, body: RatingBody, user: dict = Depends(require_admin)):
    if itemId not in {item["id"] for item in ratings.items()}:
        raise NotFoundError("This answer does not exist.")
    ratings.save(itemId, body.rater.strip(), body.score, body.note)
    return respond_raw(ratings.sheet(body.rater.strip()))
