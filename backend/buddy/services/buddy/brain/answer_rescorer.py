"""Post-session answer scoring on the background model (improved mode only).

The live judge is the small fast model: it decides the next question within a
couple of seconds, and its 1-5 answer score is a by-product. Once the
interview is over there is no latency budget to protect, so each question's
answer is graded again by the larger background model, twice:

  parts      rates five parts of the answer (relevance, correctness, ...); the
             same rubric for every question (`rescore_score`)
  checklist  first lists, from the question alone, the four things a strong
             answer covers, then marks the answer on each (`checklist_score`)

Code turns both into a 1-5 score and takes the mean: they make different
mistakes, and the mean was better than either on roles neither was tuned on
(log.md, round 28). When one fails the other stands; when both fail, the live
score does. Never raises. Used by the question-bank verdict
(domain_scoring_pipeline) and the technical question bank (tech/scoring.py).
Off with BUDDY_POST_SESSION_RESCORE=false.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Optional

logger = logging.getLogger("buddy.answer_rescorer")

PARTS_SYSTEM = (
    "You are a senior interviewer for the role described, scoring one answer from a screening interview. "
    "Judge the substance of the idea against what the question asks, as an expert in the field would. "
    "Do not reward length, fluency or confidence, and do not penalise terse expert shorthand.\n"
    "Rate these parts:\n"
    "- relevance: \"yes\" (answers the question asked) | \"partly\" (touches it but drifts or answers part) | "
    "\"no\" (answers a different question or gives no approach).\n"
    "- correctness: \"sound\" (the method, reasoning and any numbers are right) | \"flawed\" (a real error, an "
    "invalid comparison or a risky step) | \"wrong\" (the core approach fails the requirement) | \"unclear\" "
    "(too little to judge).\n"
    "- completeness, judged against what a strong spoken answer of a few sentences can cover, not an exhaustive "
    "memo: \"complete\" (the central approach plus the key constraint, risk or decision implication the question "
    "turns on) | \"partial\" (the central idea only; a material constraint, check or implication the question "
    "needs is missing) | \"missing\" (no usable approach).\n"
    "- verification: \"yes\" if the answer names any concrete check before acting on the result: a validation, "
    "guardrail, sensitivity or robustness test, comparison with a baseline or control, reconciliation, or "
    "monitoring; otherwise \"no\".\n"
    "- specificity: \"concrete\" (names the mechanism, numbers, steps or test for this case, even tersely) | "
    "\"general\" (the same words would fit almost any question in the field) | \"none\".\n"
    "Check any arithmetic yourself. Reply with exactly one JSON object: "
    "{\"relevance\":..., \"correctness\":..., \"completeness\":..., \"verification\":..., \"specificity\":...}"
)
# Tried and not adopted (30 Nov 2026): an "implication" part (states the decision
# or next step) lifted 4s and 5s on the tuning folds but not on held-out fold 4.

_KEYS = ("relevance", "correctness", "completeness", "verification", "specificity")
_PART_VALUES = {
    "relevance": ("yes", "partly", "no"),
    "correctness": ("sound", "flawed", "wrong", "unclear"),
    "completeness": ("complete", "partial", "missing"),
    "verification": ("yes", "no"),
    "specificity": ("concrete", "general", "none"),
}

CHECKLIST_SYSTEM = (
    "You are a senior interviewer for the role described, marking one spoken answer from a screening interview.\n"
    "First, from the question alone, list in \"needs\" the 4 things a strong spoken answer covers, most important "
    "first, at most 12 words each: items 1 and 2 are the core approach; items 3 and 4 are what separates an excellent "
    "answer from an adequate one - the check, limit, risk, trade-off, decision or follow-up this question turns on.\n"
    "Then mark the answer:\n"
    "- points, one per item: \"yes\" if the answer does it, in any words, as a concrete step that does the same job, "
    "or by another sound route to the same end; \"partly\" if it touches it without saying what to do; \"no\" "
    "otherwise. Credit only what was said, never what they probably meant.\n"
    "- correctness: \"sound\" (method, reasoning and numbers are right) | \"flawed\" (a real error, an invalid "
    "comparison or a risky step) | \"wrong\" (the core approach fails the question or would cause harm) | "
    "\"unclear\" (too little to judge). Leaving something out is not an error.\n"
    "- verification: \"yes\" if it names a concrete check, limit, safeguard or follow-up; otherwise \"no\".\n"
    "- usable: \"yes\" if it offers an approach of its own; \"no\" if it only names a topic, says it does not "
    "know, or does not answer.\n"
    "Do not reward length, fluency or confidence, and do not penalise plain or terse wording. Check any arithmetic "
    "yourself. Reply with one JSON object: {\"needs\":[\"...\"],\"points\":{\"1\":\"yes\"},"
    "\"correctness\":...,\"verification\":...,\"usable\":...}"
)
# Tried and not adopted (log.md, round 28): asking the model for a 1-5 score,
# and marking against the points prepared for the follow-ups (bank_probes.py).
# A strong answer often takes another valid route than the prepared points.

_MARKS = {"yes": 1.0, "partly": 0.5, "no": 0.0}
_CHECKLIST_VALUES = {
    "correctness": ("sound", "flawed", "wrong", "unclear"),
    "verification": ("yes", "no"),
    "usable": ("yes", "no"),
}


def enabled() -> bool:
    from buddy.config import get_properties

    return get_properties().improved and os.environ.get("BUDDY_POST_SESSION_RESCORE", "true").strip().lower() not in (
        "0", "false", "no", "off")


def parse_parts(text: str) -> Optional[dict[str, str]]:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        raw = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    out = {}
    for key in _KEYS:
        value = raw.get(key)
        value = value.strip().lower() if isinstance(value, str) else None
        if value not in _PART_VALUES[key]:
            return None
        out[key] = value
    return out


def parse_checklist(text: str) -> Optional[dict[str, Any]]:
    """The model's marks, or None when a part is missing or not allowed."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        raw = json.loads(match.group(0))
    except ValueError:
        return None
    needs = raw.get("needs")
    points = raw.get("points")
    if not isinstance(needs, list) or not isinstance(points, dict) or not 3 <= len(needs) <= 5:
        return None
    marks = [str(points.get(str(i)) or "").strip().lower() for i in range(1, len(needs) + 1)]
    if any(mark not in _MARKS for mark in marks):
        return None
    out: dict[str, Any] = {"checklist": [{"need": " ".join(str(need).split())[:200], "met": mark}
                                         for need, mark in zip(needs, marks)]}
    for key, allowed in _CHECKLIST_VALUES.items():
        value = str(raw.get(key) or "").strip().lower()
        if value not in allowed:
            return None
        out[key] = value
    return out


def _ask(brain: Any, system: str, user: str, max_tokens: int, parse: Any, session_id: Optional[str]) -> Any:
    """One grading call, parsed; None when the call or the reply failed."""
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs

    try:
        result = brain.call(BrainCallArgs(
            model=None, system=system, user=user, maxTokens=max_tokens, reasoningEffort="minimal",
            sessionId=session_id, callType="m5_answer_rescore", temperature=0.0, expectJson=True,
        ))
    except Exception as err:  # noqa: BLE001 - the other grading, or the live score, stands
        logger.warning("[AnswerRescorer] background model unavailable for one grading %s",
                       {"sessionId": session_id, "error": type(err).__name__})
        return None
    return parse(result.text)


def rescore(brain: Any, *, question: str, answer: str, role: str = "", session_id: Optional[str] = None,
            live_dims: Optional[dict] = None) -> Optional[dict[str, Any]]:
    """{"score": 1-5, "parts": {...}, "checklist": [{"need", "met"}]} from the
    background model, or None. The score is the mean of the two gradings."""
    if not (question or "").strip() or len((answer or "").split()) < 3:
        return None
    user = json.dumps({"role": role, "question": question, "answer": answer}, ensure_ascii=False)
    parts = _ask(brain, PARTS_SYSTEM, user, 120, parse_parts, session_id)
    marks = _ask(brain, CHECKLIST_SYSTEM, user, 420, parse_checklist, session_id)
    scores = []
    if parts is not None:
        # The parts only the live conversation can tell (whose work it was, a
        # contradiction with the résumé, a non-answer) come from the live judge.
        merged = {**(live_dims or {}), **parts}
        merged.setdefault("intent", "answer")
        scores.append(rescore_score(merged))
    if marks is not None:
        scores.append(checklist_score(marks, live_dims))
    scores = [s for s in scores if s is not None]
    if not scores:
        return None
    return {"score": round(sum(scores) / len(scores), 2), "parts": parts, "checklist": (marks or {}).get("checklist")}


# Weight of the live judge in the final answer score (the rest is the background
# model). The live judge sees the conversation so far and scores the same answer
# ~0.7 higher in context, mostly on weaker answers; the background model sees
# only the question and the answer. 0.2 was chosen on role folds 1-2 of the eval
# workbook once the background score was the mean of two gradings (it was 0.4).
LIVE_WEIGHT = 0.2


def combine(live: Optional[float], background: Optional[float]) -> Optional[float]:
    """The final answer score: 0.2 x live + 0.8 x background, not rounded."""
    if background is None:
        return live
    if live is None:
        return background
    return round(LIVE_WEIGHT * live + (1 - LIVE_WEIGHT) * background, 2)


def rescore_score(dims: dict) -> int:
    """The rubric ladder for the background model's stricter parts: a named
    verification step lifts the answer one level (the rubric's 4 is "the main
    requirement and a verification step"), and terse but sound expert wording is
    not capped as "general". Tuned on role folds 1-3 of the eval workbook only."""
    from buddy.services.buddy.brain.answer_assessment import answer_score

    base = answer_score(dims)
    if base is None or dims.get("intent") not in (None, "answer") or dims.get("relevance") == "no" \
            or dims.get("correctness") in ("wrong", "flawed"):
        return base
    score = {"missing": 2, "partial": 3, "complete": 4}.get(dims.get("completeness") or "", 3)
    if dims.get("verification") == "yes":
        score = min(5, score + 1)
    if dims.get("specificity") == "none":
        score = min(score, 2)
    if dims.get("relevance") == "partly" or dims.get("contradiction") in ("resume", "earlier"):
        score = min(score, 3 if dims.get("relevance") == "partly" else 2)
    return score


def checklist_score(marks: dict[str, Any], live_dims: Optional[dict] = None) -> Optional[float]:
    """The marks on the interview rubric's 1-5 anchors:
      1       the approach is wrong, or there is nothing usable
      2       covers under a fifth of what the question needs, or has a real error
      2.5-4   a sound approach, higher the more of the checklist it covers
      +1      and it names a check, limit, safeguard or follow-up
    The parts only the live conversation can tell (a non-answer, a contradiction
    with the résumé or an earlier answer) come from the live judge. The limits
    were chosen on role folds 1-2 of the eval workbook."""
    from buddy.services.buddy.brain.answer_assessment import answer_score

    live = live_dims or {}
    if live.get("intent") not in (None, "answer"):
        return answer_score(live)
    met = [_MARKS[item["met"]] for item in marks["checklist"]]
    covered = sum(met) / len(met)
    correctness = marks["correctness"]
    if correctness == "wrong" or covered == 0 and correctness == "unclear" and marks["usable"] == "no":
        return 1
    if covered < 0.2:
        score = 2
    elif correctness == "flawed":
        score = 3 if covered >= 0.9 else 2
    else:
        score = round(2.5 + 1.5 * covered + (marks["verification"] == "yes"), 2)
    return min(score, 2) if live.get("contradiction") in ("resume", "earlier") else score
