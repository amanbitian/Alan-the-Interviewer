"""Post-session answer scoring on the background model (improved mode only).

The live judge is the small fast model: it decides the next question within a
couple of seconds, and its 1-5 answer score is a by-product. Once the
interview is over there is no latency budget to protect, so each question's
answer is scored again by the larger background model with a short prompt
that asks only for the parts the score is built from. The rubric mapping is
the same code (`answer_assessment.answer_score`); only the judge changes.

Used by the question-bank verdict (domain_scoring_pipeline). Off with
ALAN_POST_SESSION_RESCORE=false. Never raises: a failed call keeps the live score.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Optional

logger = logging.getLogger("alan.answer_rescorer")

RESCORE_SYSTEM = (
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
_VALUES = {
    "relevance": ("yes", "partly", "no"),
    "correctness": ("sound", "flawed", "wrong", "unclear"),
    "completeness": ("complete", "partial", "missing"),
    "verification": ("yes", "no"),
    "specificity": ("concrete", "general", "none"),
}
_OPTIONAL: dict[str, str] = {}


def enabled() -> bool:
    from alan.config import get_properties

    return get_properties().improved and os.environ.get("ALAN_POST_SESSION_RESCORE", "true").strip().lower() not in (
        "0", "false", "no", "off")


def parse(text: str) -> Optional[dict[str, str]]:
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
        value = raw.get(key, _OPTIONAL.get(key))
        value = value.strip().lower() if isinstance(value, str) else None
        if value not in _VALUES[key]:
            return None
        out[key] = value
    return out


def rescore(brain: Any, *, question: str, answer: str, role: str = "", session_id: Optional[str] = None,
            live_dims: Optional[dict] = None) -> Optional[dict[str, Any]]:
    """{"dims": ..., "score": 1-5} from the background model, or None."""
    from alan.services.alan.brain.answer_assessment import answer_score
    from alan.services.alan.brain.brain_llm_client import BrainCallArgs

    if not (question or "").strip() or len((answer or "").split()) < 3:
        return None
    try:
        result = brain.call(BrainCallArgs(
            model=None, system=RESCORE_SYSTEM,
            user=json.dumps({"role": role, "question": question, "answer": answer}, ensure_ascii=False),
            maxTokens=120, reasoningEffort="minimal", sessionId=session_id, callType="m5_answer_rescore",
            temperature=0.0, expectJson=True,
        ))
    except Exception as err:  # noqa: BLE001 - the live score stands
        logger.warning("[AnswerRescorer] background model unavailable; live score kept %s",
                       {"sessionId": session_id, "error": type(err).__name__})
        return None
    dims = parse(result.text)
    if dims is None:
        return None
    # The parts only the live conversation can tell (whose work it was, a
    # contradiction with the résumé, a non-answer) come from the live judge.
    merged = {**(live_dims or {}), **dims}
    merged.setdefault("intent", "answer")
    return {"dims": merged, "score": rescore_score(merged), "latencyMs": result.latencyMs}


# Weight of the live judge in the final answer score (the rest is the background
# model). The live judge sees the conversation so far and scores the same answer
# ~0.7 higher in context, mostly on weaker answers; the background model sees
# only the question and the answer. 0.4 was chosen on role folds 1-3 of the eval
# workbook (candidate mean error 0.30 -> 0.18, weak-candidate bias +0.40 -> +0.09).
LIVE_WEIGHT = 0.4


def combine(live: Optional[float], background: Optional[float]) -> Optional[float]:
    """The final answer score: 0.4 x live + 0.6 x background, not rounded.

    Was: the mean of the two rounded half up, which turned every 3-and-4 pair
    into a 4 and, with the live judge's leniency, put weak candidates ~0.4 above
    the reviewers' scores."""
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
    from alan.services.alan.brain.answer_assessment import answer_score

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
