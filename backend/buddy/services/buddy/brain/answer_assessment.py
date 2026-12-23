"""Multi-part answer assessment (improved fidelity mode).

The live evaluator used to return one label per answer ("specific",
"tooGeneric", …), which mixed up several separate questions. A small live
model often got the label wrong while getting the parts right, and the label
only ever asked "is this concrete, first-hand evidence?" — never "is it
right?". A confident, specific, wrong answer ("retrain and promote whenever
drift crosses the threshold") passed as a good answer.

So the evaluator also fills eight short fields ("dims"), and this module —
plain code, no model — combines them into the final label, the follow-up
decision, what the follow-up should ask for, and a 1-5 answer score on the
same anchors a human grader uses. The model proposes; code decides.
Production mode never calls this.

  relevance      yes | partly | no          does it address the question asked
  specificity    concrete | general | none  names, numbers, steps, artifacts
  completeness   complete | partial | missing   everything the question asked for
  evidence       own_work | team | hypothetical | none   whose work it describes
  intent         answer | refusal | dont_know | question | meta
  contradiction  none | resume | earlier    conflicts with the résumé or an earlier answer
  correctness    sound | flawed | wrong | unclear   is the method or reasoning right
  verification   yes | no                    includes a check, limitation, trade-off or failure handling

Answer score (`answer_score`), on the anchors of the 1-5 interview rubric:
  1  incorrect, or no usable evidence for the main requirement
  2  one relevant idea, but a major error or omission prevents a workable answer
  3  a plausible core approach that misses a material part of the task
  4  substantially correct, but omits a useful validation, limitation or check
  5  the core task plus the relevant verification, trade-offs or constraints
Length never enters it: a long answer with a wrong method scores 1.
"""
from __future__ import annotations

import re
from typing import Any, Optional

DIMENSIONS: dict[str, tuple[str, ...]] = {
    "relevance": ("yes", "partly", "no"),
    "specificity": ("concrete", "general", "none"),
    "completeness": ("complete", "partial", "missing"),
    "evidence": ("own_work", "team", "hypothetical", "none"),
    "intent": ("answer", "refusal", "dont_know", "question", "meta"),
    "contradiction": ("none", "resume", "earlier"),
    "correctness": ("sound", "flawed", "wrong", "unclear"),
    "verification": ("yes", "no"),
}
_ALIASES = {"own": "own_work", "ownwork": "own_work", "first_hand": "own_work", "self": "own_work",
            "dontknow": "dont_know", "don't_know": "dont_know", "unknown": "dont_know", "true": "yes", "false": "no",
            "specific": "concrete", "generic": "general", "vague": "general", "full": "complete",
            "correct": "sound", "right": "sound", "valid": "sound", "partly_correct": "flawed", "partial": "partial",
            "incorrect": "wrong", "invalid": "wrong", "n/a": "unclear", "na": "unclear"}

GOOD = frozenset({"specific", "livenessComplied"})
# Labels a model gives to a real but weak answer that the dimensions can overturn.
_UPGRADABLE_GENERAL = frozenset({"tooGeneric", "knowledgeThin"})
_UPGRADABLE_DOMAIN = frozenset({"insufficient", "workflowFragmented"})
_WORKFLOW_STAGES = frozenset({"practical_workflow", "multi_step_workflow"})
_BANK_STAGE = re.compile(r"^bank\d+\Z")  # question_bank.py stages
_OWNERSHIP_STAGES_PREFIX = ("employment", "projectFocus", "roleCredibility")
# A question that itself asks for a hypothetical ("how would you…") may get one.
_HYPOTHETICAL_QUESTION = re.compile(r"\b(would you|how would|if you|imagine|suppose)\b", re.I)

# What a follow-up should ask for, by the first missing part. Hints, not
# questions: the follow-up writer and the plan's branches turn them into words.
# None of them gives away the answer.
FOCUS_HINTS = {
    "relevance": "The answer missed part of the question; ask the missing part again, more simply.",
    "correctness": "Ask, neutrally, how they would check that this approach actually works, or what could make it fail.",
    "specificity": "Ask for one concrete example from their own work: what they used, the steps or the numbers.",
    "completeness": "Ask for the part of the question they did not cover.",
    "evidence_team": "Ask which part they did or decided themselves.",
    "evidence_hypothetical": "Ask for a time they actually did this, and what they did.",
    "contradiction": "Ask them, neutrally, to clarify how this fits with what they said earlier.",
}


def parse_dims(raw: Any) -> Optional[dict[str, str]]:
    """The evaluator's `dims` object, normalised. None when absent or unusable."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, str] = {}
    for key, allowed in DIMENSIONS.items():
        value = raw.get(key)
        if isinstance(value, bool):
            value = "yes" if value else "no"
        if not isinstance(value, str):
            continue
        v = value.strip().lower().replace(" ", "_").replace("-", "_")
        v = _ALIASES.get(v, v)
        if v in allowed:
            out[key] = v
    return out or None


def focus(dims: dict[str, str], established: frozenset[str] | set[str] = frozenset()) -> Optional[str]:
    """The first missing part of the answer, as a key of FOCUS_HINTS, skipping
    parts an earlier answer in this stage already established."""
    order = (
        ("contradiction", dims.get("contradiction") in ("resume", "earlier")),
        ("relevance", dims.get("relevance") == "partly"),
        ("correctness", dims.get("correctness") in ("flawed", "wrong")),
        ("evidence_hypothetical", dims.get("evidence") == "hypothetical"),
        ("specificity", dims.get("specificity") in ("general", "none")),
        ("evidence_team", dims.get("evidence") == "team"),
        ("completeness", dims.get("completeness") in ("partial", "missing")),
    )
    for key, missing in order:
        if missing and key not in established:
            return key
    return None


def established_by(dims: Optional[dict[str, str]]) -> set[str]:
    """The evidence parts this answer established, for the per-stage ledger: a
    later follow-up in the same stage never asks for them again."""
    if not dims or dims.get("intent") not in (None, "answer"):
        return set()
    out = set()
    if dims.get("specificity") == "concrete":
        out.add("specificity")
    if dims.get("evidence") == "own_work":
        out |= {"evidence_team", "evidence_hypothetical"}
    if dims.get("completeness") == "complete":
        out.add("completeness")
    if dims.get("relevance") == "yes":
        out.add("relevance")
    if dims.get("correctness") == "sound":
        out.add("correctness")
    return out


def answer_score(dims: Optional[dict[str, str]]) -> Optional[int]:
    """1-5 on the interview rubric's anchors (see the module docstring), from
    the parts only. None when there are no parts or the turn was not an answer
    to grade (a meta request or a question from the candidate)."""
    if not dims:
        return None
    intent = dims.get("intent")
    if intent in ("meta", "question"):
        return None
    if intent in ("refusal", "dont_know") or dims.get("relevance") == "no":
        return 1
    correctness = dims.get("correctness")
    if correctness == "wrong":
        return 1
    if correctness == "flawed":
        return 2
    completeness = dims.get("completeness")
    score = {"missing": 2, "partial": 3, "complete": 4}.get(completeness or "", 3)
    if score == 4 and dims.get("verification") == "yes":
        score = 5
    specificity = dims.get("specificity")
    if specificity == "none":
        score = min(score, 2)
    elif specificity == "general":
        score = min(score, 3)
    if dims.get("relevance") == "partly":
        score = min(score, 3)
    if dims.get("contradiction") in ("resume", "earlier"):
        score = min(score, 2)
    return score


def assess(evaluation: dict, dims: Optional[dict[str, str]], *, domain: bool, stage_id: str,
           depth_remaining: Optional[int] = None, question: str = "",
           established: frozenset[str] | set[str] = frozenset()) -> tuple[dict, list[str]]:
    """Combine the model's label with the dimensions. Returns the (possibly
    changed) evaluation and a list of the changes made, for the log and the
    stored payload. Meta turns and evaluations without dims are left alone.

    `established` is the stage's evidence ledger: parts an earlier answer in
    this stage already showed. A follow-up never asks for them again, and a
    weak answer whose only gaps are already established moves on."""
    if not dims or evaluation.get("nextQuestionCategory") == "no":
        return evaluation, []
    if _HYPOTHETICAL_QUESTION.search(question or "") and dims.get("evidence") == "hypothetical":
        dims = {**dims, "evidence": "own_work"}  # the question asked for a hypothetical; that is an answer
    if _BANK_STAGE.match(stage_id or "") and dims.get("evidence") in ("hypothetical", "team", "none"):
        dims = {**dims, "evidence": "own_work"}  # a bank case question asks for a solution, not a past project
    ev = dict(evaluation)
    notes: list[str] = []
    label = ev.get("classification")
    relevance = dims.get("relevance")
    if relevance and not ev.get("answeredQuestion"):
        ev["answeredQuestion"] = relevance
    elif relevance == "no" and ev.get("answeredQuestion") == "yes":
        ev["answeredQuestion"] = "no"
        notes.append("relevance:no overrides answeredQuestion:yes")

    intent = dims.get("intent")
    if intent == "dont_know":
        ev["dontKnow"] = True
    elif intent == "refusal" and label in GOOD:
        ev["classification"] = "evasive"
        notes.append("refusal is not a good answer")

    contradiction = dims.get("contradiction")
    if contradiction in ("resume", "earlier"):
        ev["contradiction"] = contradiction
        if not domain and ev.get("classification") not in ("inconsistent", "dateConflict", "gapOrOverlap"):
            ev["classification"] = "inconsistent"
            notes.append(f"contradiction:{contradiction} -> inconsistent")

    label = ev.get("classification")
    weak_label = "insufficient" if domain else "tooGeneric"
    correctness = dims.get("correctness")
    if label in GOOD:
        downgrade = None
        if correctness in ("wrong", "flawed"):
            # Concrete but not right is not a good answer, however detailed.
            downgrade = weak_label if domain else "knowledgeThin"
        elif dims.get("evidence") == "hypothetical" or dims.get("specificity") == "none":
            downgrade = weak_label
        elif dims.get("specificity") == "general" and dims.get("completeness") != "complete":
            downgrade = weak_label
        elif dims.get("completeness") == "missing":
            downgrade = weak_label
        elif dims.get("completeness") == "partial" and domain and stage_id in _WORKFLOW_STAGES:
            downgrade = "workflowFragmented"
        elif dims.get("evidence") == "team" and not domain and stage_id.startswith(_OWNERSHIP_STAGES_PREFIX):
            downgrade = "ownershipUnclear"
        if downgrade:
            ev["classification"] = downgrade
            notes.append(f"specific -> {downgrade} ({focus(dims)})")
    elif (label in (_UPGRADABLE_DOMAIN if domain else _UPGRADABLE_GENERAL)
          and relevance == "yes" and dims.get("specificity") == "concrete" and dims.get("completeness") == "complete"
          and dims.get("evidence") == "own_work" and dims.get("contradiction", "none") == "none"
          and correctness in (None, "sound") and intent in (None, "answer")):
        ev["classification"] = "specific"
        notes.append(f"{label} -> specific (every part present)")

    original = evaluation.get("classification")
    final = ev.get("classification")
    if final != original:
        if final in GOOD:
            ev["needsFollowup"] = False
            ev["followupHint"] = None
        else:
            ev["needsFollowup"] = depth_remaining is None or depth_remaining > 0
    if final not in GOOD:
        key = focus(dims, established)
        if key is None and focus(dims) is not None and ev.get("answeredQuestion") != "no":
            # Every gap in this answer was already covered earlier in the stage:
            # asking for it again is the repeat the ledger exists to prevent.
            ev["needsFollowup"] = False
            notes.append(f"gap {focus(dims)} already established in this stage; no follow-up")
        elif key and (not ev.get("followupHint") or original in GOOD or key == "correctness"):
            ev["followupHint"] = FOCUS_HINTS[key]
        ev["followupFocus"] = key
    score = answer_score(dims)
    if score is not None:
        ev["answerScore"] = score
        if _BANK_STAGE.match(stage_id or ""):
            # Recruiter question bank (question_bank.py): the question is a case to
            # solve, not a claim about past work, so a good answer (4-5) moves on
            # and a weaker one is probed on its method, never on "your own project".
            if score >= 4:
                if ev.get("classification") not in GOOD or ev.get("needsFollowup"):
                    notes.append(f"bank answer scored {score}; no follow-up")
                ev["classification"] = "specific"
                ev["needsFollowup"] = False
                ev["followupHint"] = None
                ev.pop("followupFocus", None)
            else:
                key = focus(dims, established)
                if key is not None:
                    ev["followupFocus"] = key
                    ev["followupHint"] = FOCUS_HINTS[key]
    ev["dims"] = dims
    return ev, notes
