"""Local addition: the interviews of Buddy's own tests, for the admin pages (services/buddy/test_interviews.py).

    GET /api/admin/buddy/test-interviews                 every run with its interviews
    GET /api/admin/buddy/test-interviews/{run}/{name}    one conversation with its scores
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from buddy.api.auth import require_admin
from buddy.api.common import respond_raw
from buddy.services.buddy import test_interviews

router = APIRouter(prefix="/api/admin/buddy/test-interviews", dependencies=[Depends(require_admin)])


@router.get("")
def runs():
    return respond_raw(test_interviews.runs())


@router.get("/{run}/{name}")
def one(run: str, name: str):
    return respond_raw(test_interviews.one(run, name))
