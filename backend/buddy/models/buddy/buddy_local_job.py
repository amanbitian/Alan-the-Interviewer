"""Local-only durable job queue table (roadmap B3). No TS entity: the hosted
build keeps its jobs in Redis (BullMQ); locally they live next to the data
they act on so a restart loses nothing.

One row per (queue, job_key). `job_key` is the caller's `job_id` when given
(de-duplication, like a BullMQ jobId) and a random key otherwise. A finished
row is reused when the same key is enqueued again.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import CHAR, JSON, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import DateTime3, created_at_col, updated_at_col, uuid_pk


class BuddyLocalJob(Base):
    __tablename__ = "alan_local_jobs"
    __table_args__ = (
        UniqueConstraint("queue", "job_key", name="uq_alan_local_jobs_queue_key"),
        Index("idx_alan_local_jobs_status_next_run", "status", "next_run_at"),
        Index("idx_alan_local_jobs_subject", "queue", "subject_id"),
    )

    id: Mapped[str] = uuid_pk()
    queue: Mapped[str] = mapped_column(String(100), nullable=False)
    job_key: Mapped[str] = mapped_column(String(191), nullable=False)
    # Registered processor name (normally the queue name) or a
    # `module:function` path for an unregistered callable.
    processor: Mapped[str] = mapped_column(String(255), nullable=False)
    # Positional arguments, JSON-encoded (e.g. `[sessionId, rescore]`).
    args: Mapped[Optional[list[Any]]] = mapped_column(JSON, nullable=True)
    # First positional argument when it is a string (the session id for every
    # Buddy queue) — lets the recovery sweep find a session's live job.
    subject_id: Mapped[Optional[str]] = mapped_column(String(191), nullable=True)
    # waiting | active | completed | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="waiting")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    backoff_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    next_run_at: Mapped[datetime] = mapped_column(DateTime3, nullable=False)
    claim_token: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    # `host:pid` of the worker running the job (startup reset of orphans).
    locked_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
