"""Port of server/services/alan/brain/JsonRepair.ts.

JSON repair utilities — best-effort recovery for LLM JSON output that has
been truncated by max_tokens or wrapped in markdown fences.

Faithful port of:
  - response_evaluator._extract_json
  - response_evaluator._repair_truncated_json
  - prompt_plan_generator._repair_truncated_json

The two repair strategies behave slightly differently — the M4 evaluator
version preserves dangling-string content (because reasoning text inside a
string is the most likely truncation point); the M1 plan generator version
walks back to the last well-formed boundary. Both are exported here.

Python notes: `JSON.parse` semantics are reproduced by `_try_parse` (rejects
NaN/Infinity, which `json.loads` would otherwise accept; a parsed JSON `null`
counts as a failure exactly like the TS `parsed !== null` checks). Regexes use
`\\Z` where the TS used `$` without the `m` flag (end of string only).
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Optional

from buddy.services.buddy.brain.types._zod import JS_S, js_trim

logger = logging.getLogger("buddy.json_repair")

# `\s` spelled as the JS whitespace class (Python's `\s` differs on \x1c-\x1f,
# \x85 and the BOM).
_FENCE_OPEN_RE = re.compile("^```(?:json)?[" + JS_S + "]*")
_FENCE_CLOSE_RE = re.compile("[" + JS_S + "]*```\\Z")
_FIRST_OBJECT_RE = re.compile(r"\{[\s\S]*\}")
_UNESCAPED_QUOTE_RE = re.compile(r'(?<!\\)"')
_TRAILING_WS_RE = re.compile("[" + JS_S + "]+\\Z")
_TRAILING_COMMA_RE = re.compile(r",\Z")
_TRAILING_BACKSLASHES_RE = re.compile(r"\\+\Z")


def extract_json(raw: str) -> str:
    """Strip markdown fences and extract the first JSON object from raw text.
    Mirrors response_evaluator._extract_json.
    """
    s = js_trim(raw or "")
    if s.startswith("```"):
        s = _FENCE_OPEN_RE.sub("", s, count=1)
        s = _FENCE_CLOSE_RE.sub("", s, count=1)
    # Fall back to first {...} block if still not parseable
    m = _FIRST_OBJECT_RE.search(s)
    return m.group(0) if m else s


def _reject_constant(name: str) -> Any:
    raise ValueError(f"invalid JSON constant {name}")


def _js_parse_int(token: str) -> Any:
    # JSON.parse yields doubles: integers beyond 2**53 lose precision there.
    n = int(token)
    return n if abs(n) < 2**53 else float(token)


def _try_parse(text: str) -> Any:
    """Try to JSON.parse; return None on failure."""
    try:
        return json.loads(text, parse_constant=_reject_constant, parse_int=_js_parse_int)
    except (ValueError, TypeError, RecursionError):
        return None


def _count_unescaped_quotes(s: str) -> int:
    """Count of unescaped double-quote characters."""
    return len(_UNESCAPED_QUOTE_RE.findall(s))


def _bracket_balance(s: str) -> "tuple[int, int]":
    return s.count("{") - s.count("}"), s.count("[") - s.count("]")


def repair_truncated_json(raw: str) -> Any:
    """Plan-generator repair: walk back to the last well-formed object/array
    boundary, then close any unbalanced brackets. Drops a trailing comma.

    Mirrors prompt_plan_generator._repair_truncated_json.
    """
    if not raw:
        return None

    for cut in range(len(raw), 0, -1):
        c = raw[cut - 1]
        if c not in ("}", "]", ",", '"'):
            continue

        candidate = raw[:cut]
        opens_brace, opens_brack = _bracket_balance(candidate)
        if opens_brace < 0 or opens_brack < 0:
            continue

        stripped = _TRAILING_COMMA_RE.sub("", _TRAILING_WS_RE.sub("", candidate))
        attempt = stripped + "]" * opens_brack + "}" * opens_brace

        parsed = _try_parse(attempt)
        if parsed is not None:
            return parsed
    return None


# Validates the repaired evaluator dict has the minimum shape downstream
# consumers rely on (orchestrator hard-subscripts `classification`, scorer
# counts rely on a known classification string). Mirrors
# response_evaluator._validate_eval_shape. Mirror of ClassificationSchema in
# types/evaluation.py.
VALID_CLASSIFICATIONS = frozenset(
    [
        "specific",
        "tooGeneric",
        "scopeMismatch",
        "metricUnverified",
        "ownershipUnclear",
        "knowledgeThin",
        "departureVague",
        "dateConflict",
        "gapOrOverlap",
        "inconsistent",
        "evasive",
        # Domain-expertise track (M4 domain prompt) — mirror of
        # ClassificationSchema in types/evaluation.ts.
        "insufficient",
        "workflowFragmented",
        "verificationSubjective",
        "livenessComplied",
        "livenessRefused",
        "livenessSuspicious",
        "unclear",
    ]
)


def _validate_eval_shape(d: Any) -> Optional[Dict[str, Any]]:
    """NOTE: mutates input in place (sole owner is the parsed JSON; safe)."""
    if not isinstance(d, dict):
        return None
    obj = d

    cls = obj.get("classification")
    if not isinstance(cls, str) or cls not in VALID_CLASSIFICATIONS:
        # Silent rejection here would mask prompt/code drift. Surface it.
        logger.warning(
            "[brain/JsonRepair] eval repair rejected — unknown classification: %s",
            json.dumps(cls),
        )
        return None

    conf = obj.get("confidence")
    obj["confidence"] = conf if isinstance(conf, (int, float)) and not isinstance(conf, bool) else 0.5

    if not isinstance(obj.get("reasoning"), str):
        obj["reasoning"] = None
    if not isinstance(obj.get("needsFollowup"), bool):
        obj["needsFollowup"] = _js_truthy(obj.get("needsFollowup"))
    if "followupHint" not in obj:
        obj["followupHint"] = None
    if "acknowledgement" not in obj:
        obj["acknowledgement"] = None
    # Domain track. M4 domain emits `toolStatuses` (array); older domain prompts
    # emit a single `toolStatus` object. Normalise both onto the array here, so
    # the orchestrator iterates one shape and schema unknown-key stripping can
    # never silently drop a ruleout the model actually detected — which is
    # exactly how every ruleout went missing before this. Absent on every
    # general-track response, where this leaves an empty array.
    if not isinstance(obj.get("toolStatuses"), list):
        singular = obj.get("toolStatus")
        # JS `singular && typeof singular === 'object'`: any non-null object —
        # including an empty `{}` and an array — is truthy there.
        obj["toolStatuses"] = [singular] if isinstance(singular, (dict, list)) else []
    obj.pop("toolStatus", None)

    return obj


def _js_truthy(v: Any) -> bool:
    """`Boolean(v)` with JS semantics (empty dict / list are truthy in JS)."""
    if v is None or v is False:
        return False
    if isinstance(v, (dict, list)):
        return True
    if isinstance(v, float) and v != v:  # NaN
        return False
    return bool(v)


def repair_evaluator_json(raw: str) -> Optional[Dict[str, Any]]:
    """Evaluator repair: first tries to preserve partial string content (close
    dangling string in place), then falls back to walking back to the last
    well-formed boundary. Returns a dict only if it has the minimum required
    shape — otherwise None so the caller uses the safe default.

    Mirrors response_evaluator._repair_truncated_json.
    """
    if not raw:
        return None

    # Strategy 1: close dangling string at the current end, then close brackets
    unesc_quotes = _count_unescaped_quotes(raw)
    if unesc_quotes % 2 == 1:
        # Trim any trailing backslash that would escape our closing quote
        s = _TRAILING_BACKSLASHES_RE.sub("", raw)
        opens_brace, opens_brack = _bracket_balance(s)
        if opens_brace >= 0 and opens_brack >= 0:
            attempt = s + '"' + "]" * opens_brack + "}" * opens_brace
            parsed = _try_parse(attempt)
            if parsed is not None:
                validated = _validate_eval_shape(parsed)
                if validated is not None:
                    return validated

    # Strategy 2: walk back to last well-formed boundary
    for cut in range(len(raw), 0, -1):
        c = raw[cut - 1]
        if c not in ("}", "]", ",", '"'):
            continue

        candidate = raw[:cut]
        opens_brace, opens_brack = _bracket_balance(candidate)
        if opens_brace < 0 or opens_brack < 0:
            continue

        unesc_q = _count_unescaped_quotes(candidate)
        stripped = _TRAILING_COMMA_RE.sub("", _TRAILING_WS_RE.sub("", candidate))
        suffix = ('"' if unesc_q % 2 == 1 else "") + "]" * opens_brack + "}" * opens_brace

        parsed = _try_parse(stripped + suffix)
        if parsed is not None:
            validated = _validate_eval_shape(parsed)
            if validated is not None:
                return validated
    return None


def parse_or_repair_plan_json(raw: str) -> Optional[Dict[str, Any]]:
    """Convenience wrapper: try strict parse → extract_json → repair_truncated_json.
    Used by PlanGenerator and EvidenceConsolidator (M5 path).

    Returns `{"value": <parsed>, "repaired": bool}` or None.
    """
    stripped = extract_json(raw)
    direct = _try_parse(stripped)
    if direct is not None:
        return {"value": direct, "repaired": False}

    repaired = repair_truncated_json(stripped)
    if repaired is not None:
        return {"value": repaired, "repaired": True}

    return None


def parse_or_repair_evaluator_json(raw: str) -> Optional[Dict[str, Any]]:
    """Convenience wrapper for M4: tries strict parse first, then validating
    repair. Used by ResponseEvaluator. Caller falls back to a safe default
    (`{classification: 'unclear'}`) if this returns None.

    Returns `{"value": dict, "repaired": bool}` or None.
    """
    stripped = extract_json(raw)
    direct = _try_parse(stripped)
    if direct is not None:
        validated = _validate_eval_shape(direct)
        if validated is not None:
            return {"value": validated, "repaired": False}

    repaired = repair_evaluator_json(stripped)
    if repaired is not None:
        return {"value": repaired, "repaired": True}

    return None


_SNAKE_SEGMENT_RE = re.compile(r"_([a-z0-9])")


def snake_to_camel_deep(value: Any) -> Any:
    """Recursively rewrite snake_case object keys to camelCase. The brain Python
    prototype runs entirely in snake_case; even though our prompts ask for
    camelCase, Sonnet sometimes regresses (especially on long M5 outputs).
    Run this on parsed JSON before schema validation so the schema sees the
    canonical wire shape.
    """
    if isinstance(value, list):
        return [snake_to_camel_deep(v) for v in value]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            camel_key = _SNAKE_SEGMENT_RE.sub(lambda m: m.group(1).upper(), str(k))
            out[camel_key] = snake_to_camel_deep(v)
        return out
    return value


# Normalise snake_case enum values that Sonnet sometimes leaks despite the
# prompt asking for camelCase. Only touches known status / routing strings;
# everything else passes through unchanged.
ENUM_NORMALISATIONS: Dict[str, str] = {
    # TrackStatus
    "likely_true": "likelyTrue",
    "high_risk": "highRisk",
    # RoutingRecommendation
    "proceed_to_next_stage": "proceedToNextStage",
    "recruiter_review": "recruiterReview",
    "request_additional_documentation": "requestAdditionalDocumentation",
    "manual_trust_review": "manualTrustReview",
    "followup_interview": "followupInterview",
    "fraud_ops_review": "fraudOpsReview",
    # CX label
    "excellent": "Excellent",
    "good": "Good",
    "mixed": "Mixed",
    "poor": "Poor",
    "bad": "Bad",
    # EvidenceRow direction
    "requires_followup": "requiresFollowup",
}


def normalise_enum_values_deep(value: Any) -> Any:
    if isinstance(value, list):
        return [normalise_enum_values_deep(v) for v in value]
    if isinstance(value, dict):
        return {k: normalise_enum_values_deep(v) for k, v in value.items()}
    if isinstance(value, str) and ENUM_NORMALISATIONS.get(value):
        return ENUM_NORMALISATIONS[value]
    return value


def coerce_stage_type_deep(value: Any) -> Any:
    """Coerce M1 stageType drift. Sonnet sometimes emits the stage_id in the
    stageType slot (e.g. `stageType: "education"`, `stageType: "opening"`)
    instead of the canonical `openingClosing` / `substantive` enum.

    Mapping (per brain V2 rule "stage_type 'opening_closing' applies to
    opening and closing; all others are 'substantive'"):
      - opening | closing | opening_closing | openingClosing → openingClosing
      - anything else under a `stageType` key → substantive

    Other normalisers run before this, so by the time we get here keys are
    already camelCase.
    """
    if isinstance(value, list):
        return [coerce_stage_type_deep(v) for v in value]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            if k == "stageType" and isinstance(v, str):
                lower = v.lower()
                if lower in ("opening", "closing", "opening_closing", "openingclosing"):
                    out[k] = "openingClosing"
                elif lower == "substantive":
                    out[k] = "substantive"
                else:
                    # The LLM regressed and put a stage_id (education, employment0,
                    # employmentSkim2, roleCredibility, …) here. Per the brain rule,
                    # anything that isn't opening/closing is substantive.
                    out[k] = "substantive"
            else:
                out[k] = coerce_stage_type_deep(v)
        return out
    return value


def coerce_confidence_deep(value: Any) -> Any:
    """Coerce 0-100 percentages on confidence-shaped fields down to 0-1 floats.
    Sonnet sometimes regresses to returning `confidence: 72` when the schema
    expects `0.72`. Conservative: only rescales when the value is > 1.

    NOTE: `score` fields stay untouched — they are 1-5 integers in M5 output
    and 0.0-5.0 decimals in our DB. Letting the schema reject mis-shaped score
    values is intentional; only confidence has the percentage-vs-fraction drift.
    """
    if isinstance(value, list):
        return [coerce_confidence_deep(v) for v in value]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            if (
                k == "confidence"
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
                and v > 1
            ):
                out[k] = max(0, min(1, v / 100))
            else:
                out[k] = coerce_confidence_deep(v)
        return out
    return value
