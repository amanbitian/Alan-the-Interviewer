"""Local addition (no TypeScript counterpart) — pre-warm the live prompts.

The per-turn evaluator (`m4_evaluator_fast`, or `m4_domain` on the
domain-expertise track) sends the same ~3,500-token system prompt on every
candidate answer. A local server reuses its work on that prefix only while the
prefix is still in its cache; on a cold cache the model re-reads the whole
prompt first, which measured 22-31 s on the recorded local sessions against
~3 s warm.

`warm_up_evaluator` asks the LLM client to prime that cache. It is called when
a session's plan becomes ready (the planner call has just displaced whatever
the server held) and again when the interview starts, so the first answer —
and the first answer after a resume — is evaluated warm. It runs on a daemon
thread inside the client, never raises, and does nothing when
BUDDY_LLM_WARM_UP is off or the evaluator's model is not served locally.

The follow-up writer (`dynamic_followup`) has a system prompt of its own
(~1,100 tokens), sent as a second call on the turns where the plan has no
scripted follow-up. The one recorded follow-up re-read 1,495 of its 1,500
prompt tokens: 9.7 s of a 10.5 s call. `include_followup=True` primes that
prompt as well, FIRST, with the evaluator's LAST: a server that keeps one
cached prompt per model then still ends up holding the evaluator's, and a
server that keeps several holds both. It is asked for only when the plan
becomes ready, where a wasted prompt read costs the candidate nothing; at
interview start the evaluator is warmed alone, exactly as before, so the
first answer can never wait on the extra read.
"""
from __future__ import annotations

import logging
from typing import Optional

from buddy.config import get_properties
from buddy.container import Container

logger = logging.getLogger("buddy.evaluator_warm_up")

# Tracks whose live turns are not evaluated by an M4 prompt handled here (the
# technical track, where present, warms its own prompt).
_SKIPPED_INTERVIEW_TYPES = ("technical_interview",)

# Prompt key and call type of the follow-up writer (DynamicFollowup.generate).
FOLLOWUP_PROMPT_KEY = "dynamic_followup"
FOLLOWUP_CALL_TYPE = "dynamic_followup"


def evaluator_prompt_for(interview_type: Optional[str]) -> Optional[tuple[str, str]]:
    """(prompt key, call type) of the live evaluator for a session's track."""
    from buddy.services.buddy.brain.domain_interview import BUDDY_DOMAIN_INTERVIEW_TYPE, DOMAIN_PROMPT_KEYS

    if interview_type in _SKIPPED_INTERVIEW_TYPES:
        return None
    if interview_type == BUDDY_DOMAIN_INTERVIEW_TYPE:
        return (DOMAIN_PROMPT_KEYS["m4"], "m4_domain")
    return ("m4_evaluator_fast", "m4_evaluator_fast")


def warm_up_evaluator(
    interview_type: Optional[str], track_challenge_id: Optional[int], *, include_followup: bool = False
) -> None:
    try:
        if not getattr(get_properties().llm, "warm_up", False):
            return
        target = evaluator_prompt_for(interview_type)
        if target is None:
            return
        prompt_key, call_type = target

        from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
        from buddy.services.buddy.brain.prompt_store import PromptStore

        client = Container.get(BrainLlmClient)
        warm_up = getattr(client, "warm_up", None)
        if not callable(warm_up):
            return
        store = Container.get(PromptStore)
        cfg = store.try_get_system_prompt_with_model(prompt_key, track_challenge_id)
        if cfg is None:
            return

        warm_up_sequence = getattr(client, "warm_up_sequence", None)
        if include_followup and callable(warm_up_sequence):
            followup = _followup_prompt(store, track_challenge_id)
            if followup is not None:
                # Order matters: the evaluator's prompt is primed last.
                warm_up_sequence(
                    [
                        (FOLLOWUP_CALL_TYPE, followup.content, followup.modelName),
                        (call_type, cfg.content, cfg.modelName),
                    ]
                )
                return
        warm_up(call_type, cfg.content, cfg.modelName)
    except Exception as err:  # noqa: BLE001 — a failed warm-up must never fail a session
        logger.warning(
            "[EvaluatorWarmUp] skipped %s",
            {"interviewType": interview_type, "trackChallengeId": track_challenge_id, "error": str(err)},
        )


def _followup_prompt(store, track_challenge_id: Optional[int]):
    """The follow-up writer's prompt row, or None. A problem here must not cost
    the evaluator its warm-up, so it is caught on its own."""
    try:
        return store.try_get_system_prompt_with_model(FOLLOWUP_PROMPT_KEY, track_challenge_id)
    except Exception as err:  # noqa: BLE001
        logger.warning("[EvaluatorWarmUp] follow-up prompt not warmed %s", {"error": str(err)})
        return None
