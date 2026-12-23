"""Port of server/services/alan/constants.ts.

Shared constants for the Buddy AI interviewer feature.
"""
from __future__ import annotations

from typing import Dict, Literal, TypedDict, Union

BUDDY_CURRENT_INTERVIEW_TYPE = "non_technical_authenticity_screen"
BUDDY_PROMPT_PLAN_CACHE_PREFIX = "alan:plan:"

# Fallback OpenAI TTS voice when `BUDDY_TTS_PROVIDER=openai`.
BUDDY_TTS_DEFAULT_VOICE = "nova"

# Default Cartesia voice id when `BUDDY_TTS_PROVIDER=cartesia`.
BUDDY_CARTESIA_TTS_DEFAULT_VOICE_ID = "a167e0f3-df7e-4d52-a9c3-f949145efdab"

# The ONLY copy a candidate sees when the interviewer cannot be served — M1
# (plan) or M4 (per-turn) failed on the DB-configured model AND its
# cross-provider fallback. Deliberately generic: no provider, model or error
# detail ever reaches the candidate UI (those go to logs / alan_llm_calls).
BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE = (
    "We're facing a technical issue on our side and are working on a fix. Please try again later."
)
# Machine-readable hint returned in the 503 `context` so the UI can tell this apart.
BUDDY_INTERVIEWER_UNAVAILABLE_REASON = "alan_interviewer_unavailable"

# Default consent text version pinned at session creation.
BUDDY_CONSENT_TEXT_VERSION = "v1.0"

# Cartesia Ink 2 turn-detection profiles, verbatim from Cartesia's documented
# presets (https://docs.cartesia.ai/use-the-api/stt/turns).
#
# Ink 2 owns turn detection for Buddy — these four numbers are the only lever we
# have over "when does Buddy decide the candidate has finished speaking".
# `balanced` is Cartesia's own default; `responsive` cuts in soonest; `patient`
# waits for the strongest end-of-turn evidence and the longest trailing
# silence. Buddy runs `patient` — see BUDDY_CARTESIA_TURN_PROFILE below.
BUDDY_CARTESIA_TURN_PROFILES: Dict[str, Dict[str, float]] = {
    "balanced": {
        "startThreshold": 0.8,
        "eagerEndThreshold": 0.4,
        "endThreshold": 0.2,
        "endTimeoutMs": 5600,
    },
    "responsive": {
        "startThreshold": 0.7,
        "eagerEndThreshold": 0.5,
        "endThreshold": 0.4,
        "endTimeoutMs": 4500,
    },
    "patient": {
        "startThreshold": 0.8,
        "eagerEndThreshold": 0.3,
        "endThreshold": 0.1,
        "endTimeoutMs": 8000,
    },
}

BuddyCartesiaTurnProfileName = Literal["balanced", "responsive", "patient"]


class BuddyCartesiaTurnThresholds(TypedDict, total=False):
    """The four numbers Cartesia actually accepts on the WebSocket URL."""

    startThreshold: float
    eagerEndThreshold: float
    endThreshold: float
    endTimeoutMs: int


class BuddyCartesiaTurnDetection(BuddyCartesiaTurnThresholds, total=False):
    # Which preset the resolved numbers correspond to, or `custom` when they
    # match none of them. A label for logs and support — Cartesia never sees it.
    profile: Union[BuddyCartesiaTurnProfileName, Literal["custom"]]
    # Whether these numbers came from the GrowthBook flag or the code default.
    source: Literal["code", "growthbook"]


# The ranges Cartesia documents for each parameter, plus the strict
# `start > eagerEnd > end` ordering it enforces
# (https://docs.cartesia.ai/use-the-api/stt/turns).
#
# Cartesia rejects the WebSocket handshake outright when a value is out of
# range or the ordering is broken, and a rejected handshake is not a
# slightly-off setting — it is an answer window that never opens, i.e. a dead
# interview. Since these numbers are settable from GrowthBook by someone who
# cannot run the test suite first, every candidate value is checked against
# this table before it is allowed anywhere near the browser.
BUDDY_CARTESIA_TURN_LIMITS: Dict[str, Dict[str, object]] = {
    "startThreshold": {"min": 0.5, "max": 0.9},
    "eagerEndThreshold": {"min": 0.3, "max": 0.6},
    "endThreshold": {"min": 0.05, "max": 0.5},
    "endTimeoutMs": {"min": 640, "max": 11200, "integer": True},
}

# The four tunable fields, in the order they are reported in logs.
BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS = (
    "startThreshold",
    "eagerEndThreshold",
    "endThreshold",
    "endTimeoutMs",
)

# The compiled-in default. Retuning without a deploy goes through the
# GrowthBook flag `alan_cartesia_turn_detection` instead — see
# resolve_buddy_cartesia_turn_detection() in ./turn_detection.py. (Locally
# GrowthBook is not wired, so this default always applies.)
#
# Deliberately not an env var: env config does not reliably propagate in these
# deploys, and a missing variable would silently leave candidates on Cartesia's
# eager `balanced` default. GrowthBook is the opposite trade — a flag that is
# absent, disabled or malformed falls back to exactly these numbers, so the
# worst case is "no change", never "Cartesia's default".
#
# `patient` is the right trade for an interview — candidates pause mid-answer to
# think, `balanced` was ending those turns early, and that is what candidates
# experience as "Buddy cut me off". A slightly slower Buddy beats a Buddy that
# talks over the candidate.
BUDDY_CARTESIA_TURN_PROFILE: BuddyCartesiaTurnProfileName = "patient"

# Turn-detection settings handed to the browser when GrowthBook says nothing.
#
# Derived from BUDDY_CARTESIA_TURN_PROFILE — do not hand-edit the numbers here.
# Every value the flag can produce is checked against BUDDY_CARTESIA_TURN_LIMITS
# before it replaces this one.
BUDDY_CARTESIA_TURN_DETECTION: BuddyCartesiaTurnDetection = {  # type: ignore[typeddict-item]
    "profile": BUDDY_CARTESIA_TURN_PROFILE,
    "source": "code",
    **BUDDY_CARTESIA_TURN_PROFILES[BUDDY_CARTESIA_TURN_PROFILE],
}
