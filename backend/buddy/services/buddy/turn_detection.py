"""Port of `server/services/alan/turnDetection.ts`.

Resolves Buddy's turn-detection thresholds from the GrowthBook flag
`alan_cartesia_turn_detection`, falling back to the compiled-in profile.
(Locally there is no GrowthBook: RealtimeTokenService passes the value of the
`BUDDY_TURN_DETECTION` / `BUDDY_TURN_PROFILE` env vars as the "flag value".)

Why a flag at all: these four numbers decide when the recogniser declares a
candidate's answer finished, and "Buddy jumped in before I stopped speaking"
is tuned by trying values on real interviews. A code constant meant one
deploy per experiment; the flag makes it an edit.

Why the validation below is not optional: Cartesia rejects the WebSocket
handshake when a value is out of range or `start > eagerEnd > end` is broken,
and a rejected handshake means the answer window never opens — the candidate
talks into a dead microphone for the rest of the interview. A flag is edited
by someone who cannot run the test suite first, so a bad value has to be
caught here, on the server, before it reaches the browser. Anything we cannot
fully validate is discarded in favour of the code default: the failure mode
of this function is "your flag did nothing", never "the interview broke".

Accepted flag shapes (JSON-typed flag preferred):
  {"endThreshold": 0.05}                      partial override of the default
  {"profile": "patient", "endThreshold": 0.05} preset as the base, then override
  {"startThreshold": 0.8, "eagerEndThreshold": 0.3,
   "endThreshold": 0.05, "endTimeoutMs": 8000} full override
  "patient"                                    a preset by name (string flag)
An absent, disabled, empty or `false` flag means "use the code default" and
is not a rejection.
"""
from __future__ import annotations

import json
import math
from typing import Any, Optional, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import (
    js_json_dumps,
    js_number,
    js_number_str,
    js_trim,
)
from buddy.services.buddy.constants import (
    BUDDY_CARTESIA_TURN_DETECTION,
    BUDDY_CARTESIA_TURN_LIMITS,
    BUDDY_CARTESIA_TURN_PROFILES,
    BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS,
)

# The keys a flag object may carry — anything else is a typo, so it is rejected.
# (Ordered list kept alongside the set so error messages are deterministic.)
_ALLOWED_FLAG_KEYS_ORDERED = ["profile", *BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS]
ALLOWED_FLAG_KEYS = set(_ALLOWED_FLAG_KEYS_ORDERED)


class ResolvedBuddyCartesiaTurnDetection(TypedDict, total=False):
    # Always usable: the flag's values when they validated, else the default.
    turnDetection: dict
    # Set only when a flag value WAS present but could not be used. Logged per
    # mint so a flag that silently does nothing is visible in the logs rather
    # than looking like "we tried 0.05 and it did not help".
    rejection: str


def _is_plain_object(value: Any) -> bool:
    return isinstance(value, dict)


def _js_json(value: Any) -> str:
    """`JSON.stringify(value)` (compact, non-ASCII verbatim, NaN → null)."""
    try:
        return js_json_dumps(value)
    except (TypeError, ValueError):
        return str(value)


def _js_num(value: Any) -> str:
    """Render a number the way JS template strings do (0.8, 8000, 1e-7)."""
    return js_number_str(value)


def _js_object_keys(obj: dict) -> list:
    """`Object.keys` order: integer-like keys first (ascending), then the rest
    in insertion order."""
    def is_index(k: Any) -> bool:
        return isinstance(k, str) and k.isascii() and k.isdigit() and (k == "0" or not k.startswith("0")) and int(k) < 2**32 - 1

    ints = sorted((k for k in obj.keys() if is_index(k)), key=int)
    return ints + [k for k in obj.keys() if not is_index(k)]


def _reject_constant(name: str) -> Any:
    # JSON.parse rejects NaN / Infinity literals; Python's json accepts them.
    raise ValueError(f"Unexpected token '{name[0]}', \"{name}\" is not valid JSON")


def _label_for(thresholds: dict) -> str:
    """Exact-match the resolved numbers back to a preset name, for logs."""
    for name in _js_object_keys(BUDDY_CARTESIA_TURN_PROFILES):
        profile = BUDDY_CARTESIA_TURN_PROFILES[name]
        if all(profile[field] == thresholds[field] for field in BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS):
            return name
    return "custom"


def _normalize_flag_value(flag_value: Any) -> dict:
    """Narrows the raw flag value to either a preset name, an override object,
    or "nothing was set". GrowthBook hands back `false` for a flag it does not
    serve and `null` for an explicit JSON null; both mean the same thing here."""
    if flag_value is None or flag_value is False:
        return {"kind": "absent"}

    if isinstance(flag_value, str):
        trimmed = js_trim(flag_value)
        if not trimmed:
            return {"kind": "absent"}
        # A string-typed flag holding JSON is the likeliest way this gets set by
        # hand, so accept it rather than making the flag's type a trap.
        if trimmed.startswith("{"):
            try:
                parsed = json.loads(trimmed, parse_constant=_reject_constant)
                if not _is_plain_object(parsed):
                    return {"kind": "invalid", "reason": "flag JSON is not an object"}
                return {"kind": "object", "value": parsed}
            except ValueError as error:
                return {"kind": "invalid", "reason": f"flag is not valid JSON: {error}"}
        return {"kind": "name", "name": trimmed}

    if _is_plain_object(flag_value):
        return {"kind": "object", "value": flag_value}

    if isinstance(flag_value, (list, tuple)):
        type_name = "array"
    elif isinstance(flag_value, bool):
        type_name = "boolean"
    elif isinstance(flag_value, (int, float)):
        type_name = "number"
    else:
        type_name = type(flag_value).__name__
    return {
        "kind": "invalid",
        "reason": f"unsupported flag value type '{type_name}' — expected a JSON object or a profile name",
    }


_MISSING = object()


def _base_thresholds_for(profile_name: Any, fallback: dict) -> dict:
    """Resolves the preset a flag names, if it names one at all."""
    if profile_name is _MISSING:
        return {
            "thresholds": {
                "startThreshold": fallback["startThreshold"],
                "eagerEndThreshold": fallback["eagerEndThreshold"],
                "endThreshold": fallback["endThreshold"],
                "endTimeoutMs": fallback["endTimeoutMs"],
            }
        }

    if not isinstance(profile_name, str) or profile_name not in BUDDY_CARTESIA_TURN_PROFILES:
        return {
            "reason": f"unknown profile {_js_json(profile_name)} — expected one of "
            f"{', '.join(_js_object_keys(BUDDY_CARTESIA_TURN_PROFILES))}"
        }

    return {"thresholds": dict(BUDDY_CARTESIA_TURN_PROFILES[profile_name])}


def _violation_for(field: str, value: Any) -> Optional[str]:
    """Range + type check for one threshold, against Cartesia's documented bounds."""
    limit = BUDDY_CARTESIA_TURN_LIMITS[field]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return f"{field} must be a finite number, got {_js_json(value)}"
    if limit.get("integer") and not float(value).is_integer():
        return f"{field} must be a whole number, got {_js_num(value)}"
    if value < limit["min"] or value > limit["max"]:
        return (
            f"{field} {_js_num(value)} is outside Cartesia's accepted range "
            f"{_js_num(limit['min'])}-{_js_num(limit['max'])}"
        )
    return None


def _to_number(value: str) -> Any:
    """JS `Number("…")` for a non-empty string: NaN when not numeric
    (no `inf`/`1_000` Python spellings; hex/octal/binary literals accepted)."""
    num = js_number(value)
    if not math.isfinite(num):
        return num
    return int(num) if num.is_integer() and abs(num) < 2**53 else num


def resolve_buddy_cartesia_turn_detection(
    flag_value: Any,
    fallback: Optional[dict] = None,
) -> ResolvedBuddyCartesiaTurnDetection:
    if fallback is None:
        fallback = BUDDY_CARTESIA_TURN_DETECTION

    def reject(reason: str) -> ResolvedBuddyCartesiaTurnDetection:
        return {"turnDetection": {**fallback, "source": "code"}, "rejection": reason}

    normalized = _normalize_flag_value(flag_value)
    if normalized["kind"] == "absent":
        return {"turnDetection": {**fallback, "source": "code"}}
    if normalized["kind"] == "invalid":
        return reject(normalized["reason"])

    overrides = {"profile": normalized["name"]} if normalized["kind"] == "name" else normalized["value"]

    unknown_keys = [key for key in _js_object_keys(overrides) if key not in ALLOWED_FLAG_KEYS]
    if unknown_keys:
        # A misspelled key would otherwise leave the default in place while the
        # flag looks set — the single most likely way this flag "does nothing".
        return reject(
            f"unknown key(s) {', '.join(unknown_keys)} — expected any of {', '.join(_ALLOWED_FLAG_KEYS_ORDERED)}"
        )

    base = _base_thresholds_for(overrides.get("profile", _MISSING), fallback)
    if "reason" in base:
        return reject(base["reason"])

    thresholds = base["thresholds"]
    for field in BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS:
        if field not in overrides:
            continue
        override = overrides[field]
        # Accept a numeric string: an editor makes it easy to save "0.05"
        # instead of 0.05, and silently ignoring that is the same trap as a
        # misspelled key.
        numeric = _to_number(override) if isinstance(override, str) and js_trim(override) != "" else override
        violation = _violation_for(field, numeric)
        if violation:
            return reject(violation)
        thresholds[field] = numeric

    # Re-check the base too: a preset is only as trustworthy as the table it
    # came from, and a partial override can push a valid preset out of range.
    for field in BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS:
        violation = _violation_for(field, thresholds[field])
        if violation:
            return reject(violation)

    if not (thresholds["startThreshold"] > thresholds["eagerEndThreshold"]) or not (
        thresholds["eagerEndThreshold"] > thresholds["endThreshold"]
    ):
        return reject(
            "ordering must be startThreshold > eagerEndThreshold > endThreshold, got "
            f"{_js_num(thresholds['startThreshold'])} > {_js_num(thresholds['eagerEndThreshold'])} > "
            f"{_js_num(thresholds['endThreshold'])}"
        )

    return {
        "turnDetection": {
            **thresholds,
            "profile": _label_for(thresholds),
            "source": "growthbook",
        }
    }
