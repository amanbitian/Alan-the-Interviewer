"""Port of brain/DomainEvaluatorPayload.ts — M4 domain / M4 v13 response →
the shared evaluation wire shape.

Its own module (rather than a helper inside ResponseEvaluator) so it can be
unit tested without pulling in BrainLlmClient.
"""
from __future__ import annotations

from typing import Any

from buddy.services.buddy.brain._js_compat import js_trim


def adapt_domain_evaluator_payload(value: Any) -> Any:
    """Re-key an `ack`-emitting M4 response onto the shared evaluation shape.

    The domain prompt's 11-field output — and the general-track M4 v13 prompt,
    which shares the same ack contract — calls the acknowledgement `ack` (and
    adds `chosenShape` / `ackReasoning`, which the schema strips; the v13 path
    reads them off the raw object before validation). Everything that speaks
    Buddy's next turn reads `acknowledgement`, so without this the bridge phrase
    the prompt just wrote is silently dropped on every turn.

    A `skip` turn is specified to return `ack: ""`. That becomes None here
    rather than an empty string, so the orchestrator's prepend treats it as
    "say nothing" instead of gluing a stray space onto the next question.
    """
    if not isinstance(value, dict):
        return value
    obj = dict(value)
    if obj.get("acknowledgement") is None and isinstance(obj.get("ack"), str):
        ack = js_trim(obj["ack"])
        obj["acknowledgement"] = ack if len(ack) > 0 else None
    return obj
