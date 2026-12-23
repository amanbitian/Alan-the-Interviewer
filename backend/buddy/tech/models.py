"""Buddy Tech tables.

Problem bank (`tech_problems`, `tech_problem_tests`) mirrors the ACC problem
schema (`dv2_problem` / `dv2_problem_cases`) so problems can be synced later.
Per-session tables hold everything the live interview produces outside the
transcript: sections, code snapshots, test runs, hints, and the scored result.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import DateTime3, MediumText, created_at_col, updated_at_col, uuid_pk

__all__ = [
    "TechProblem",
    "TechProblemTest",
    "BuddyTechSection",
    "BuddyCodeSnapshot",
    "BuddyCodeRun",
    "BuddyTechHint",
    "BuddyTechScore",
    "BuddyTechDecision",
]


class TechProblem(Base):
    __tablename__ = "tech_problems"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # coding | design | behavioral
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="coding")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    constraints: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    examples: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    difficulty: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    topics: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    levels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # Local addition: role families the problem suits (constants.ROLE_FAMILIES);
    # empty = general. Selection prefers a problem tagged for the role.
    roles: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True, default=list)
    # Local addition: the version of the current hidden tests. An interview pins the
    # version it was planned with; an edit adds a new version instead of replacing them.
    tests_version: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    expected_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=25)
    # {"time": "O(n)", "space": "O(n)"}
    optimal_complexity: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    # [{"q", "a", "keywords": [...]}]
    clarifications: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # exactly 4 entries: nudge, direction, concrete, reveal
    hint_ladder: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # [{"id", "spoken", "escalation": 1..3, "expectedAnswer"}]
    follow_ups: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    rubric_anchors: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    pitfalls: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # Function-style harness: {"name": "pair_sum", "params": ["nums", "target"], "compare": "exact"}
    signature: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # {"python": "...", "javascript": "..."}
    starter_code: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    # {"approach", "complexity", "python", "javascript"} — reviewer-only, never sent to the candidate
    reference_solution: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # Design / behavioral: {"requirements": [...], "deepDives": [...], "competency": "..."}
    extra: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # draft | approved | retired — only approved problems are selected
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="approved")
    exposure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()


class TechProblemTest(Base):
    __tablename__ = "tech_problem_tests"
    __table_args__ = (Index("idx_tech_problem_tests_problem", "problem_id", "idx"),)

    id: Mapped[str] = uuid_pk()
    problem_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tech_problems.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Positional arguments, JSON-encoded
    args: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    expected: Mapped[Any] = mapped_column(JSON, nullable=True)
    visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # basic | edge | large | trap
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="basic")
    weight: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=1)
    # Local addition: which version of the problem's tests this row belongs to
    # (TechProblem.tests_version); null = written before versioning.
    version: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)


class BuddyTechSection(Base):
    __tablename__ = "alan_tech_sections"
    __table_args__ = (UniqueConstraint("session_id", "section_id", name="uq_tech_section"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    problem_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    language: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    # {"clarify": seconds, "approach": seconds, ...}
    phase_times: Mapped[dict[str, float]] = mapped_column(JSON, nullable=False, default=dict)
    final_code: Mapped[Optional[str]] = mapped_column(MediumText, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()


class BuddyCodeSnapshot(Base):
    __tablename__ = "alan_code_snapshots"
    __table_args__ = (
        Index("idx_code_snapshots_session", "session_id", "section_id", "seq"),
        # Two concurrent saves used to read the same `max + 1`; the database now
        # refuses the duplicate (added to existing databases by init_db).
        Index("uq_code_snapshots_seq", "session_id", "section_id", "seq", unique=True),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[str] = mapped_column(String(32), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    code: Mapped[str] = mapped_column(MediumText, nullable=False)
    # debounce | run | final | language
    reason: Mapped[str] = mapped_column(String(16), nullable=False, default="debounce")
    chars_added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Largest single paste since the previous snapshot (editor onPaste)
    paste_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    keystrokes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Background observer output for this snapshot (tech_observer), if it ran.
    observer: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = created_at_col()


class BuddyCodeRun(Base):
    __tablename__ = "alan_code_runs"
    __table_args__ = (Index("idx_code_runs_session", "session_id", "section_id"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot_seq: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # visible | hidden
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Weighted pass rate 0..1 (hidden runs use test weights)
    pass_rate: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # compile_error | runtime_error | timeout | None
    error_kind: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    runtime_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = created_at_col()


class BuddyTechHint(Base):
    __tablename__ = "alan_tech_hints"

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[str] = mapped_column(String(32), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    # policy | asked
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    utterance: Mapped[str] = mapped_column(Text, nullable=False)
    penalty: Mapped[float] = mapped_column(Numeric(4, 2), nullable=False, default=0)
    # True when the LLM rewording was rejected and the ladder text was spoken verbatim
    verbatim: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = created_at_col()


class BuddyTechScore(Base):
    __tablename__ = "alan_tech_scores"
    __table_args__ = (Index("idx_tech_scores_session", "session_id"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension: Mapped[str] = mapped_column(String(32), nullable=False)
    llm_score: Mapped[Optional[float]] = mapped_column(Numeric(3, 1), nullable=True)
    final_score: Mapped[float] = mapped_column(Numeric(3, 1), nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # [{"rule": "hidden_tests_cap", "from": 4, "to": 3}]
    adjustments: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = created_at_col()


class BuddyTechDecision(Base):
    __tablename__ = "alan_tech_decisions"

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    target_level: Mapped[str] = mapped_column(String(8), nullable=False)
    weighted_score: Mapped[float] = mapped_column(Numeric(4, 2), nullable=False)
    # strong_hire | hire | lean_hire | lean_no_hire | no_hire
    hire_level: Mapped[str] = mapped_column(String(16), nullable=False)
    dimension_scores: Mapped[dict[str, float]] = mapped_column(JSON, nullable=False, default=dict)
    rules_applied: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # m5_tech_feedback output (reviewerSummary, dimensionNotes, candidateFeedback)
    feedback: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # {"llm": bool, "model": str, "fallbackReason": str|None}
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = created_at_col()
