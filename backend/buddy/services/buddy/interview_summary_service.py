"""Port of server/services/alan/InterviewSummaryService.ts.

T037 — composes `summary_data` JSON for `alan_interview_summaries`. The
shape mirrors technical-design.md §4.17. Narrative bullets (highlights /
concerns / follow-ups) come from a single LLM call; everything else is
stitched together from existing rows.
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import datetime
from typing import Any, Optional, Sequence, TypedDict

from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy.buddy_interview_summary import BuddyInterviewSummary
from buddy.repositories.buddy import (
    BuddyClaimRepository,
    BuddyContradictionRepository,
    BuddyEvidenceRepository,
    BuddyFinalReportRepository,
    BuddyInterviewSessionRepository,
    BuddyInterviewSummaryRepository,
    BuddyInterviewTurnRepository,
    BuddyRiskFlagRepository,
    BuddyTimelineIssueRepository,
    BuddyTrackScoreRepository,
)
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.json_repair import parse_or_repair_plan_json
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.scoring.m5_aggregator import (
    _JS_WHITESPACE,
    js_number_str,
    js_round,
    js_slice,
    js_to_fixed,
    js_trim,
)
from buddy.services.buddy.types.enums import RecommendedAction, TurnRole

logger = logging.getLogger("buddy.interview_summary_service")


class LlmSummaryNarrative(TypedDict):
    key_highlights: list[str]
    key_concerns: list[str]
    reviewer_followups: list[str]


def _iso(d: Optional[datetime]) -> Optional[str]:
    """JS `Date.toISOString()` for a naive-UTC datetime."""
    if d is None:
        return None
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _js_sum(values: Any) -> float:
    """`arr.reduce((acc, s) => acc + s.score, 0)` — plain left-to-right float
    addition (Python 3.12+ `sum()` compensates, which can differ from JS)."""
    acc: Any = 0
    for v in values:
        acc = acc + v
    return acc


def _js_truthy(v: Any) -> bool:
    """JS `Boolean(v)` — `{}` / `[]` are truthy, NaN is falsy."""
    if v is None or v is False:
        return False
    if isinstance(v, (dict, list)):
        return True
    if isinstance(v, float) and v != v:
        return False
    return bool(v)


def _js_get(obj: Any, key: str) -> Any:
    """`obj?.key` on a JSON value: only plain objects carry named properties
    (strings / arrays / numbers yield `undefined` for these keys)."""
    return obj.get(key) if isinstance(obj, dict) else None


def _js_object_entries(v: Any) -> list[tuple[str, Any]]:
    """`Object.entries(v)` for a JSON value: integer-like keys first ascending,
    then insertion order; arrays / strings enumerate their indices."""
    if isinstance(v, dict):
        ints = sorted(
            (k for k in v if k.isdigit() and k.isascii() and (k == "0" or not k.startswith("0")) and int(k) < 2**32 - 1),
            key=int,
        )
        int_set = set(ints)
        return [(k, v[k]) for k in ints] + [(k, val) for k, val in v.items() if k not in int_set]
    if isinstance(v, list):
        return [(str(i), x) for i, x in enumerate(v)]
    if isinstance(v, str):
        units = v.encode("utf-16-le", "surrogatepass")
        return [
            (str(i), units[2 * i : 2 * i + 2].decode("utf-16-le", "surrogatepass"))
            for i in range(len(units) // 2)
        ]
    return []


# JS regex `\s` (no `u` flag): WhiteSpace + LineTerminator — not Python's `\s`.
_JS_WS_CLASS = "".join(f"\\u{ord(c):04x}" for c in _JS_WHITESPACE)
_RE_NON_ALNUM = re.compile(f"[^a-z0-9{_JS_WS_CLASS}]")
_RE_WS_RUN = re.compile(f"[{_JS_WS_CLASS}]+")


def _domain_interview_type() -> str:
    try:
        from buddy.services.buddy.brain.domain_interview import BUDDY_DOMAIN_INTERVIEW_TYPE

        return BUDDY_DOMAIN_INTERVIEW_TYPE
    except ImportError:  # pragma: no cover - module ported in parallel
        return "domain_expertise_screen"


# Normalise a concern string for substring comparison: lowercase, strip
# punctuation, collapse whitespace, trim. Two strings that differ only by
# case/punctuation/spacing will normalise to the same form.
def normalise_concern(s: str) -> str:
    s = _RE_NON_ALNUM.sub(" ", s.lower())
    return js_trim(_RE_WS_RUN.sub(" ", s))


# Drop entries from `keyConcerns` whose normalised form appears as a
# substring of (or is a substring of) any normalised `trackConcern`. Also
# drops empty strings. Preserves original casing/punctuation of survivors.
def dedupe_key_concerns(key_concerns: list[str], track_concerns: list[str]) -> list[str]:
    norm_track = [n for n in (normalise_concern(t) for t in track_concerns) if n]
    seen: set[str] = set()
    out: list[str] = []
    for raw in key_concerns:
        norm = normalise_concern(raw)
        if not norm:
            continue
        if norm in seen:
            continue
        # Drop if it matches a per-track concern in either direction (so we
        # catch both "X" duplicating "X y z" and the reverse).
        is_dup = any(t == norm or norm in t or t in norm for t in norm_track)
        if is_dup:
            continue
        seen.add(norm)
        out.append(raw)
    return out


def merge_risk_flags(rows: list[dict[str, Any]], summariser: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detector rows first; a summariser flag is appended only when no row with
    the same `flag` already exists, so the list never shows one finding twice."""
    seen = {r["flag"] for r in rows}
    out = list(rows)
    for f in summariser:
        if not _js_truthy(f.get("flag")) or f["flag"] in seen:
            continue
        seen.add(f["flag"])
        out.append(f)
    return out


SNAKE_KEY_CACHE: dict[str, str] = {}


def snake_block(block: dict[str, Any]) -> dict[str, Any]:
    """Top-level camelCase keys → snake_case (the summariser's documented shape)."""
    out: dict[str, Any] = {}
    for k, v in _js_object_entries(block):
        snake = SNAKE_KEY_CACHE.get(k)
        if not snake:
            snake = re.sub(r"([A-Z])", lambda m: f"_{m.group(1).lower()}", k)
            SNAKE_KEY_CACHE[k] = snake
        out[snake] = snake_block(v) if isinstance(v, dict) else v
    return out


def _js_flat_map_concerns(scores: Sequence[Any]) -> list[Any]:
    """`scores.flatMap((s) => s.topConcerns ?? [])` — arrays are flattened one
    level; any other non-null value is kept as a single element."""
    out: list[Any] = []
    for s in scores:
        v = s.top_concerns
        if v is None:
            continue
        if isinstance(v, list):
            out.extend(v)
        else:
            out.append(v)
    return out


class InterviewSummaryService:
    def __init__(self) -> None:
        self.brain = Container.get(BrainLlmClient)
        self.prompt_store = Container.get(PromptStore)
        self.session_repo = BuddyInterviewSessionRepository()
        self.turn_repo = BuddyInterviewTurnRepository()
        self.claim_repo = BuddyClaimRepository()
        self.evidence_repo = BuddyEvidenceRepository()
        self.contradiction_repo = BuddyContradictionRepository()
        self.timeline_issue_repo = BuddyTimelineIssueRepository()
        self.risk_flag_repo = BuddyRiskFlagRepository()
        self.track_score_repo = BuddyTrackScoreRepository()
        self.summary_repo = BuddyInterviewSummaryRepository()
        self.final_report_repo = BuddyFinalReportRepository()

    def generate(self, session_id: str) -> dict[str, Any]:
        started_at = int(time.time() * 1000)
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise Exception(f"Session {session_id} not found")
            turns = self.turn_repo.find_by_session(db, session_id)
            claims = self.claim_repo.find_by_session(db, session_id)
            evidence = self.evidence_repo.find_by_session(db, session_id)
            contradictions = self.contradiction_repo.find_by_session(db, session_id)
            timeline_issues = self.timeline_issue_repo.find_by_session(db, session_id)
            risk_flags = self.risk_flag_repo.find_by(db, session_id=session_id)
            scores = self.track_score_repo.find_by_session(db, session_id)

        # The narrative bullets come from the scoring pipeline's own output
        # whenever it produced them, and only fall back to the standalone
        # `interview_summary` LLM call when it did not.
        #
        #   1. Domain-expertise sessions read the domain report. The
        #      `interview_summary` prompt reasons over résumé claims, evidence rows
        #      and contradictions — none of which a domain interview produces — so
        #      it would describe an authenticity screen that never happened.
        #   2. SC-4.0 general sessions read the M5 summary writer's bullets. That
        #      call has already reasoned over the claim assessments AND the locked
        #      verdict, so its highlights and concerns agree with the dimension
        #      cards and with the routing decision by construction. Re-deriving
        #      them from a second prompt that has seen neither is how the Summary
        #      tab ends up arguing with the cards above it.
        #   3. Everything else (SC-3.0 general sessions) keeps the original call.
        #
        # Each step is one LLM call cheaper than the fallback.
        report_blob = self._final_report_blob(session_id)
        narrative = self._domain_narrative(session, report_blob)
        if narrative is None:
            narrative = self._brain_claim_narrative(report_blob)
        if narrative is None:
            narrative = self._compose_narrative(
                session_id,
                session.track_challenge_id,
                claims,
                evidence,
                contradictions,
                scores,
                turns,
            )

        # Keep one decimal place so 2.86 reads as 2.9 instead of being rounded
        # to 3 and over-stating the mean by half a point.
        mean_score = (
            js_round((_js_sum(s.score for s in scores) / len(scores)) * 10) / 10
            if len(scores) > 0
            else None
        )

        if session.recommended_action == RecommendedAction.PROCEED_TO_NEXT_STAGE.value:
            result = "pass"
        elif session.recommended_action == RecommendedAction.FRAUD_OPS_REVIEW.value:
            result = "fail"
        else:
            result = "manual_review"

        tiered = self._tiered_summary_blocks(report_blob)
        candidate_turns = [t for t in turns if t.role == TurnRole.CANDIDATE.value]

        summary_data: dict[str, Any] = {
            "overview": {
                "candidate_user_id": session.user_id,
                "role_title": session.role_applied,
                "interview_type": session.interview_type,
                "interview_date": _iso(session.started_at),
                "duration_seconds": session.duration_seconds,
                "result": result,
                "recommended_action": session.recommended_action,
                "recommendation_reason": session.recommendation_reason,
                "mean_score": mean_score,
            },
            "integrity_signals": {
                "avg_response_delay_seconds": self._avg_response_delay_seconds(turns),
                "high_severity_contradictions": len(
                    [c for c in contradictions if c.severity == "high"]
                ),
                "high_severity_timeline_issues": len(
                    [i for i in timeline_issues if i.severity == "high"]
                ),
            },
            "key_highlights": narrative["key_highlights"],
            # Dedup against per-track top_concerns so reviewers don't see the same
            # finding 2-3 times across the page. A concern is treated as duplicate
            # if its normalised form matches (or is a substring of) any per-track
            # concern. Empty-string normalisations also drop.
            "key_concerns": dedupe_key_concerns(
                narrative["key_concerns"],
                _js_flat_map_concerns(scores),
            ),
            "reviewer_followups": narrative["reviewer_followups"],
            "track_scores": [
                {
                    "dimension": s.dimension,
                    "score": s.score,
                    "confidence": float(s.confidence) if s.confidence is not None else None,
                    "status": s.status,
                    "summary": s.summary,
                    "top_evidence": s.top_evidence,
                    "top_concerns": s.top_concerns,
                    # SC-3.0 reviewer-card fields. Null on pre-SC-3.0 rows, where the UI
                    # falls back to the score/status badge.
                    "label": s.label,
                    "reason_bullets": s.reason_bullets,
                    "evidence_question": s.evidence_question,
                }
                for s in scores
            ],
            "claims_assessment": [
                {
                    "category": c.category,
                    "claim_text": c.claim_text,
                    "status": c.status,
                    "score": c.score,
                    "confidence": float(c.confidence) if c.confidence is not None else None,
                }
                for c in claims
            ],
            "contradictions": [
                {
                    "type": c.type,
                    "severity": c.severity,
                    "description": c.description,
                    "related_claims": c.related_claim_ids,
                }
                for c in contradictions
            ],
            "timeline_issues": [
                {"type": i.type, "severity": i.severity, "description": i.description}
                for i in timeline_issues
            ],
            # Deterministic detector rows first, then — on an M5 v3 (tiered)
            # session — the summariser's own `risk_flags`, which the brain team's
            # schema maps onto this field. Display-only: these are not
            # `alan_risk_flags` rows, so nothing routes or counts on them.
            "risk_flags": merge_risk_flags(
                [
                    {"flag": r.flag, "severity": r.severity, "detail": r.description}
                    for r in risk_flags
                ],
                tiered["risk_flags"] if tiered is not None else [],
            ),
            "qa_breakdown": [
                {
                    "question_number": i + 1,
                    "question_text": self._find_prior_question(turns, t.sequence_num),
                    "answer_summary": js_slice(t.content_text if t.content_text is not None else "", 0, 400),
                    "classification": t.answer_classification,
                    "started_at": _iso(t.started_at),
                    "ended_at": _iso(t.ended_at),
                    "duration_ms": t.answer_duration_ms,
                }
                for i, t in enumerate(candidate_turns)
            ],
            "transcript": [
                {
                    "sequence": t.sequence_num,
                    "role": t.role,
                    "content": t.content_text,
                    "started_at": _iso(t.started_at),
                }
                for t in turns
            ],
            "audit": {
                "model_version": session.model_version,
                "prompt_version": session.prompt_version,
                "policy_ruleset_id": session.policy_ruleset_id,
                "assessment_version": "1.0",
            },
            # M5 v3 (tiered) only — the summariser's two top-level signal blocks
            # and the reviewer briefing (`location_assessment`,
            # `session_assist_assessment`, `reviewer_notes`). Absent on every other
            # path, so older readers see exactly the keys they always did.
            **(tiered["blocks"] if tiered is not None else {}),
            # M5 v4 (fraud stack) only — the M5 v2.9 reviewer scorecard, verbatim
            # in the snake_case the brain's reviewer UI reads (HOW_REPORT_IS_FED.md).
            # Absent on every session that did not produce one.
            **self._scorecard_block(report_blob),
        }

        with db_session() as db:
            self.summary_repo.delete_by(db, session_id=session_id)
            entity = BuddyInterviewSummary(
                id=str(uuid.uuid4()),
                session_id=session_id,
                summary_data=summary_data,
                generation_ms=int(time.time() * 1000) - started_at,
            )
            self.summary_repo.save(db, entity)
        logger.info("[BuddySummary] persisted summary %s", {"sessionId": session_id})
        return summary_data

    def _scorecard_block(self, blob: Optional[dict[str, Any]]) -> dict[str, Any]:
        """The M5 v2.9 scorecard persisted by `BrainScoringPipeline` under
        `report.scorecard`. Passed through untouched: its keys are already the
        reviewer-UI contract, and `_provenance` names the prompt row that wrote it."""
        scorecard = blob.get("scorecard") if isinstance(blob, dict) else None
        # `scorecard && typeof scorecard === 'object'` — any non-null object
        # (arrays included, even empty ones) passes.
        return {"scorecard": scorecard} if isinstance(scorecard, (dict, list)) else {}

    def _final_report_blob(self, session_id: str) -> Optional[dict[str, Any]]:
        """`alan_final_reports.report` for a session, or None when absent."""
        with db_session() as db:
            final_report = self.final_report_repo.find_by_session(db, session_id)
        blob = final_report.report if final_report is not None else None
        # TS keeps any object (incl. `{}` and arrays); arrays carry none of the
        # keys read below, so they behave exactly like null downstream.
        return blob if isinstance(blob, dict) else None

    def _brain_claim_narrative(self, blob: Optional[dict[str, Any]]) -> Optional[LlmSummaryNarrative]:
        """Narrative bullets written by the SC-4.0 M5 summary writer, persisted on
        the report blob by `BrainScoringPipeline`. None on every other path — a
        domain session, an SC-3.0 session, or an SC-4.0 session whose call 2
        failed and left only claim-derived bullets (those are still written, so
        this returns them; the pipeline's own fallback is the source)."""
        narrative = _js_get(blob, "summaryNarrative")
        if not _js_truthy(narrative):
            return None

        def strings(value: Any) -> list[str]:
            return (
                [v for v in value if isinstance(v, str) and js_trim(v)]
                if isinstance(value, list)
                else []
            )

        return {
            "key_highlights": strings(_js_get(narrative, "keyHighlights")),
            "key_concerns": strings(_js_get(narrative, "keyConcerns")),
            "reviewer_followups": strings(_js_get(narrative, "reviewerFollowups")),
        }

    def _tiered_summary_blocks(self, blob: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        """The M5 v3 summariser's extra blocks, persisted by `BrainScoringPipeline`
        under `report.m5Summary`. Keys are emitted in the summariser's own
        snake_case so `summary_data` reads the way the brain team's
        SUMMARIZER_SCHEMA.md documents it. None on every non-tiered session.

        Returns `{"blocks": {...}, "risk_flags": [{flag, severity, detail}]}`."""
        m5 = _js_get(blob, "m5Summary")
        if not _js_truthy(m5) or not isinstance(m5, (dict, list)):
            return None
        blocks: dict[str, Any] = {}
        if _js_truthy(_js_get(m5, "locationAssessment")):
            blocks["location_assessment"] = snake_block(m5["locationAssessment"])
        if _js_truthy(_js_get(m5, "sessionAssistAssessment")):
            blocks["session_assist_assessment"] = snake_block(m5["sessionAssistAssessment"])
        reviewer_notes = _js_get(m5, "reviewerNotes")
        if isinstance(reviewer_notes, str) and reviewer_notes:
            blocks["reviewer_notes"] = reviewer_notes
        raw_flags = _js_get(m5, "riskFlags")
        risk_flags = (
            [
                {
                    "flag": f["flag"],
                    "severity": f.get("severity") if _js_truthy(f.get("severity")) else "medium",
                    "detail": f.get("detail") if _js_truthy(f.get("detail")) else "",
                }
                for f in raw_flags
                if f and isinstance(f, dict) and isinstance(f.get("flag"), str)
            ]
            if isinstance(raw_flags, list)
            else []
        )
        return {"blocks": blocks, "risk_flags": risk_flags}

    def _domain_narrative(self, session: Any, blob: Optional[dict[str, Any]]) -> Optional[LlmSummaryNarrative]:
        """Narrative bullets for a domain-expertise session, read straight off the
        persisted domain report. Returns None for a general-track session, or when
        the report is missing / not a domain report — the caller then falls back to
        the next source."""
        if session.interview_type != _domain_interview_type():
            return None
        assessment = _js_get(blob, "domainAssessment")
        if not _js_truthy(assessment):
            return None
        top_concerns = _js_get(assessment, "topConcerns")
        if top_concerns is None:
            concerns: list[Any] = []
        elif isinstance(top_concerns, list):
            concerns = list(top_concerns)
        elif isinstance(top_concerns, str):
            concerns = list(top_concerns)  # spread of a string iterates code points
        else:
            raise TypeError("topConcerns is not iterable")  # `[...x]` on a non-iterable
        decision_reason = _js_get(assessment, "decisionReason")
        if len(concerns) == 0 and _js_truthy(decision_reason):
            concerns.append(decision_reason)
        top_strengths = _js_get(assessment, "topStrengths")
        return {
            "key_highlights": top_strengths if top_strengths is not None else [],
            "key_concerns": concerns,
            # The domain rubric has no reviewer-followup track: the decision is a
            # hire/no-hire on evidence already gathered, not a list of open threads.
            "reviewer_followups": [],
        }

    def _compose_narrative(
        self,
        session_id: str,
        track_challenge_id: Optional[int],
        claims: Sequence[Any],
        evidence: Sequence[Any],
        contradictions: Sequence[Any],
        scores: Sequence[Any],
        turns: Sequence[Any],
    ) -> LlmSummaryNarrative:
        # `.sort((a, b) => b.strength - a.strength)` — stable, ties keep order.
        top_evidence = sorted(evidence, key=lambda e: -e.strength)[:20]
        user_prompt = "\n".join(
            [
                "Claims (sample):",
                "\n".join(f"{c.claim_id} [{c.category}]: {c.claim_text}" for c in claims[:20]),
                "",
                "Evidence (top by strength):",
                "\n".join(
                    f"{e.evidence_id} [{e.direction}/{js_number_str(e.strength)}] → {e.claim_id}: {e.snippet}"
                    for e in top_evidence
                ),
                "",
                "Contradictions:",
                "\n".join(f"[{c.severity}] {c.description}" for c in contradictions),
                "",
                "Track scores:",
                "\n".join(f"{s.dimension}={js_number_str(s.score)}: {s.summary}" for s in scores),
            ]
        )
        try:
            cfg = self.prompt_store.get_system_prompt_with_model(
                "interview_summary", track_challenge_id
            )
            result = self.brain.call(
                BrainCallArgs(
                    model=cfg.modelName,
                    system=cfg.content,
                    user=user_prompt,
                    maxTokens=1024,
                    temperature=0.4,
                    sessionId=session_id,
                    callType="interview_summary",
                    promptId=cfg.promptId,
                )
            )
            parsed = parse_or_repair_plan_json(result.text)
            if parsed is None:
                raise Exception("unparseable summary JSON")
            data = parsed["value"] if isinstance(parsed["value"], dict) else {}
            return {
                "key_highlights": data["key_highlights"]
                if isinstance(data.get("key_highlights"), list)
                else [],
                "key_concerns": data["key_concerns"]
                if isinstance(data.get("key_concerns"), list)
                else [],
                "reviewer_followups": data["reviewer_followups"]
                if isinstance(data.get("reviewer_followups"), list)
                else [],
            }
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddySummary] narrative LLM failed, returning empty arrays %s",
                {"error": str(err)},
            )
            return {"key_highlights": [], "key_concerns": [], "reviewer_followups": []}

    def _avg_response_delay_seconds(self, turns: Sequence[Any]) -> Optional[float]:
        candidate_turns = [t for t in turns if t.role == TurnRole.CANDIDATE.value]
        valid = [
            t.response_start_latency_ms
            for t in candidate_turns
            if isinstance(t.response_start_latency_ms, (int, float))
            and not isinstance(t.response_start_latency_ms, bool)
        ]
        if len(valid) == 0:
            return None
        # `parseFloat((sum / n / 1000).toFixed(2))` — toFixed rounds exact halves
        # away from zero (0.125 → "0.13"); Python's format() would give "0.12".
        return float(js_to_fixed(_js_sum(valid) / len(valid) / 1000, 2))

    def _find_prior_question(self, turns: Sequence[Any], candidate_seq: int) -> Optional[str]:
        prior = sorted(
            (
                t
                for t in turns
                if t.role == TurnRole.INTERVIEWER.value and t.sequence_num < candidate_seq
            ),
            key=lambda t: t.sequence_num,
            reverse=True,
        )
        return prior[0].content_text if prior else None

