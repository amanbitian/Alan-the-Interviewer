from __future__ import annotations

import enum
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Optional, TypedDict

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, updated_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BrainStageState(str, enum.Enum):
    PRIMARY = "primary"
    BRANCH = "branch"
    DYNAMIC = "dynamic"


# pv2.4 conversational mode (answer-plus-wait state machine).
#   waitingForAnswer          — a question is open; normal turn flow.
#   waitingAfterAnsweredPause — candidate answered AND asked Buddy to wait (M4
#     nqc=yes + isWait=true). The next question was peeked and stored in
#     `pending_next_question_text`; the next candidate turn speaks it.
#   readyToSpeakNext          — reserved (pv2.4 handoff enum; unused).
BuddyBrainMode = Literal["waitingForAnswer", "waitingAfterAnsweredPause", "readyToSpeakNext"]


class ConcernEntry(TypedDict):
    stageId: str
    classification: str
    importance: Literal["high", "medium", "low"]
    text: str
    createdAt: str  # ISO


class BuddyInterviewState(Base):
    """Brain orchestrator state, persisted between turns. Each candidate utterance
    is a separate request, so the state machine is serialized into this row and
    re-hydrated on every turn (mirrors the Python brain's `InterviewOrchestrator`:
    stage_idx, stage_state, pending_branch, _followup_per_stage,
    _global_followup_count, _denied_targets, concerns, process_log).

    Update is atomic per turn (single transaction with the candidate +
    interviewer turn writes).
    """

    __tablename__ = "alan_interview_states"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_state_session"),
        Index("idx_state_session", "session_id", "updated_at"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")

    stage_idx: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default="0")
    # BrainStageState value.
    stage_state: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=BrainStageState.PRIMARY.value,
        server_default=BrainStageState.PRIMARY.value,
    )
    pending_branch: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    # {stage_id: count} — enforces eval_config.max_followups_per_claim.
    followup_per_stage: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    global_followup_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    # Employer claims the candidate categorically denied.
    denied_targets: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    # Accumulated reviewer-visible concerns (list[ConcernEntry]). Surfaced in the
    # admin Brain State panel; not read by runtime branching or scoring.
    concerns: Mapped[list[ConcernEntry]] = mapped_column(JSON, nullable=False)
    # Audit trail of every step + inputs/outputs (capped ~256KB).
    process_log: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    # pv2.2 BC-032 — per-stage ordered list of M4 classifications; passed to
    # dynamic follow-up at depth 3+ so it does not re-probe covered ground.
    classification_chain: Mapped[Optional[dict[str, list[str]]]] = mapped_column(JSON, nullable=True)
    # pv2.0 BC-018 — stage IDs that already produced a persistent-deflection
    # concern (JSON array used as a set); prevents re-logging.
    persistent_deflection_logged: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    # pv2.2 BC-032 — latch so the opening identity-mismatch override fires once.
    opening_mismatch_handled: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    # ── pv2.4 answer-plus-wait state machine ───────────────────────────────
    # (opening_reask_count intentionally skipped: tracked via
    # followup_per_stage['opening'].)
    # BuddyBrainMode; drives the answer+wait hold/resume flow.
    mode: Mapped[str] = mapped_column(
        String(40), nullable=False, default="waitingForAnswer", server_default="waitingForAnswer"
    )
    # Exact currently-open question (bare text, pre-acknowledgement); passed to
    # M4 as `activeQuestionText` so repeat/resume/redirect re-pose the real question.
    active_question_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Next question (or closing sign-off) peeked during an answer+wait turn;
    # spoken verbatim on the resume turn, then cleared.
    pending_next_question_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 1 when M4 returned nqc=yes on the active question and no new question has
    # been spoken yet. Passed to M4 as `previousQuestionAnswered`.
    previous_question_answered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Consecutive META turns (nqc=no). Reset on any real answer.
    consecutive_meta_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    # Consecutive wait/pause META turns. Informational for now.
    consecutive_pause_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    # Consecutive off-topic deflections; passed to M4 as `consecutiveOffTopicCount`.
    consecutive_off_topic_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )

    # ── pv2.6 memory + closing Case-4 state machine ────────────────────────
    # Consecutive protected-topic deflections (personal/political/religion/
    # gender/identity) for the same active question. DISTINCT from the off-topic
    # counter. Passed to M4 PRE-increment (prior turns only) so its "count >= 2
    # AND current turn is another deflection" 3-strike rule reads correctly.
    # Reset on any real answer and on a meta stage-skip.
    consecutive_protected_topic_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    # META holds consumed on the closing stage. On the 2nd hold
    # `force_close_after_next_answer` latches.
    closing_meta_turns: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    # Latched when closing_meta_turns hits its cap: the next candidate turn is
    # still evaluated and recorded, then closingMessage is spoken and the
    # interview completes regardless of M4's output.
    force_close_after_next_answer: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Latched once per interview when an acknowledgement verbally referenced a
    # prior candidate mention. Passed to M4 as `recallAwareAcknowledgementUsed`.
    recall_aware_ack_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Deduped tech terms / employers / metric phrases from every answer so far
    # (MentionsExtractor); rendered into the `mentionsBlock` on every M4 call.
    prior_candidate_mentions: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    # Topics already answered or skipped; passed to M4 as `coveredTopics`.
    covered_topics: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)

    # Domain track — ruled-out tools + replacements and confirmed tools:
    # {ruledOut: {<normalisedToolKey>: {jobTool, replacement, stageId}},
    #  confirmedTools: [str]} (see brain/DomainToolRuleout). Makes a ruleout
    # stick across turns. NULL on general-track sessions.
    tool_state: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    # M4 v13 — per-session acknowledgement rhythm (which ack shapes fired, which
    # connector openers / short nods were spoken; session CAP + gap rules).
    # Shape: brain/M4V13AckPlanner `M4V13AckState`. NULL until the first
    # general-track M4 turn.
    ack_state: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    # Buddy Tech — section/phase/problem/hints/runs/observer state of a
    # technical interview (shape: buddy.tech.state). NULL on general and
    # domain sessions.
    tech_state: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
