"""Tables for live question research.

* `alan_research_runs` — one row per "go live" request: what was asked, which
  search backend answered, how it went.
* `alan_trending_questions` — every interview question found, with the page
  it came from, so mock interviews can reuse them offline.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import DateTime3, created_at_col, updated_at_col, uuid_pk


class BuddyResearchRun(Base):
    __tablename__ = "alan_research_runs"
    __table_args__ = (Index("idx_research_runs_target", "company_key", "role_key"),)

    id: Mapped[str] = uuid_pk()
    company: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(120), nullable=False)
    company_key: Mapped[str] = mapped_column(String(120), nullable=False)
    role_key: Mapped[str] = mapped_column(String(120), nullable=False)
    # queued | running | done | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    # searxng | ddgs | none
    backend: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    requested_count: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    pages_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    questions_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    questions_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Short human-readable progress / failure notes, newest last.
    log: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    requested_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()


class BuddyTrendingQuestion(Base):
    __tablename__ = "alan_trending_questions"
    __table_args__ = (
        Index("idx_trending_target", "company_key", "role_key"),
        Index("uq_trending_question", "company_key", "role_key", "question_key", unique=True),
    )

    id: Mapped[str] = uuid_pk()
    company: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(120), nullable=False)
    company_key: Mapped[str] = mapped_column(String(120), nullable=False)
    role_key: Mapped[str] = mapped_column(String(120), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # Normalised text, for de-duplication across runs.
    question_key: Mapped[str] = mapped_column(String(255), nullable=False)
    # coding | system_design | behavioral | technical | domain | other
    round_type: Mapped[str] = mapped_column(String(24), nullable=False, default="other")
    topic: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    # easy | medium | hard | unknown
    difficulty: Mapped[str] = mapped_column(String(12), nullable=False, default="unknown")
    # How many separate pages mentioned it (a rough popularity signal).
    mentions: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # [{"url", "title", "fetchedAt"}]
    sources: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    first_run_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime3, nullable=False)
    # Admin can hide a bad question from mock interviews.
    hidden: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

