"""Buddy Tech post-session scoring (tech_interview.md §10).

    hidden tests (code) ─┐
    M5-tech ratings ─────┼─> deterministic aggregator ─> LOCKED hire level ─> feedback writer
    hints / runs (code) ─┘

* The LLM rates each rubric dimension 1–5 and must quote evidence. Missing
  ratings and unavailable hidden tests route the report to manual review.
* Code applies hidden-test caps, the large-input (efficiency) cap, hint
  penalties, untested-code and no-complexity caps, weights, the bar table for
  the target level and the core-dimension floor. The level is locked before
  any prose is written, so the feedback writer can only explain it.
* Writes the existing report tables too (track scores, final report, summary,
  recommended action), so the reviewer list, routing and monitoring keep
  working unchanged.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import re
import time
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import delete, select, update

from buddy.db import db_session
from buddy.tech import problem_bank
from buddy.tech.config import tech_config
from buddy.tech.clarify import covered_points
from buddy.tech.constants import (
    BAR_TABLE,
    BEHAVIORAL_KEY_POINTS,
    CODE_SECTIONS,
    CORE_DIMENSIONS,
    DIMENSION_WEIGHTS,
    HIDDEN_TEST_CAPS,
    HIRE_LEVEL_ACTION,
    HIRE_LEVEL_LABELS,
    HIRE_LEVELS,
    PROBLEM_SECTIONS,
    REVEAL_PROBLEM_SOLVING_CAP,
    RUBRIC_ANCHORS,
    SECTION_DIMENSIONS,
    SECTION_WEIGHT_MULTIPLIER,
)
from buddy.tech.llm import call_json, clean_text
from buddy.tech.models import BuddyCodeRun, BuddyCodeSnapshot, BuddyTechDecision, BuddyTechHint, BuddyTechScore, BuddyTechSection
from buddy.tech.plan import load_tech_plan
from buddy.tech.sandbox import Sandbox

logger = logging.getLogger("buddy.tech.scoring")

PASTE_FLAG_CHARS = 200
_QUOTE_TRANSLATION = str.maketrans("‘’“”", "''\"\"")


def _is_excerpt(quote: Any, source: str) -> bool:
    if not isinstance(quote, str) or not source:
        return False
    quote = " ".join(quote.translate(_QUOTE_TRANSLATION).casefold().split())
    source = " ".join(source.translate(_QUOTE_TRANSLATION).casefold().split())
    parts = [part.strip() for part in re.split(r"\.{3}|…", quote) if part.strip()]
    if not parts:
        return False
    offset = 0
    for part in parts:
        match = source.find(part, offset)
        if match < 0:
            return False
        offset = match + len(part)
    return True


# ── pure aggregation (unit-tested) ──────────────────────────────────────────
def _clamp(x: float) -> float:
    return round(max(1.0, min(5.0, x)), 1)


def adjust_section(
    section_type: str,
    ratings: dict[str, float],
    *,
    hidden_pass_rate: Optional[float],
    large_failed: bool,
    hints: list[dict[str, Any]],
    hint_penalty: dict[Any, float],
    visible_runs: int,
    complexity_stated: bool,
    test_prompted_before_run: bool,
    edge_cases_raised: int,
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    """Apply the deterministic rules. Returns (final scores, rules applied)."""
    final = {d: _clamp(v) for d, v in ratings.items()}
    rules: list[dict[str, Any]] = []

    def cap(dim: str, value: float, rule: str) -> None:
        if dim in final and final[dim] > value:
            rules.append({"rule": rule, "dimension": dim, "from": final[dim], "to": value})
            final[dim] = value

    if section_type in CODE_SECTIONS:
        if hidden_pass_rate is not None:
            for threshold, limit in HIDDEN_TEST_CAPS:
                if hidden_pass_rate < threshold:
                    cap("coding", limit, f"hidden_tests_below_{int(threshold * 100)}pct")
                    break
            if hidden_pass_rate == 0:
                cap("coding", 1.0, "hidden_tests_none_pass")
        if large_failed and (hidden_pass_rate or 0) >= 0.5:
            cap("problem_solving", 2.5, "large_inputs_failed")
            cap("complexity", 3.0, "large_inputs_failed")
        if not complexity_stated:
            cap("complexity", 2.0, "complexity_never_stated")
        if visible_runs == 0 and edge_cases_raised == 0:
            cap("verification", 2.0, "never_tested")
        elif test_prompted_before_run:
            cap("verification", 3.0, "tested_only_when_prompted")
    penalised = next((d for d in ("problem_solving", "architecture") if d in final), None)
    if hints and penalised:
        dim = penalised
        total = 0.0
        for h in hints:
            lvl = int(h.get("level", 1))
            total += float(hint_penalty.get(lvl, hint_penalty.get(str(lvl), 0)) or 0)
        if total:
            before = final[dim]
            final[dim] = _clamp(final[dim] - total)
            rules.append({"rule": "hint_penalty", "dimension": dim, "from": before, "to": final[dim], "penalty": total})
        if any(int(h.get("level", 0)) >= 4 for h in hints):
            cap(dim, REVEAL_PROBLEM_SOLVING_CAP, "solution_revealed")
    return final, rules


def weighted_score(section_type: str, scores: dict[str, float]) -> float:
    weights = DIMENSION_WEIGHTS.get(section_type, {})
    total_w = sum(weights.get(d, 0) for d in scores) or 1.0
    return round(sum(scores[d] * weights.get(d, 0) for d in scores) / total_w, 2)


def decide_hire_level(
    target_level: str, sections: list[dict[str, Any]], red_flags: list[str], red_flags_fail: list[str]
) -> dict[str, Any]:
    """sections: [{type, minutes, final: {dim: score}}]."""
    rules: list[dict[str, Any]] = []
    num = den = 0.0
    for s in sections:
        w = float(s.get("minutes") or 1) * SECTION_WEIGHT_MULTIPLIER.get(s["type"], 1.0)
        num += weighted_score(s["type"], s["final"]) * w
        den += w
    overall = round(num / den, 2) if den else 0.0
    table = BAR_TABLE.get(target_level, BAR_TABLE["L4"])
    level = next(lvl for threshold, lvl in table if overall >= threshold)
    rules.append({"rule": "bar_table", "targetLevel": target_level, "weightedScore": overall, "level": level})

    def downgrade(to: str, rule: str, **extra: Any) -> None:
        nonlocal level
        if HIRE_LEVELS.index(level) < HIRE_LEVELS.index(to):
            rules.append({"rule": rule, "from": level, "to": to, **extra})
            level = to

    for s in sections:
        core = CORE_DIMENSIONS.get(s["type"], ())
        # A core dimension with no score was not assessed: it never passes a floor
        # (the pipeline routes such reports to review before this point; this is
        # the guard for any other caller).
        unassessed = [d for d in core if d not in s["final"]]
        if unassessed:
            downgrade("lean_hire", "core_dimension_not_assessed", sectionId=s.get("sectionId"), dimensions=unassessed)
        if target_level in ("L4", "L5", "L6"):
            low = [d for d in core if d in s["final"] and s["final"][d] < 3]
            if low:
                downgrade("lean_hire", "core_dimension_below_bar", sectionId=s.get("sectionId"), dimensions=low)
        if s["type"] in CODE_SECTIONS and s["final"].get("coding", 0) < 3:
            downgrade("lean_hire", "coding_below_bar", sectionId=s.get("sectionId"))
    blocking = [f for f in red_flags if f in red_flags_fail]
    if blocking:
        downgrade("no_hire", "integrity_red_flag", flags=blocking)
    return {"weightedScore": overall, "hireLevel": level, "rules": rules}


# ── pipeline ────────────────────────────────────────────────────────────────
class TechScoringPipeline:
    def __init__(self) -> None:
        self.sandbox = Sandbox()

    def run(self, session_id: str, rescore: bool = False) -> None:
        from buddy.models.buddy import BuddyFinalReport, BuddyInterviewState, BuddyInterviewTurn

        if rescore:
            self._reset(session_id)
        with db_session() as s:
            if s.scalars(select(BuddyFinalReport).where(
                BuddyFinalReport.session_id == session_id, BuddyFinalReport.schema_version == "tech-1",
            )).first() is not None:
                return
        started = time.time()
        plan = load_tech_plan(session_id)
        with db_session() as s:
            state_row = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id)).first()
            ts = dict(state_row.tech_state) if state_row is not None and isinstance(state_row.tech_state, dict) else {}
            turns = list(s.scalars(select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == session_id).order_by(BuddyInterviewTurn.sequence_num)).all())
        transcript = _transcript_by_section(turns, [s["sectionId"] for s in plan["sections"]])
        policy = plan.get("policy", {})
        hint_penalty = {int(k): float(v) for k, v in (policy.get("hintPenalty") or {}).items()}

        scored_sections: list[dict[str, Any]] = []
        red_flags: list[str] = []
        integrity: list[dict[str, Any]] = []
        provenance = {"llm": True, "fallbacks": [], "missingRatings": [], "runnerUnavailable": []}
        skipped: list[str] = []
        for sec in plan["sections"]:
            if sec["type"] not in PROBLEM_SECTIONS or not sec.get("problemId"):
                continue
            ss = (ts.get("sections") or {}).get(sec["sectionId"])
            if ss is None:
                skipped.append(sec["sectionId"])
                continue
            section_turns = transcript.get(sec["sectionId"], [])
            if not _attempted(session_id, sec, section_turns):
                # Reached but never worked on (interview ended or time ran
                # out): no evidence to score, so it is left out — and the
                # decision goes to a human because the interview is incomplete.
                skipped.append(sec["sectionId"])
                continue
            problem = problem_bank.section_problem(sec) or {}
            result = self._score_section(session_id, plan, sec, ss, problem, section_turns, hint_penalty, provenance)
            scored_sections.append(result)
            integrity += result.pop("integrity", [])
            if result.get("pasteUnexplained"):
                red_flags.append("copied_solution")
        for obs in integrity:
            if obs.get("type") == "pasted_code_unexplained" and "copied_solution" not in red_flags:
                red_flags.append("copied_solution")

        review_rules = []
        if skipped:
            review_rules.append({"rule": "section_not_attempted", "sections": skipped})
            provenance["incomplete"] = skipped
        if provenance["missingRatings"]:
            review_rules.append({"rule": "model_ratings_missing", "dimensions": provenance["missingRatings"]})
            provenance["llm"] = False
        if provenance["runnerUnavailable"]:
            review_rules.append({"rule": "hidden_tests_unavailable", "sections": provenance["runnerUnavailable"]})
        if not scored_sections and not review_rules:
            review_rules.append({"rule": "no_section_completed"})
        if review_rules:
            decision = {"weightedScore": None, "hireLevel": None, "rules": review_rules}
            feedback = {
                "reviewerSummary": "Automated grading is incomplete. Review the available evidence before assigning a decision.",
                "source": "template",
            }
        else:
            decision = decide_hire_level(plan["targetLevel"], scored_sections, red_flags, policy.get("redFlagsFail", []))
            feedback = self._feedback(session_id, plan, decision, scored_sections)
        if any(r["rule"] == "integrity_red_flag" for r in decision["rules"]):
            action = "fraud_ops_review"
        elif review_rules:
            action = "recruiter_review"
        else:
            action = HIRE_LEVEL_ACTION[decision["hireLevel"]]
        dimension_scores = {} if review_rules else _merge_dimensions(scored_sections)
        report = {
            "track": "technical_interview",
            "targetLevel": plan["targetLevel"],
            "hireLevel": decision["hireLevel"],
            "hireLevelLabel": HIRE_LEVEL_LABELS.get(decision["hireLevel"]),
            "gradingStatus": "ungraded" if review_rules else "graded",
            "gradingProvenance": provenance,
            "weightedScore": decision["weightedScore"],
            "rulesApplied": decision["rules"],
            "sections": scored_sections,
            "dimensionScores": dimension_scores,
            "redFlags": red_flags,
            "integrityObservations": integrity,
            "feedback": feedback,
            "recommendedAction": action,
            "generatedMs": int((time.time() - started) * 1000),
        }
        bank = _score_question_bank(session_id, plan, transcript)
        if bank is not None:
            report["questionBank"] = bank
        self._persist(session_id, plan, decision, scored_sections, dimension_scores, feedback, report, action, provenance)
        logger.info("[TechScoring] %s", {"sessionId": session_id, "hireLevel": decision["hireLevel"], "score": decision["weightedScore"], "ms": report["generatedMs"]})

    # ── per section ───────────────────────────────────────────────────────
    def _score_section(
        self, session_id: str, plan: dict, sec: dict, ss: dict, problem: dict, turns: list[dict],
        hint_penalty: dict, provenance: dict,
    ) -> dict[str, Any]:
        stype = sec["type"]
        dims = SECTION_DIMENSIONS[stype]
        if problem_bank.problem_languages(problem) == ["sql"]:
            # A SQL query has no time/space complexity to state; it is not rated
            # (and so cannot be capped for "complexity never stated").
            dims = tuple(d for d in dims if d != "complexity")
        hidden_rate = None
        large_failed = False
        final_code, language = "", None
        visible_runs: list[BuddyCodeRun] = []
        paste_max = 0
        if stype in CODE_SECTIONS:
            with db_session() as s:
                snaps = list(s.scalars(
                    select(BuddyCodeSnapshot).where(BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == sec["sectionId"]).order_by(BuddyCodeSnapshot.seq)
                ).all())
                visible_runs = list(s.scalars(
                    select(BuddyCodeRun).where(BuddyCodeRun.session_id == session_id, BuddyCodeRun.section_id == sec["sectionId"], BuddyCodeRun.kind == "visible").order_by(BuddyCodeRun.created_at)
                ).all())
            if snaps:
                final_code, language = snaps[-1].code, snaps[-1].language
                paste_max = max(x.paste_chars for x in snaps)
            hidden_rate, large_failed = self._run_hidden(session_id, sec, problem, final_code, language)
            if hidden_rate is None:
                provenance["runnerUnavailable"].append(sec["sectionId"])
            visible_runs = [r for r in visible_runs if r.error_kind != "sandbox_error"]

        with db_session() as s:
            hints = [
                {"level": h.level, "trigger": h.trigger, "at": h.created_at.isoformat()}
                for h in s.scalars(select(BuddyTechHint).where(BuddyTechHint.session_id == session_id, BuddyTechHint.section_id == sec["sectionId"]).order_by(BuddyTechHint.created_at)).all()
            ]
        test_prompted_before_run = "test" in (ss.get("asked") or []) and not visible_runs
        signals = {
            "approach": ss.get("approachStated"),
            "complexity": ss.get("complexityStated"),
            "edgeCasesRaised": ss.get("edgeCasesRaised", []),
            "clarificationsAsked": ss.get("clarificationsAsked", []),
            "followUpsDone": ss.get("followUpsDone", []),
        }
        points = (problem.get("extra") or {}).get("keyPoints") or (BEHAVIORAL_KEY_POINTS if stype == "behavioral" else [])
        candidate_text = " ".join(t["text"] or "" for t in turns if t["role"] == "candidate")
        covered_ids = set(ss.get("coveredPoints") or []) | set(covered_points(candidate_text, points))
        key_points = {
            "covered": [p["point"] for p in points if p["id"] in covered_ids],
            "missed": [p["point"] for p in points if p["id"] not in covered_ids],
        }
        llm = self._rate(session_id, plan, sec, problem, dims, turns, final_code, visible_runs, hints, ss, key_points)
        ratings: dict[str, float] = {}
        evidence: dict[str, list] = {}
        rationale: dict[str, str] = {}
        for d in dims:
            got = (llm or {}).get("ratings", {}).get(d)
            if got is not None:
                ratings[d], evidence[d], rationale[d] = got["score"], got["evidence"], got["rationale"]
            else:
                provenance["missingRatings"].append(f"{sec['sectionId']}.{d}")
        if stype in CODE_SECTIONS and hidden_rate is None:
            ratings.pop("coding", None)
        final, rules = adjust_section(
            stype, ratings,
            hidden_pass_rate=hidden_rate, large_failed=large_failed, hints=hints, hint_penalty=hint_penalty,
            visible_runs=len(visible_runs), complexity_stated=bool(ss.get("complexityStated")),
            test_prompted_before_run=test_prompted_before_run, edge_cases_raised=len(ss.get("edgeCasesRaised") or []),
        )
        integrity = list((llm or {}).get("integrity", []))
        paste_unexplained = paste_max >= PASTE_FLAG_CHARS and any(o.get("type") == "pasted_code_unexplained" for o in integrity)
        if paste_max >= PASTE_FLAG_CHARS:
            integrity.append({"type": "large_paste", "evidence": f"A single paste of {paste_max} characters in {sec['sectionId']}.", "reviewerOnly": not paste_unexplained})
        return {
            "sectionId": sec["sectionId"],
            "type": stype,
            "minutes": sec["minutes"],
            "problemId": sec["problemId"],
            "problemTitle": problem.get("title"),
            "language": language,
            "ratings": ratings,
            "final": final,
            "weighted": weighted_score(stype, final) if len(final) == len(dims) else None,
            "evidence": evidence,
            "rationale": rationale,
            "rules": rules,
            "hints": hints,
            "hiddenPassRate": hidden_rate,
            "largeFailed": large_failed,
            "visibleRuns": len(visible_runs),
            "phaseTimes": ss.get("phaseTimes", {}),
            "signals": signals,
            "keyPoints": key_points,
            "strengths": (llm or {}).get("strengths", []),
            "concerns": (llm or {}).get("concerns", []),
            "finalCode": final_code,
            "integrity": integrity,
            "pasteUnexplained": paste_unexplained,
        }

    def _run_hidden(self, session_id: str, sec: dict, problem: dict, code: str, language: Optional[str]) -> tuple[Optional[float], bool]:
        if not code.strip() or not language:
            return 0.0, False
        cfg = tech_config()
        version = problem.get("testsVersion")   # the version this interview was planned with
        normal = problem_bank.load_tests(problem["id"], categories=["basic", "edge", "trap"], version=version)
        large = problem_bank.load_tests(problem["id"], categories=["large"], version=version)
        results = []
        for kind, tests, timeout in (("hidden", normal, cfg.hidden_timeout_s), ("hidden_large", large, cfg.hidden_timeout_s)):
            if not tests:
                continue
            r = self.sandbox.run(language, code, problem.get("signature", {}), tests, timeout)
            results.append((kind, tests, r))
            with db_session() as s:
                s.add(BuddyCodeRun(
                    session_id=session_id, section_id=sec["sectionId"], kind="hidden", language=language,
                    passed=r.passed, failed=r.failed, total=r.total, pass_rate=r.pass_rate,
                    results=[{"idx": c.idx, "passed": c.passed, "category": c.category, "visible": c.visible, "runtimeMs": round(c.runtime_ms, 2), "error": c.error} for c in r.results],
                    error_kind=r.error_kind, error=r.error, runtime_ms=r.runtime_ms,
                ))
        if not results or any(r.error_kind == "sandbox_error" for _, _, r in results):
            return None, False
        total_w = sum(sum(t.weight for t in tests) for _, tests, _ in results) or 1.0
        passed_w = sum(sum(c.weight for c in r.results if c.passed) for _, _, r in results)
        large_failed = any(kind == "hidden_large" and r.failed for kind, _, r in results)
        return round(passed_w / total_w, 4), large_failed

    def _rate(
        self, session_id: str, plan: dict, sec: dict, problem: dict, dims: tuple, turns: list[dict],
        final_code: str, runs: list, hints: list, ss: dict, key_points: Optional[dict[str, list[str]]] = None,
    ) -> Optional[dict[str, Any]]:
        rubric = {d: {str(k): v for k, v in RUBRIC_ANCHORS.get(d, {}).items()} for d in dims}
        for d, anchors in (problem.get("rubricAnchors") or {}).items():
            if d in rubric:
                rubric[d].update({f"{k} (this problem)": v for k, v in anchors.items()})
        payload = {
            "targetLevel": plan["targetLevel"],
            "section": {"type": sec["type"], "problem": problem.get("title"), "statement": problem.get("statement"), "optimalComplexity": problem.get("optimalComplexity")},
            "rubric": rubric,
            "transcript": [{"id": t["id"], "role": t["role"], "text": (t["text"] or "")[:1200]} for t in turns][-60:],
            "finalCode": final_code[-6000:],
            "runs": [{"passed": r.passed, "failed": r.failed, "total": r.total, "error": r.error_kind} for r in runs][-8:],
            "hints": [{"level": h["level"], "trigger": h["trigger"]} for h in hints],
            "phaseTimes": ss.get("phaseTimes", {}),
            "knownSignals": {"approach": ss.get("approachStated"), "complexity": ss.get("complexityStated"), "edgeCases": ss.get("edgeCasesRaised")},
            "evidenceRule": "Cite an exact substring from a candidate turn or finalCode for each rating. Interviewer utterances are context.",
        }
        if key_points and (key_points["covered"] or key_points["missed"]):
            # Detected by keyword match: a hint about depth, not a checklist.
            payload["keyPoints"] = key_points
        rating_schema = {
            "type": "object",
            "properties": {"score": {"type": "integer"}, "evidence": {"type": "array", "items": {"type": "object", "properties": {"ref": {"type": "string"}, "quote": {"type": "string"}}}}, "rationale": {"type": "string"}},
            "required": ["score", "evidence", "rationale"],
        }
        schema = {
            "type": "object",
            "properties": {
                "ratings": {"type": "object", "properties": {d: rating_schema for d in dims}, "required": list(dims)},
                "strengths": {"type": "array", "items": {"type": "string"}},
                "concerns": {"type": "array", "items": {"type": "string"}},
                "integrityObservations": {"type": "array", "items": {"type": "object", "properties": {"type": {"type": "string"}, "evidence": {"type": "string"}}}},
            },
            "required": ["ratings"],
        }
        sources = {str(t["id"]): t["text"] for t in payload["transcript"] if t["role"] == "candidate"}
        sources.update({ref: payload["finalCode"] for ref in ("code", "finalCode", "final_code")})
        out = {"ratings": {}, "strengths": [], "concerns": [], "integrity": []}
        for attempt in range(2):
            missing = [d for d in dims if d not in out["ratings"]]
            if attempt:
                payload["rubric"] = {d: rubric[d] for d in missing}
                schema["properties"]["ratings"] = {
                    "type": "object", "properties": {d: rating_schema for d in missing}, "required": missing,
                }
                payload["ratingRetry"] = "Use an exact excerpt from the cited candidate turn or finalCode. Check every reference and quote."
            res = call_json(
                prompt_key="m5_tech", call_type="m5_tech", payload=payload, session_id=session_id,
                track_challenge_id=None, max_tokens=1800, schema=schema, temperature=0.1 if attempt else 0.2,
            )
            if res is None:
                continue
            data = res.data
            raw_ratings = data.get("ratings")
            if not isinstance(raw_ratings, dict):
                continue
            for d in missing:
                r = raw_ratings.get(d)
                if not isinstance(r, dict):
                    continue
                try:
                    score = float(r.get("score"))
                except (TypeError, ValueError):
                    continue
                raw_evidence = r.get("evidence")
                if not isinstance(raw_evidence, list):
                    continue
                ev = [
                    {"ref": str(e.get("ref")), "quote": clean_text(e.get("quote"), 40)}
                    for e in raw_evidence[:3]
                    if isinstance(e, dict) and _is_excerpt(e.get("quote"), sources.get(str(e.get("ref")), ""))
                ]
                if not ev or isinstance(r.get("score"), bool) or not score.is_integer() or not 1 <= score <= 5:
                    continue
                out["ratings"][d] = {"score": float(score), "evidence": ev, "rationale": clean_text(r.get("rationale"), 45)}
            for field in ("strengths", "concerns"):
                items = data.get(field)
                if isinstance(items, list) and not out[field]:
                    out[field] = [clean_text(x, 20) for x in items[:3] if isinstance(x, str) and x]
            observations = data.get("integrityObservations")
            if isinstance(observations, list) and not out["integrity"]:
                out["integrity"] = [
                    {"type": str(o.get("type")), "evidence": clean_text(o["evidence"], 40), "reviewerOnly": True}
                    for o in observations[:3]
                    if isinstance(o, dict) and isinstance(o.get("evidence"), str) and o["evidence"]
                ]
            if len(out["ratings"]) == len(dims):
                return out
        return out

    def _feedback(self, session_id: str, plan: dict, decision: dict, sections: list[dict]) -> dict[str, Any]:
        dims = _merge_dimensions(sections)
        fallback = {
            "reviewerSummary": _template_summary(plan, decision, sections),
            "dimensionNotes": {},
            "candidateFeedback": None,
            "source": "template",
        }
        if not sections or not tech_config().feedback_llm:
            return fallback
        res = call_json(
            prompt_key="m5_tech_feedback", call_type="m5_tech_feedback",
            payload={
                "hireLevel": HIRE_LEVEL_LABELS[decision["hireLevel"]],
                "targetLevel": plan["targetLevel"],
                "weightedScore": decision["weightedScore"],
                "dimensions": {d: {"finalScore": v["score"], "rationale": v["rationale"]} for d, v in dims.items()},
                "strengths": [x for s in sections for x in s["strengths"]][:5],
                "concerns": [x for s in sections for x in s["concerns"]][:5],
                "hintsUsed": sum(len(s["hints"]) for s in sections),
                "hiddenTestPassRate": [s["hiddenPassRate"] for s in sections if s["hiddenPassRate"] is not None],
                "rulesApplied": [r["rule"] for r in decision["rules"]],
            },
            session_id=session_id, track_challenge_id=None, max_tokens=700,
        )
        if res is None:
            return fallback
        d = res.data
        summary = clean_text(d.get("reviewerSummary"), 140)
        cf = d.get("candidateFeedback") if isinstance(d.get("candidateFeedback"), dict) else {}
        candidate = None
        if plan.get("candidateFeedback"):
            strengths = [clean_text(x, 25) for x in (cf.get("strengths") or [])[:3] if x]
            growth = [clean_text(x, 25) for x in (cf.get("growthAreas") or [])[:2] if x]
            leaks = ("hire", "score", "level", "hint")
            if strengths and len(growth) == 2 and not any(w in " ".join(strengths + growth).lower() for w in leaks):
                candidate = {"strengths": strengths, "growthAreas": growth}
        return {
            "reviewerSummary": summary or fallback["reviewerSummary"],
            "dimensionNotes": {k: clean_text(v, 35) for k, v in (d.get("dimensionNotes") or {}).items() if k in dims},
            "candidateFeedback": candidate,
            "source": "llm",
            "model": res.model,
        }

    # ── persistence ───────────────────────────────────────────────────────
    def _persist(self, session_id, plan, decision, sections, dims, feedback, report, action, provenance) -> None:
        from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSession, BuddyInterviewSummary, BuddyTrackScore

        now = utc_now()
        with db_session() as s:
            for sec in sections:
                for d, score in sec["final"].items():
                    s.add(BuddyTechScore(
                        session_id=session_id, section_id=sec["sectionId"], dimension=d, llm_score=sec["ratings"].get(d),
                        final_score=score, evidence=sec["evidence"].get(d, []), rationale=sec["rationale"].get(d),
                        adjustments=[r for r in sec["rules"] if r.get("dimension") == d],
                    ))
            if decision["hireLevel"] is not None:
                s.add(BuddyTechDecision(
                    session_id=session_id, target_level=plan["targetLevel"], weighted_score=decision["weightedScore"],
                    hire_level=decision["hireLevel"], dimension_scores={d: v["score"] for d, v in dims.items()},
                    rules_applied=decision["rules"], feedback=feedback, provenance=provenance,
                ))
            for d, v in dims.items():
                score = v["score"]
                status = "verified" if score >= 4 else "likely_true" if score >= 3 else "unclear" if score >= 2.5 else "inconsistent" if score >= 2 else "high_risk"
                s.add(BuddyTrackScore(
                    session_id=session_id, dimension=f"tech_{d}", status=status, score=score, confidence=0.7,
                    summary=v["rationale"] or "", top_evidence=[e["quote"] for e in v["evidence"]][:3], top_concerns=[],
                    label="PASS" if score >= 3 else "CONCERNING" if score < 2.5 else "UNCERTAIN",
                ))
            s.add(BuddyFinalReport(session_id=session_id, schema_version="tech-1", report=report, generated_at=now))
            s.add(BuddyInterviewSummary(session_id=session_id, summary_data={
                "track": "technical_interview", "overview": feedback.get("reviewerSummary"),
                "hireLevel": HIRE_LEVEL_LABELS.get(decision["hireLevel"]), "targetLevel": plan["targetLevel"],
                "gradingStatus": report["gradingStatus"],
            }, generated_at=now))
            s.execute(update(BuddyInterviewSession).where(BuddyInterviewSession.id == session_id).values(recommended_action=action))

    def _reset(self, session_id: str) -> None:
        from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSummary, BuddyTrackScore

        with db_session() as s:
            # Local addition: keep the report being replaced (assessment/history.py).
            from buddy.assessment.history import archive_reports

            archive_reports(s, session_id)
            s.execute(delete(BuddyTechScore).where(BuddyTechScore.session_id == session_id))
            s.execute(delete(BuddyTechDecision).where(BuddyTechDecision.session_id == session_id))
            s.execute(delete(BuddyCodeRun).where(BuddyCodeRun.session_id == session_id, BuddyCodeRun.kind == "hidden"))
            s.execute(delete(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id, BuddyFinalReport.schema_version == "tech-1"))
            s.execute(delete(BuddyInterviewSummary).where(BuddyInterviewSummary.session_id == session_id))
            s.execute(delete(BuddyTrackScore).where(BuddyTrackScore.session_id == session_id, BuddyTrackScore.dimension.startswith("tech_")))


def _attempted(session_id: str, sec: dict, turns: list[dict]) -> bool:
    """A section counts once the candidate said something substantive in it
    or wrote code for it."""
    words = sum(len((t["text"] or "").split()) for t in turns if t["role"] == "candidate")
    if words >= 8:
        return True
    if sec["type"] in CODE_SECTIONS:
        with db_session() as s:
            snap = s.scalars(
                select(BuddyCodeSnapshot).where(BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == sec["sectionId"]).limit(1)
            ).first()
        return snap is not None
    return False


def _score_question_bank(session_id: str, plan: dict, transcript: dict[str, list[dict]]) -> Optional[dict[str, Any]]:
    """Local addition (improved mode): per-question 1-5 scores for the recruiter
    question-bank sections of a technical interview, on the same scale as the
    domain track's: the background model scores each answer
    (answer_rescorer), the first answer sets the question's score and a probe
    answer can lift it by at most 1 (question_bank.question_score). The hire
    level still comes from the technical rubric. None when there is no bank."""
    from buddy.config import get_properties
    from buddy.services.buddy.brain import answer_rescorer

    sections = [s for s in plan.get("sections") or [] if s.get("bankQuestion")]
    if not sections or not get_properties().improved or not answer_rescorer.enabled():
        return None
    try:
        from concurrent.futures import ThreadPoolExecutor

        from buddy.container import Container
        from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
        from buddy.services.buddy.brain.conversation_guard import is_dont_know, strip_leading_ack
        from buddy.services.buddy.brain.question_bank import question_score

        brain = Container.get(BrainLlmClient)
        role = f"{plan.get('candidateSummary') or ''}".strip()[:200]
        jobs = []
        for sec in sections:
            statement = (sec.get("inlineProblem") or {}).get("statement") or ""
            question, n = statement, 0
            for t in transcript.get(sec["sectionId"], []):
                if t["role"] == "interviewer":
                    question = strip_leading_ack(t.get("text") or "") or question
                elif (t.get("text") or "").strip():
                    jobs.append({"sectionId": sec["sectionId"], "direct": n == 0, "question": question if n else statement,
                                 "answer": t["text"], "nonAnswer": is_dont_know(t["text"])})
                    n += 1

        def one(job):
            if job["nonAnswer"]:
                job["score"] = 1
                return
            res = answer_rescorer.rescore(brain, question=job["question"], answer=job["answer"], role=role,
                                          session_id=session_id)
            job["score"] = (res or {}).get("score")

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(one, jobs))
        questions = []
        for sec in sections:
            mine = [j for j in jobs if j["sectionId"] == sec["sectionId"]]
            questions.append({"stageId": sec["sectionId"], "question": (sec.get("inlineProblem") or {}).get("statement"),
                              "competency": sec.get("problemTitle"),
                              "score": question_score([(j["score"], j["direct"]) for j in mine]),
                              "answers": [{"direct": j["direct"], "score": j["score"]} for j in mine]})
        scored = [q["score"] if q["score"] is not None else 1.0 for q in questions]
        return {"score": round(sum(scored) / len(scored), 2), "questions": questions,
                "scoredBy": "background model (technical question bank)"}
    except Exception as err:  # noqa: BLE001 - the technical rubric stands on its own
        logger.warning("[TechScoring] question-bank scoring skipped %s", {"sessionId": session_id, "error": repr(err)[:200]})
        return None


def _transcript_by_section(turns: list, section_ids: list[str]) -> dict[str, list[dict]]:
    """Attribute each turn to the section of the latest interviewer turn.
    Interviewer prompt ids are `brain_<sectionId>_<action>`; the longest
    matching section id wins (so `coding_1` never reads as `coding`)."""
    ordered = sorted(section_ids, key=len, reverse=True)
    out: dict[str, list[dict]] = {}
    current = section_ids[0] if section_ids else "intro"
    for t in turns:
        if t.role == "interviewer" and (t.prompt_id or "").startswith("brain_"):
            rest = t.prompt_id[len("brain_"):]
            current = next((sid for sid in ordered if rest == sid or rest.startswith(sid + "_")), current)
        out.setdefault(current, []).append({"id": f"t{t.sequence_num}", "role": t.role, "text": t.content_text})
    return out


def _merge_dimensions(sections: list[dict]) -> dict[str, dict[str, Any]]:
    """Per-dimension view across sections, weighted by section minutes."""
    acc: dict[str, dict[str, Any]] = {}
    for s in sections:
        w = float(s.get("minutes") or 1) * SECTION_WEIGHT_MULTIPLIER.get(s["type"], 1.0)
        for d, v in s["final"].items():
            a = acc.setdefault(d, {"num": 0.0, "den": 0.0, "evidence": [], "rationale": ""})
            a["num"] += v * w
            a["den"] += w
            a["evidence"] += s["evidence"].get(d, [])
            a["rationale"] = a["rationale"] or s["rationale"].get(d, "")
    return {d: {"score": round(a["num"] / a["den"], 1), "evidence": a["evidence"][:3], "rationale": a["rationale"]} for d, a in acc.items()}


def _template_summary(plan: dict, decision: dict, sections: list[dict]) -> str:
    parts = [f"{HIRE_LEVEL_LABELS[decision['hireLevel']]} at {plan['targetLevel']} (weighted score {decision['weightedScore']})."]
    for s in sections:
        bit = f"{s['problemTitle']}: section score {s['weighted']}"
        if s["hiddenPassRate"] is not None:
            bit += f", hidden tests {int(s['hiddenPassRate'] * 100)}%"
        if s["hints"]:
            bit += f", {len(s['hints'])} hint(s) up to level {max(h['level'] for h in s['hints'])}"
        parts.append(bit + ".")
    return " ".join(parts)
