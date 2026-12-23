"""Port of server/services/alan/DomainScoringPipeline.ts.

Post-session scoring for the domain-expertise track.

The sibling of BrainScoringPipeline, not a branch inside it: the two share
no inputs (no identity/liveness integrity, no contradictions, no résumé claim
graph) and no output schema (four competency ratings and a hire/no-hire, not
seven authenticity dimensions and a fraud verdict). Folding both into one
class would mean every step guarded by the same `if (domain)`.

Pipeline:
  1. Load plan + turns + M4 verdicts
  2. Count the two mechanical must-have signals off the M4 verdicts
  3. Run M5 domain (one LLM call)
  4. Re-derive the decision deterministically — the LLM's own is kept only
     as a drift signal
  5. Persist: final report, track scores, risk flags, session routing

Idempotent at the persistence layer (delete + replace per session).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import os
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, Sequence

from sqlalchemy import delete, select

from buddy.config import get_properties
from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy import (
    BuddyFinalReport,
    BuddyInterviewPlan,
    BuddyInterviewSession,
    BuddyInterviewState,
    BuddyInterviewTurn,
    BuddyRiskFlag,
    BuddyTrackScore,
    BuddyTurnEvaluation,
)
from buddy.services.buddy.brain.prompts.version import SCORER_PROMPT_VERSION
from buddy.services.buddy.brain.scoring.m5_aggregator import js_trim
from buddy.services.buddy.types.enums import (
    ClaimStatus,
    RecommendedAction,
    Severity,
    TrackDimension,
    TurnRole,
)

logger = logging.getLogger("buddy.domain_scoring_pipeline")

# Rating label → the legacy `alan_track_scores.status` ENUM (NOT NULL).
LABEL_TO_DB_STATUS: dict[str, ClaimStatus] = {
    "PASS": ClaimStatus.LIKELY_TRUE,
    "UNCERTAIN": ClaimStatus.UNCLEAR,
    "CONCERNING": ClaimStatus.INCONSISTENT,
}

# Same 5/3/2 projection the SC-3.0 dimensions use, so mean_score stays comparable.
LABEL_TO_LEGACY_SCORE: dict[str, int] = {
    "PASS": 5,
    "UNCERTAIN": 3,
    "CONCERNING": 2,
}

DIMENSION_TO_DB: dict[str, TrackDimension] = {
    "applicationProficiency": TrackDimension.APPLICATION_PROFICIENCY,
    "workflowExecution": TrackDimension.WORKFLOW_EXECUTION,
    "systematicDecomposition": TrackDimension.SYSTEMATIC_DECOMPOSITION,
    "outputAndVerification": TrackDimension.OUTPUT_AND_VERIFICATION,
}

# `alan_final_reports.schema_version` for a domain report.
DOMAIN_REPORT_SCHEMA_VERSION = "domain-1.0"


def _job_description_for(session: Any) -> Optional[str]:
    """Local addition: the session's job description text (the same lookup the
    general scoring pipeline uses), or None. Never raises."""
    try:
        from buddy.models.platform import Dv2ChallengeSubmit
        from buddy.services.buddy.brain_scoring_pipeline import BrainScoringPipeline

        with db_session() as s:
            submit = s.scalars(
                select(Dv2ChallengeSubmit).where(Dv2ChallengeSubmit.submit_id == session.submit_id)
            ).first()
            job_id = submit.job_id if submit is not None else None
        return BrainScoringPipeline._find_summarised_description_by_job_id(job_id) if job_id is not None else None
    except Exception as err:  # noqa: BLE001
        logger.warning("[DomainScoringPipeline] job description lookup failed %s", {"error": str(err)})
        return None


def _apply_job_years(policy: dict, job_description: Optional[str]) -> dict:
    """Local addition: when the challenge did not set the experience bar
    itself, it follows the job description — on at the stated minimum when the
    job states one, off when it does not."""
    from buddy.services.buddy.brain.domain_interview import years_required_by_job

    dq = (policy or {}).get("auto_disqualifiers") or {}
    years_rule = dq.get("under_five_years_experience") or {}
    if years_rule.get("explicit"):
        return policy
    years = years_required_by_job(job_description)
    return {
        **policy,
        "auto_disqualifiers": {
            **dq,
            "under_five_years_experience": {
                **years_rule,
                "enabled": years is not None,
                "threshold_years": years if years is not None else years_rule.get("threshold_years", 5),
            },
        },
    }


def _nn(*values: Any) -> Any:
    """JS `a ?? b ?? c` — the first value that is not None."""
    for v in values:
        if v is not None:
            return v
    return None


def _role_value(role: Any) -> Any:
    return role.value if hasattr(role, "value") else role


class DomainScoringPipeline:
    def __init__(self) -> None:
        self._scorer = None
        self._domain_track = None
        self._mp = None

    # Lazily resolved collaborators (TypeDI constructor injection in TS).
    @property
    def scorer(self):
        if self._scorer is None:
            from buddy.services.buddy.brain.domain_scorer import DomainScorer

            self._scorer = Container.get(DomainScorer)
        return self._scorer

    @property
    def domain_track(self):
        if self._domain_track is None:
            from buddy.services.buddy.domain_track_resolver import DomainTrackResolver

            self._domain_track = Container.get(DomainTrackResolver)
        return self._domain_track

    @property
    def mp(self):
        if self._mp is None:
            from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService

            self._mp = Container.get(BuddyMixpanelService)
        return self._mp

    def run(self, session_id: str) -> None:
        """Run domain scoring for a session. Throws on hard failure."""
        from buddy.services.buddy.brain.domain_interview import DEFAULT_DOMAIN_HIRING_POLICY
        from buddy.services.buddy.brain.domain_tool_ruleout import (
            summarise_tool_coverage,
            tool_state_from_json,
        )
        from buddy.services.buddy.brain.types.domain_score import (
            count_evidence,
            recompute_domain_decision,
        )

        with db_session() as s:
            session = s.get(BuddyInterviewSession, session_id)
        if not session:
            raise Exception(f"[DomainScoringPipeline] session not found: {session_id}")

        context = self.domain_track.resolve_for_session(
            session.interview_type, session.track_challenge_id
        )
        # A session stamped domain whose challenge config has since been cleared
        # still gets scored on the domain rubric — the interview that happened is
        # the one being scored. Only the policy falls back to the default.
        hiring_policy = _nn((context or {}).get("hiringPolicy"), DEFAULT_DOMAIN_HIRING_POLICY)
        if get_properties().improved:
            hiring_policy = _apply_job_years(hiring_policy, _job_description_for(session))

        with db_session() as s:
            plan = s.scalars(
                select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id)
            ).first()
            turns = list(
                s.scalars(
                    select(BuddyInterviewTurn)
                    .where(BuddyInterviewTurn.session_id == session_id)
                    .order_by(BuddyInterviewTurn.sequence_num.asc())
                ).all()
            )
            evaluations = list(
                s.scalars(
                    select(BuddyTurnEvaluation)
                    .where(BuddyTurnEvaluation.session_id == session_id)
                    .order_by(BuddyTurnEvaluation.created_at.asc())
                ).all()
            )
            state = s.scalars(
                select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id)
            ).first()

        # A domain session can still end up on the deterministic scaffold plan when
        # M1 domain failed after retries: plan generation is marked FAILED, but the
        # candidate gate only blocks on QUEUED/RUNNING, so the interview runs on
        # three generic stages. Scoring that against the domain rubric is the least
        # wrong option available (the must-have signals will not be met, so it
        # lands in recruiter review rather than auto-passing) — but the reviewer
        # has to be able to see that is what happened.
        plan_was_scaffold = plan is not None and plan.is_scaffold == 1
        if plan_was_scaffold:
            logger.warning(
                "[DomainScoringPipeline] scoring a domain session whose plan fell back "
                "to the scaffold; the transcript is not the 17-stage domain script %s",
                {"sessionId": session_id},
            )

        plan_json: dict[str, Any] = (plan.plan_json if plan is not None else None) or {}
        if not isinstance(plan_json, dict):
            plan_json = {}
        plan_stages: list[dict[str, Any]] = (
            plan_json.get("stages") if isinstance(plan_json.get("stages"), list) else []
        )
        session_meta = plan_json.get("sessionMeta") or {}
        if not isinstance(session_meta, dict):
            session_meta = {}
        ctx = context or {}
        domain = _nn(ctx.get("domain"), as_string(session_meta.get("domain")), "the candidate domain")
        # M5 v3 takes one `application` string ("echo from M1"), so a multi-app
        # anchor set is named as a list. The must-have it grades is "hands-on
        # familiarity with the application" — on a three-app job that question is
        # about all three, and passing only the first would quietly narrow it.
        # The PLAN's anchor set wins over the challenge config for the same reason
        # the orchestrator trusts it: M1 selected it, and it is what was asked.
        raw_apps = session_meta.get("applications")
        plan_applications = (
            [a for a in ((app.strip() if isinstance(app, str) else "") for app in raw_apps) if len(a) > 0]
            if isinstance(raw_apps, list)
            else []
        )
        if plan_applications:
            applications = plan_applications
        elif ctx.get("applications"):
            applications = list(ctx["applications"])
        else:
            single = _nn(as_string(session_meta.get("application")), ctx.get("application"), "")
            applications = [app for app in [single] if len(app) > 0]
        application = ", ".join(applications) or "the application"

        # Which of the job's tools the candidate ruled out over the interview. The
        # orchestrator wrote this per turn; scoring reads it back rather than
        # re-deriving it from the transcript, so the rubric and the questions that
        # were actually asked cannot disagree about what happened.
        tool_coverage = summarise_tool_coverage(
            plan_stages, tool_state_from_json(state.tool_state if state is not None else None)
        )
        if len(tool_coverage["ruledOutTools"]) > 0:
            logger.info(
                "[DomainScoringPipeline] scoring a session with ruled-out job tools %s",
                {
                    "sessionId": session_id,
                    "jobTools": tool_coverage["jobTools"],
                    "ruledOutTools": tool_coverage["ruledOutTools"],
                    "confirmedTools": tool_coverage["confirmedTools"],
                    "allJobToolsRuledOut": tool_coverage["allJobToolsRuledOut"],
                },
            )

        claim_assessments = build_claim_assessments(evaluations)
        counters: dict[str, Any] = {
            **count_evidence(claim_assessments, hiring_policy),
            "toolCoverage": tool_coverage,
        }

        from buddy.services.buddy.brain.question_bank import is_bank_plan as _is_bank_plan

        skip_m5 = _is_bank_plan(plan_json) and get_properties().improved and \
            os.environ.get("BUDDY_BANK_SKIP_M5", "true").strip().lower() not in ("0", "false", "no", "off")
        scored = _bank_m5_stub() if skip_m5 else self.scorer.score(
            {
                "sessionId": session_id,
                "talentId": str(session.user_id) if session.user_id is not None else None,
                "domain": domain,
                "application": application,
                "planStages": trim_plan_stages(plan_stages),
                "transcript": [
                    t
                    for t in (
                        {
                            "role": "interviewer"
                            if _role_value(turn.role) == TurnRole.INTERVIEWER.value
                            else "candidate",
                            "content": js_trim(_nn(turn.content_text, "")),
                        }
                        for turn in turns
                    )
                    # Silence turns are persisted with empty text; sending them as blank
                    # "candidate:" lines makes the transcript read as if the candidate
                    # stonewalled repeatedly.
                    if len(t["content"]) > 0
                ],
                "claimAssessments": claim_assessments,
                "hiringPolicy": hiring_policy,
                "trackChallengeId": session.track_challenge_id,
            }
        )

        m5 = scored["m5"]
        llm_decision = m5["decision"]
        # Mutates m5's signal blocks in place with the policy-forced values, so the
        # persisted report and the decision cannot tell different stories.
        decision = recompute_domain_decision(m5, hiring_policy, counters)
        bank_summary = None
        from buddy.services.buddy.brain import what_if
        from buddy.services.buddy.brain.question_bank import bank_decision, dropped_stages, is_bank_plan, stage_scores

        if is_bank_plan(plan_json):
            # Recruiter question bank: the tool-proficiency must-haves do not apply,
            # so the verdict is the mean of Buddy's own 1-5 answer scores per question.
            answers = self._bank_answers(plan_json, turns, evaluations)
            rescored = self._rescore_bank_answers(session_id, plan_json, answers)
            live_stages = stage_scores(plan_json, [(a["stageId"], a["live"], a["direct"]) for a in answers if not a["whatIf"]])
            per_stage = stage_scores(plan_json, [(a["stageId"], a["score"], a["direct"]) for a in answers if not a["whatIf"]])
            for stage, live in zip(per_stage, live_stages):
                stage["liveScore"] = live.get("score")
                stage["answers"] = [{k: a.get(k) for k in ("turn", "direct", "whatIf", "live", "background", "score",
                                                           "checklist")}
                                    for a in answers if a["stageId"] == stage["stageId"]]
            dropped = dropped_stages(plan_json, state.process_log if state is not None else None)
            for stage in per_stage:
                if stage["score"] is None and stage["stageId"] in dropped:
                    stage["leftOut"] = True
            decision = bank_decision(per_stage, dropped)
            bank_summary = {"score": decision.get("score"), "questions": per_stage,
                            "scoredBy": "live judge + background model" if rescored else "live judge"}
            if any(a["whatIf"] for a in answers):
                from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

                bank_summary["whatIfs"] = what_if.results(Container.get(BrainLlmClient), answers, session_id)
            # How far the live judge (which hears the whole conversation) sat above
            # the background model (question and answer only) in this interview.
            # Eval workbook: median +0.3, top tenth above +0.66.
            leans = [a["live"] - a["background"] for a in answers
                     if a["direct"] and a["live"] is not None and a["background"] is not None]
            if leans:
                bank_summary["liveLean"] = round(sum(leans) / len(leans), 2)
        if decision["decision"] != llm_decision and not skip_m5:
            logger.warning(
                "[DomainScoringPipeline] M5 domain decision differs from the deterministic "
                "rule; the deterministic decision ships %s",
                {
                    "sessionId": session_id,
                    "llmDecision": llm_decision,
                    "deterministicDecision": decision["decision"],
                    "deterministicReason": decision["reason"],
                    "appliedRules": decision.get("appliedRules"),
                },
            )

        report = compose_domain_report(
            {
                "m5": m5,
                "decision": decision,
                "llmDecision": llm_decision,
                "domain": domain,
                "application": application,
                "hiringPolicy": hiring_policy,
                "counters": counters,
                "planWasScaffold": plan_was_scaffold,
            }
        )
        if bank_summary is not None:
            report["questionBank"] = bank_summary
            # The M5 rationale grades the tool-proficiency rubric, which a bank
            # interview does not use: lead with the score-based reason and the
            # weakest and strongest competencies instead.
            qs = [q for q in bank_summary["questions"] if q.get("score") is not None]
            weak = [f"{q['competency']} ({q['score']:g})" for q in sorted(qs, key=lambda q: q["score"])[:3] if q["score"] <= 2]
            strong = [f"{q['competency']} ({q['score']:g})" for q in sorted(qs, key=lambda q: -q["score"])[:3] if q["score"] >= 4]
            report["finalVerdictReasonBullets"] = [decision["reason"]] + (
                [f"Weakest: {', '.join(weak)}"] if weak else []) + ([f"Strongest: {', '.join(strong)}"] if strong else [])
            # How the good answers held up when one condition changed. Reported,
            # never scored: the recruiter weighs it.
            what_ifs = [w for w in bank_summary.get("whatIfs") or [] if w["handled"]]
            if what_ifs:
                names = {q["stageId"]: q.get("competency") or q.get("question") for q in bank_summary["questions"]}
                weak_on = [f"{names.get(w['stageId'])} ({'partly' if w['handled'] == 'partly' else 'did not adapt'})"
                           for w in what_ifs if w["handled"] != "yes"]
                report["finalVerdictReasonBullets"].append(
                    f"Good answers tested with a changed condition: adapted on {len(what_ifs) - len(weak_on)} of "
                    f"{len(what_ifs)}" + (f"; {', '.join(weak_on)}" if weak_on else "") + " (not part of the score)")
            if skip_m5:
                # Per-competency cards from the question scores replace the
                # tool-proficiency dimensions, which this interview did not test.
                report["trackScores"] = {
                    q["stageId"]: {"label": "PASS" if q["score"] >= 4 else "UNCERTAIN" if q["score"] >= 3 else "CONCERNING",
                                   "rating": f"{q['score']:g} / 5", "reasonBullets": [q.get("competency") or ""] + _missed(q),
                                   "evidenceQuestion": q.get("question")}
                    for q in qs}
                report["flaggedConcerns"] = [f"Weak answer ({q['score']:g}/5): {q.get('competency')}"
                                             for q in sorted(qs, key=lambda q: q["score"]) if q["score"] <= 2]
                lean = bank_summary.get("liveLean")
                if lean is not None and lean > 0.8:
                    report["flaggedConcerns"].insert(0, (
                        f"The live judge scored this interview {lean:+.2f} above the independent review on average "
                        "(typical: +0.3); earlier answers may have coloured later scores. The final scores lean on "
                        "the independent review, but a closer look is worthwhile."))
                report["domainAssessment"] = {**(report.get("domainAssessment") or {}),
                                              "note": "Question-bank interview: scored per question; the tool rubric was not run."}
            if decision.get("borderline"):
                # A pass just above the bar: the verdict stays PASS, but a
                # recruiter confirms it before the candidate moves on.
                report["routingDecision"] = "recruiterReview"
                report["questionBank"]["borderline"] = True
        routing = "review" if bank_summary is not None and decision.get("borderline") else decision["decision"]

        self._persist_final_report(session_id, report)
        if not skip_m5:  # a bank interview has no tool-dimension ratings to store
            self._persist_track_scores(session_id, m5, turns, evaluations)
            self._persist_risk_flags(session_id, m5)
        self._persist_routing(session, routing, report)

        self.mp.track(
            "alan_domain_scored",
            session_id,
            {
                "decision": decision["decision"],
                "decision_reason": decision["reason"],
                "llm_decision": llm_decision,
                "decision_drift": decision["decision"] != llm_decision,
                "domain": domain,
                "application": application,
                "auto_dq_triggered": m5["autoDisqualifiers"]["anyTriggered"],
                "must_haves_present": m5["mustHaveSignals"]["allPresent"],
                "insufficient_on_core_stages": counters.get("insufficientOnCoreStages"),
                "m5_input_tokens": scored["inputTokens"],
                "m5_output_tokens": scored["outputTokens"],
                "scorer_prompt_version": _nn(session.scorer_prompt_version, SCORER_PROMPT_VERSION),
            },
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Persistence
    # ─────────────────────────────────────────────────────────────────────────

    def _persist_final_report(self, session_id: str, report: dict[str, Any]) -> None:
        with db_session() as s:
            existing = s.scalars(
                select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)
            ).first()
            if existing is not None:
                existing.report = report
                existing.schema_version = DOMAIN_REPORT_SCHEMA_VERSION
                existing.generated_at = utc_now()
                return
            s.add(
                BuddyFinalReport(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    schema_version=DOMAIN_REPORT_SCHEMA_VERSION,
                    report=report,
                    generated_at=utc_now(),
                )
            )

    def _persist_track_scores(
        self,
        session_id: str,
        m5: dict[str, Any],
        turns: Sequence[Any],
        evaluations: Sequence[Any],
    ) -> None:
        """One row per rated dimension, so the reviewer Summary tab, the mean
        score and the PDF keep working for a domain session.

        Best-effort on purpose: in the hosted MySQL schema
        `alan_track_scores.dimension` is an ENUM, and these four values arrive
        with a migration. If the code reaches an environment before the ALTER
        does, the insert fails — and failing the whole scoring run over the
        dimension CARDS would throw away the report, the verdict and the
        routing, which are all already computed and persisted."""
        from buddy.services.buddy.brain.domain_interview import DOMAIN_DIMENSIONS
        from buddy.services.buddy.brain.types.domain_score import RATING_TO_LABEL

        try:
            # TS: `trackScoreRepo.delete` auto-commits on its own, before the
            # rows are built and saved — a failed insert leaves the old rows gone.
            with db_session() as s:
                s.execute(delete(BuddyTrackScore).where(BuddyTrackScore.session_id == session_id))
            with db_session() as s:
                for dim in DOMAIN_DIMENSIONS:
                    entry = m5["dimensions"][dim]
                    label = RATING_TO_LABEL[entry["rating"]]
                    dim_stages = stages_for_dimension(dim)
                    quotes = [
                        q["quote"]
                        for q in (m5.get("notableTranscriptQuotes") or [])
                        if q.get("stage") in dim_stages
                    ]
                    quotes = [q for q in quotes if len(js_trim(q)) > 0]
                    s.add(
                        BuddyTrackScore(
                            id=str(uuid.uuid4()),
                            session_id=session_id,
                            dimension=DIMENSION_TO_DB[dim].value,
                            status=LABEL_TO_DB_STATUS[label].value,
                            score=LABEL_TO_LEGACY_SCORE[label],
                            # The domain rubric has no per-dimension confidence; record neutral.
                            confidence=Decimal(f"{0.5:.3f}"),
                            summary=entry["reasoning"],
                            top_evidence=quotes,
                            top_concerns=[entry["reasoning"]] if label == "CONCERNING" else [],
                            label=label,
                            reason_bullets=[entry["reasoning"]],
                            evidence_question=first_question_for_dimension(dim, turns, evaluations),
                        )
                    )
        except Exception as err:  # noqa: BLE001 - best-effort, see docstring
            logger.error(
                "[DomainScoringPipeline] track score persistence failed; the report, "
                "verdict and routing are already saved. If this is an ENUM error, the "
                "2026_09_alan_domain_interview.sql migration has not been applied yet. %s",
                {"sessionId": session_id},
                exc_info=err,
            )

    def _persist_risk_flags(self, session_id: str, m5: dict[str, Any]) -> None:
        from buddy.services.buddy.brain.domain_interview import DOMAIN_DIMENSIONS
        from buddy.services.buddy.brain.types.domain_score import snake_case

        with db_session() as s:
            s.execute(
                delete(BuddyRiskFlag).where(
                    BuddyRiskFlag.session_id == session_id,
                    BuddyRiskFlag.flag == "track_score_high_risk",
                )
            )
        weak = [dim for dim in DOMAIN_DIMENSIONS if m5["dimensions"][dim]["rating"] == "Weak"]
        if len(weak) == 0:
            return
        with db_session() as s:
            for dim in weak:
                s.add(
                    BuddyRiskFlag(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        flag="track_score_high_risk",
                        severity=Severity.HIGH.value,
                        description=f"{snake_case(dim)} rated Weak: {m5['dimensions'][dim]['reasoning']}",
                    )
                )

    def _bank_answers(self, plan_json, turns, evaluations):
        """Every answer given in a bank stage, in turn order, with its live score
        and whether it answered the bank question itself (the first answer, or
        the same question asked again) rather than a follow-up probe."""
        from buddy.services.buddy.brain.conversation_guard import question_similarity, strip_leading_ack
        from buddy.services.buddy.brain import what_if
        from buddy.services.buddy.brain.question_bank import is_bank_stage

        primary = {s.get("stageId"): js_trim(_nn(s.get("primaryQuestion"), "")) for s in plan_json.get("stages") or []}
        question_for, seq_of, by_id, last_question = {}, {}, {}, ""
        for t in turns:
            by_id[t.id] = t
            seq_of[t.id] = t.sequence_num
            if _role_value(t.role) == TurnRole.INTERVIEWER.value:
                last_question = strip_leading_ack(js_trim(_nn(t.content_text, "")))
            else:
                question_for[t.id] = last_question
        out, seen, tested = [], set(), set()
        for e in sorted(evaluations, key=lambda ev: seq_of.get(ev.turn_id, 0)):
            if not is_bank_stage(e.stage_id) or e.turn_id not in by_id:
                continue
            turn = by_id[e.turn_id]
            p = turn.classification_payload if isinstance(turn.classification_payload, dict) else {}
            a = p.get("assessment") if isinstance(p.get("assessment"), dict) else {}
            question = question_for.get(e.turn_id, "")
            bank_q = primary.get(e.stage_id, "")
            direct = e.stage_id not in seen or bool(bank_q) and (
                bank_q.lower() in question.lower() or question_similarity(question, bank_q) >= 0.6)
            seen.add(e.stage_id)
            after_what_if = e.stage_id in tested  # it answers the what-if (what_if.py), not the question
            if e.branch_fired == what_if.BRANCH:
                tested.add(e.stage_id)
            out.append({"stageId": e.stage_id, "whatIf": after_what_if, "bankQuestion": bank_q, "turn": turn.sequence_num, "direct": direct and not after_what_if, "question": question,
                        "answer": js_trim(_nn(turn.content_text, "")), "dims": a.get("dims"),
                        "live": a.get("answerScore"), "background": None, "score": a.get("answerScore"),
                        "nonAnswer": bool(a.get("dontKnow") or e.branch_fired == "repeat_redirect")})
        return out

    def _rescore_bank_answers(self, session_id, plan_json, answers):
        """Improved mode, question-bank interviews: score every bank answer again
        on the background model (answer_rescorer.py), in parallel, and set each
        answer's final score to the weighted mean of the two. Non-answers (don't
        know, a recycled earlier answer) keep the live 1. Returns True when the
        background model scored them, False when off or unavailable (live scores
        stand)."""
        from buddy.services.buddy.brain import answer_rescorer

        if not answer_rescorer.enabled():
            return False
        try:
            from concurrent.futures import ThreadPoolExecutor

            from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

            brain = Container.get(BrainLlmClient)
            role = js_trim(_nn(plan_json.get("role"), ""))
            jobs = [a for a in answers if not a["nonAnswer"] and not a["whatIf"] and a["live"] is not None]

            def one(a):
                res = answer_rescorer.rescore(brain, question=a["question"], answer=a["answer"], role=role,
                                              session_id=session_id, live_dims=a["dims"])
                a["background"] = (res or {}).get("score")
                a["checklist"] = (res or {}).get("checklist")
                a["score"] = answer_rescorer.combine(a["live"], a["background"])

            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(one, jobs))
            logger.info("[DomainScoringPipeline] bank answers rescored on the background model %s",
                        {"sessionId": session_id, "answers": len(jobs)})
            return True
        except Exception as err:  # noqa: BLE001 - the live scores stand
            logger.warning("[DomainScoringPipeline] bank rescoring failed; live scores used %s",
                           {"sessionId": session_id, "error": repr(err)[:200]})
            for a in answers:
                a["score"] = a["live"]
            return False

    def _persist_routing(
        self, session: BuddyInterviewSession, decision: str, report: dict[str, Any]
    ) -> None:
        """A domain fail is a competency outcome, not a fraud one: it routes to
        recruiter review so a human confirms it, never to fraud ops."""
        action = (
            RecommendedAction.PROCEED_TO_NEXT_STAGE
            if decision == "pass"
            else RecommendedAction.RECRUITER_REVIEW
        )
        # Production reads a top-level key the report never has, so the reason
        # is always blank (B9, reproduced). Improved mode reads the M5
        # rationale and falls back to the deterministic decision reason.
        rationale = report.get("decisionRationale")
        if get_properties().improved and rationale is None:
            rationale = _domain_recommendation_reason(report)
        reason = str(rationale if rationale is not None else "")
        session.recommended_action = action.value
        session.recommendation_reason = reason
        with db_session() as s:
            row = s.get(BuddyInterviewSession, session.id)
            if row is not None:
                row.recommended_action = action.value
                row.recommendation_reason = reason


# ───── helpers (module scope) ───────────────────────────────────────────────


def _domain_recommendation_reason(report: dict[str, Any]) -> Optional[str]:
    """B9 (improved mode): the M5 decision rationale — `report["m5"]` when a
    caller passes the raw M5 block, else where `build_domain_report` puts it
    (`domainAssessment.decisionRationale`) — falling back to the first
    non-empty decision reason."""
    assessment = report.get("domainAssessment") or {}
    candidates = [
        (report.get("m5") or {}).get("decisionRationale"),
        assessment.get("decisionRationale"),
        assessment.get("decisionReason"),
        *(report.get("finalVerdictReasonBullets") or []),
    ]
    for c in candidates:
        if isinstance(c, str) and c.strip():
            return c
    return None



def trim_plan_stages(stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The stage metadata M5 grades answers against — not the whole plan.

    A 17-stage domain plan carries roughly 50 pre-generated branch questions;
    they are follow-up copy for the live interview and tell the scorer nothing
    about whether an answer cleared the bar. Dropping them keeps the prompt on
    the fields its rubric actually reads.
    """

    def nz(stage: dict[str, Any], key: str, default: Any) -> Any:
        v = stage.get(key)
        return default if v is None else v

    out = []
    for stage in stages:
        if stage is None:
            # `stage.stageId` on null throws in the TS `.map`.
            raise TypeError("Cannot read properties of null (reading 'stageId')")
        if not isinstance(stage, dict):
            stage = {}
        out.append(
            {
                "stageId": nz(stage, "stageId", ""),
                "stageLabel": nz(stage, "stageLabel", ""),
                "targetClaim": nz(stage, "targetClaim", None),
                "depthBudget": nz(stage, "depthBudget", None),
                "skippable": nz(stage, "skippable", False),
                "primaryQuestion": nz(stage, "primaryQuestion", ""),
                "evidenceObjective": nz(stage, "evidenceObjective", ""),
                "minimumSufficientEvidence": nz(stage, "minimumSufficientEvidence", ""),
            }
        )
    return out


def as_string(value: Any) -> Optional[str]:
    return js_trim(value) if isinstance(value, str) and js_trim(value) else None


def stages_for_dimension(dim: str) -> Sequence[str]:
    from buddy.services.buddy.brain.domain_interview import DOMAIN_DIMENSION_STAGES

    return DOMAIN_DIMENSION_STAGES[dim]


def first_question_for_dimension(
    dim: str, turns: Sequence[Any], evaluations: Sequence[Any]
) -> Optional[str]:
    """The verbatim Buddy question that probed a dimension — the interviewer turn
    immediately before the first evaluated answer on one of its stages. Powers
    the reviewer card's "evidence question" line, same as the general path."""
    stages = stages_for_dimension(dim)
    evaluated = next((e for e in evaluations if e.stage_id in stages), None)
    if evaluated is None:
        return None
    answer_idx = next((i for i, t in enumerate(turns) if t.id == evaluated.turn_id), -1)
    if answer_idx <= 0:
        return None
    for i in range(answer_idx - 1, -1, -1):
        turn = turns[i]
        if _role_value(turn.role) == TurnRole.INTERVIEWER.value and js_trim(_nn(turn.content_text, "")):
            return js_trim(_nn(turn.content_text, ""))
    return None


def _missed(question: dict[str, Any]) -> list[str]:
    """What the first answer to a bank question left out, from the background
    model's checklist (answer_rescorer.py); empty when it covered everything."""
    first = next((a for a in question.get("answers") or [] if a.get("direct") and a.get("checklist")), None)
    gaps = [item["need"] for item in (first or {}).get("checklist") or [] if item["met"] == "no"]
    return [f"Not covered in the first answer: {'; '.join(gaps)}"] if gaps else []


def _bank_m5_stub() -> dict[str, Any]:
    """Local addition (improved mode): what stands in for the M5 domain scorer on
    a question-bank interview. M5 grades the 17-stage tool rubric (application
    proficiency, workflow, ...), which a bank interview does not test, and its
    verdict is replaced by the per-question scores anyway; running it cost ~30 s
    of the background model per interview and put misleading tool ratings in
    the report. Neutral values keep every downstream reader working."""
    from buddy.services.buddy.brain.domain_interview import DOMAIN_DIMENSIONS

    note = "Not rated: a question-bank interview is scored per question."
    m5 = {
        "decision": "pass", "decisionReason": "", "decisionRationale": "",
        "dimensions": {dim: {"rating": "Acceptable", "reasoning": note} for dim in DOMAIN_DIMENSIONS},
        "autoDisqualifiers": {"underFiveYearsExperience": False, "neverUsedDomainApplication": False,
                              "backgroundUnrelatedToDomain": False, "anyTriggered": False, "explanation": ""},
        "mustHaveSignals": {"backgroundRelatedToDomain": True, "handsOnFamiliarityWithApplication": True,
                            "describedCompleteWorkflowFromExperience": True, "allPresent": True, "explanation": ""},
        "topConcerns": [], "topStrengths": [], "notableTranscriptQuotes": [],
    }
    return {"m5": m5, "inputTokens": 0, "outputTokens": 0, "latencyMs": 0}


def build_claim_assessments(evaluations: Sequence[Any]) -> list[dict[str, Any]]:
    """M4 verdicts in turn order, as the M5 domain `claim_assessments` input."""
    return [
        {
            "stageId": _nn(e.stage_id, ""),
            "classification": _nn(e.classification, ""),
            # `alan_turn_evaluations` has no reasoning column since the two-phase
            # evaluator was retired; the follow-up hint is the surviving prose and
            # says what evidence M4 found missing, which is what M5 reads it for.
            "reasoning": _nn(e.followup_hint, ""),
            "isPrimary": not e.branch_fired,
            "branchKey": _nn(e.branch_fired, None),
        }
        for e in evaluations
    ]


DOMAIN_DIMENSION_TITLES: dict[str, str] = {
    "applicationProficiency": "Application proficiency",
    "workflowExecution": "Workflow execution",
    "systematicDecomposition": "Systematic decomposition",
    "outputAndVerification": "Output & verification",
}


def compose_domain_report(args: dict[str, Any]) -> dict[str, Any]:
    """Compose the persisted report.

    Two layers on purpose. The top layer reuses the field names the existing
    reviewer Report tab already renders generically (`finalVerdict`,
    `finalVerdictReasonBullets`, `trackScores`, `flaggedConcerns`) so a domain
    session has a readable reviewer page with no frontend work at all. The
    `domainAssessment` block underneath keeps the rubric's own output verbatim —
    nothing the brain team emits is flattened away in the projection.

    `args` keeps the TS keys: m5, decision, llmDecision, domain, application,
    hiringPolicy, counters, planWasScaffold?.
    """
    from buddy.services.buddy.brain.domain_interview import DOMAIN_DIMENSIONS, DOMAIN_STAGE_LABELS
    from buddy.services.buddy.brain.types.domain_score import RATING_TO_LABEL

    m5 = args["m5"]
    decision = args["decision"]
    track_scores: dict[str, Any] = {}
    for dim in DOMAIN_DIMENSIONS:
        entry = m5["dimensions"][dim]
        track_scores[dim] = {
            "label": RATING_TO_LABEL[entry["rating"]],
            "rating": entry["rating"],
            "reasonBullets": [entry["reasoning"]],
            "evidenceQuestion": None,
        }

    concerns = list(m5.get("topConcerns") or [])
    if args.get("planWasScaffold"):
        concerns.insert(
            0,
            "Interview ran on the fallback scaffold plan — the domain script was not "
            "generated, so this rubric was applied to a generic conversation.",
        )
    auto_dq = m5["autoDisqualifiers"]
    if auto_dq.get("anyTriggered") and auto_dq.get("explanation"):
        concerns.insert(0, auto_dq["explanation"])
    must = m5["mustHaveSignals"]
    if not must.get("allPresent") and must.get("explanation"):
        concerns.insert(0, must["explanation"])
    # The reviewer cannot infer this from the transcript: the back half of a
    # rerouted interview reads as a fluent conversation about tools the job never
    # asked for. Say so explicitly, at the top.
    coverage = (args.get("counters") or {}).get("toolCoverage")
    if coverage and len(coverage.get("ruledOutTools") or []) > 0:
        ruled_out = ", ".join(coverage["ruledOutTools"])
        if coverage.get("allJobToolsRuledOut"):
            confirmed = coverage.get("confirmedTools") or []
            text = (
                f"Candidate ruled out every tool the job named ({ruled_out}). "
                "The interview continued on the tools they do use"
                + (f" ({', '.join(confirmed)}), " if len(confirmed) > 0 else ", ")
                + "so the answers below are about those, not about the job’s stack."
            )
        else:
            text = (
                f"Candidate ruled out {ruled_out}; questions anchored on those tools "
                "were rerouted to the tools they do use."
            )
        concerns.insert(0, text)

    return {
        "schemaVersion": DOMAIN_REPORT_SCHEMA_VERSION,
        "interviewTrack": "domain",
        "domain": args.get("domain"),
        "application": args.get("application"),
        "planWasScaffold": bool(args.get("planWasScaffold")),
        # ── generic envelope the existing reviewer UI renders ──────────────────
        "finalVerdict": "PASS" if decision["decision"] == "pass" else "FAIL",
        "finalVerdictReasonBullets": [
            line
            for line in [decision.get("reason"), m5.get("decisionRationale")]
            if len(js_trim(line)) > 0
        ],
        "routingDecision": "proceedToNextStage" if decision["decision"] == "pass" else "recruiterReview",
        "trackScores": track_scores,
        "flaggedConcerns": concerns,
        # ── the rubric's own output, verbatim ─────────────────────────────────
        "domainAssessment": {
            "decision": decision["decision"],
            "decisionReason": decision.get("reason"),
            "decisionRationale": m5.get("decisionRationale"),
            "autoDisqualifiers": m5["autoDisqualifiers"],
            "mustHaveSignals": m5["mustHaveSignals"],
            "dimensions": m5["dimensions"],
            "dimensionLabels": {dim: DOMAIN_DIMENSION_TITLES[dim] for dim in DOMAIN_DIMENSIONS},
            "topStrengths": m5.get("topStrengths"),
            "topConcerns": m5.get("topConcerns"),
            "notableTranscriptQuotes": [
                {**q, "stageLabel": DOMAIN_STAGE_LABELS.get(q.get("stage"), q.get("stage"))}
                for q in (m5.get("notableTranscriptQuotes") or [])
            ],
            "hiringPolicy": args.get("hiringPolicy"),
            "evidenceCounters": args.get("counters"),
            # Lifted out of `evidenceCounters` as its own block so the reviewer
            # page can render it without knowing the counters' shape.
            "toolCoverage": coverage,
        },
        # ── audit: what the model said vs what shipped ────────────────────────
        "decisionAudit": {
            "llmDecision": args.get("llmDecision"),
            "llmDecisionReason": m5.get("decisionReason"),
            "deterministicDecision": decision["decision"],
            "deterministicReason": decision.get("reason"),
            "agreed": args.get("llmDecision") == decision["decision"],
            "appliedRules": decision.get("appliedRules"),
        },
        "generatedBy": "brain.DomainScorer + deterministic domain decision rule",
    }
