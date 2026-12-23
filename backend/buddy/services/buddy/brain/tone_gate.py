"""Port of brain/ToneGate.ts — Brain Tone Gate (regex-based, no LLM).

Port of orchestrator._tone_gate from ai_interviewer_brain/orchestrator.py.
Production tone enforcement is deterministic — the tone_check Sonnet pass
is reserved for offline batch audit (NOT live path).

Returns a sanitised question + a list of fired rules (for audit). When
the question contains a forbidden phrase, the gate either rewrites it
(preferred) or, if too damaged, escalates to a generic neutral fallback.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Optional, TypedDict

from buddy.config import get_properties
from buddy.services.buddy.brain._js_compat import JsGlobalRegex, js_regex, js_trim


class ToneGateResult(TypedDict):
    question: str
    rulesFired: list[str]
    # True if the question was replaced wholesale due to severe tone failure.
    replaced: bool


@dataclass
class _ToneRule:
    id: str
    # Trigger pattern. A module-level JS `/gi` regex: `.test()` advances its
    # `lastIndex`, and the severe rules `break` straight after a successful
    # test without the reset a `.replace()` would do — so the NEXT call (any
    # session; the regexes are process-wide in the TS too) resumes scanning
    # from that offset. JsGlobalRegex reproduces that exactly.
    pattern: JsGlobalRegex
    # Replacement string (used when only soft rewrite is needed).
    replacement: Optional[str] = None
    # Severe rules force a wholesale fallback rewrite.
    severe: bool = False


RULES: list[_ToneRule] = [
    # Filler / robotic — strip
    _ToneRule("filler.greatAnswer", JsGlobalRegex(r"\b(great answer|perfect answer)[!.,—-]*\s*", "gi"), ""),
    _ToneRule(
        "filler.thankYouForSharing",
        JsGlobalRegex(r"\b(thank(s)? you (so much )?for sharing( that)?)[!.,—-]*\s*", "gi"),
        "",
    ),
    _ToneRule("filler.thatsVeryHelpful", JsGlobalRegex(r"\b(that(?:'s| is) very helpful)[!.,—-]*\s*", "gi"), ""),
    # Accusatory — replace whole question
    _ToneRule("accusatory.prove", JsGlobalRegex(r"\bprove\b", "gi"), severe=True),
    _ToneRule("accusatory.actually", JsGlobalRegex(r"\b(do you actually|did you actually)\b", "gi"), severe=True),
    _ToneRule("accusatory.howDoIKnow", JsGlobalRegex(r"\bhow do I know\b", "gi"), severe=True),
    _ToneRule("accusatory.canYouVerify", JsGlobalRegex(r"\bcan you verify\b", "gi"), severe=True),
    _ToneRule("accusatory.really", JsGlobalRegex(r"\b(did you really|do you really)\b", "gi"), severe=True),
]

NEUTRAL_FALLBACK = "Could you walk me through that in a bit more detail?"

_MULTI_WS = js_regex(r"\s{2,}", "g")
_LEADING_PUNCT = js_regex(r"^[\s,;:—-]+")


def reset_tone_gate_state() -> None:
    """Test hook: zero every rule's `lastIndex` (a fresh Node process)."""
    for rule in RULES:
        rule.pattern.last_index = 0


_STATE_LOCK = threading.Lock()


def apply_tone_gate(question: str) -> ToneGateResult:
    """Apply tone rules to a candidate question. Idempotent — calling twice
    produces the same result."""
    # The rules share `lastIndex` state across calls (as the TS module-level
    # /gi regexes do). Node runs one call at a time; Python request/job threads
    # don't, so serialise to keep each call's view of that state consistent.
    with _STATE_LOCK:
        if get_properties().improved:
            # B14 (improved mode): start every call from a clean regex state,
            # so a phrase that fired on the previous call (any session) can't
            # make the next call scan from a stale offset and miss it.
            reset_tone_gate_state()
        return _apply_tone_gate(question)


def _apply_tone_gate(question: str) -> ToneGateResult:
    working = question
    fired: list[str] = []
    severe = False

    for rule in RULES:
        if rule.pattern.test(working):
            fired.append(rule.id)
            if rule.severe:
                severe = True
                break
            working = rule.pattern.replace(working, rule.replacement if rule.replacement is not None else "")

    if severe:
        return {"question": NEUTRAL_FALLBACK, "rulesFired": fired, "replaced": True}

    # Collapse whitespace introduced by removals.
    working = js_trim(_MULTI_WS.sub(" ", working))
    # Strip leading punctuation orphaned by filler removal: ", and so on" → "and so on".
    working = _LEADING_PUNCT.sub("", working, count=1)
    # If we stripped everything, fallback.
    if len(working) == 0:
        return {"question": NEUTRAL_FALLBACK, "rulesFired": fired, "replaced": True}
    return {"question": working, "rulesFired": fired, "replaced": False}


def has_severe_tone(text: str) -> bool:
    """Local addition. Whether `text` trips one of the accusatory ("severe")
    rules — checked STATELESSLY, straight on each rule's compiled pattern, so it
    neither reads nor moves the `lastIndex` state `apply_tone_gate` carries
    between calls. Used to drop an acknowledgement on its own instead of
    letting it take the whole turn down (see BrainOrchestrator)."""
    if not isinstance(text, str) or not text:
        return False
    return any(rule.severe and rule.pattern.regex.search(text) is not None for rule in RULES)
