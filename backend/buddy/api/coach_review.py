"""The report of a finished interview, question by question (services/buddy/coach/review.py).

    GET  /api/buddy/coach/interviews/{id}/replay             what was said, with the recording, and what it proved
    POST /api/buddy/coach/interviews/{id}/stronger           a stronger answer, made from the person's own words
    POST /api/buddy/coach/interviews/{id}/retry              the same question again: practice, no proof
    POST /api/buddy/coach/interviews/{id}/transfer           an unseen question on the same concept
    POST /api/buddy/coach/interviews/{id}/transfer/answer    its answer, which counts
    POST /api/buddy/coach/interviews/{id}/correct            wrongly heard words, and a new score for that question
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from buddy.api.auth import get_current_user
from buddy.api.buddy_sessions import SessionId
from buddy.api.common import require_user_id, respond_raw
from buddy.services.buddy.coach import review

router = APIRouter(prefix="/api/buddy/coach/interviews/{sessionId}")


class QuestionBody(BaseModel):
    questionId: str = Field(min_length=1, max_length=200)


class RetryBody(QuestionBody):
    answer: str = Field(max_length=6000)


class TransferAnswerBody(BaseModel):
    ref: str = Field(min_length=1, max_length=190)
    answer: str = Field(max_length=6000)


class CorrectBody(BaseModel):
    answerId: int
    text: str = Field(max_length=6000)


@router.get("/replay")
def replay(sessionId: SessionId, user: dict = Depends(get_current_user)):
    return respond_raw(review.replay(sessionId, require_user_id(user)))


@router.post("/stronger")
def stronger(sessionId: SessionId, body: QuestionBody, user: dict = Depends(get_current_user)):
    return respond_raw(review.stronger(sessionId, require_user_id(user), body.questionId))


@router.post("/retry")
def retry(sessionId: SessionId, body: RetryBody, user: dict = Depends(get_current_user)):
    return respond_raw(review.retry(sessionId, require_user_id(user), body.questionId, body.answer))


@router.post("/transfer")
def transfer(sessionId: SessionId, body: QuestionBody, user: dict = Depends(get_current_user)):
    return respond_raw(review.transfer(sessionId, require_user_id(user), body.questionId))


@router.post("/transfer/answer")
def transfer_answer(sessionId: SessionId, body: TransferAnswerBody, user: dict = Depends(get_current_user)):
    return respond_raw(review.transfer_answer(sessionId, require_user_id(user), body.ref, body.answer))


@router.post("/correct")
def correct(sessionId: SessionId, body: CorrectBody, user: dict = Depends(get_current_user)):
    return respond_raw(review.correct(sessionId, require_user_id(user), body.answerId, body.text))
