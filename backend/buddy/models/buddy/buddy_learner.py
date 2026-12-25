"""What Buddy remembers about a person who practises (services/buddy/coach/). A profile is a candidate (`user_id`)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import CHAR, JSON, BigInteger, Boolean, Date, DateTime, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import uuid_pk
from buddy.timeutil import utc_now


class BuddyProfile(Base):
    """A name in the picker at the top. No row = an ordinary candidate with the default settings."""

    __tablename__ = "alan_profiles"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    guest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # {"memory": true, "smallTalk": true, "style": "senior", "browserCopied": iso date or null, "words": [...]}
    settings: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    used_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)


class BuddyLearnerEvent(Base):
    """One thing that happened. Never changed: a new score adds an event whose `replaces` names the old one."""

    __tablename__ = "alan_learner_events"
    __table_args__ = (UniqueConstraint("user_id", "event_key", name="uq_learner_event_key"),
                      Index("idx_learner_events_user", "user_id", "happened_at"), Index("idx_learner_events_session", "session_id"))

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_key: Mapped[str] = mapped_column(String(190), nullable=False)       # the same thing twice has the same key
    happened_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)             # answer | practice | lesson | retry | learn
    concept: Mapped[str] = mapped_column(String(60), nullable=False)
    family: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    hints: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    explained: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)   # an explanation, or the solution opened
    transfer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)    # an unseen question on a practised concept
    question: Mapped[str] = mapped_column(String(190), nullable=False, default="")    # bank id, or "text:<hash>"
    question_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="coach")    # learn | coach | real
    quote: Mapped[str] = mapped_column(Text, nullable=False, default="")
    missed: Mapped[list] = mapped_column(JSON, nullable=False, default=list)          # points not proved, core first
    wrong_core: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    session_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    replaces: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)


class BuddyCandidateFact(Base):
    __tablename__ = "alan_candidate_facts"
    __table_args__ = (Index("idx_candidate_facts_user", "user_id"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)             # skill | project | number | story | role
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)           # resume | jd | interview | project | person
    source_line: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="said")   # said | shown | corrected | deleted
    concept: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    session_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)


class BuddyLearnerNote(Base):
    __tablename__ = "alan_learner_notes"
    __table_args__ = (Index("idx_learner_notes_user", "user_id", "kind"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)             # goal | preference | correction | asked | phrase
    text: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)


class BuddyPrepPlan(Base):
    __tablename__ = "alan_prep_plans"
    __table_args__ = (Index("idx_prep_plans_user", "user_id", "status"),)

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")  # active | done | replaced
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    aim: Mapped[dict] = mapped_column(JSON, nullable=False)                   # everything the person told Buddy
    days: Mapped[list] = mapped_column(JSON, nullable=False)                  # the plan, see coach/plan.py
    changes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # [{"at", "why"}]
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    interview_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class BuddyQuestionCheck(Base):
    """What people say about a question. The results of the model checks are in blueprint/banks/labels.json."""

    __tablename__ = "alan_question_checks"
    __table_args__ = (Index("idx_question_checks_question", "question"),)

    id: Mapped[str] = uuid_pk()
    question: Mapped[str] = mapped_column(String(190), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)             # review | report | rating
    verdict: Mapped[str] = mapped_column(String(20), nullable=False, default="")       # would_ask | would_not_ask | bad
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    data: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    user_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    session_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
