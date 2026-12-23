"""Port of brain/M4V13AckPlanner.ts — M4 v13 acknowledgement planner, the
orchestrator half of the brain team's M4 v13 integration (ai_interviewer_brain,
branch `m4-v13-ack-integration`, `orchestrator_m4v13.py` + `prompts/m4_v13.txt`,
2026-09-24).

M4 v13 produces BOTH the acknowledgement Buddy speaks before the next
question and the 11-way classification in one LLM call. The LLM writes the
ack WORDS; this module decides everything that is bookkeeping rather than
language judgement, exactly as the Python reference does:

  - which SHAPE this turn's ack takes (connector / short_nod / skip /
    bridge, `direct` only as the exhausted-connector fallback), from a
    greedy scheduler against TARGET_SHAPE_MIX plus hard rules;
  - which connector openers are still legal (session CAP + last-N GAP);
  - the rotated short-nod phrase and the per-session opening variant;
  - a cheap META pre-classifier that forces `skip` before the call;
  - the post-call safety overrides and the belt-and-suspenders validator
    that forces the ack text to comply with the requested shape.

The per-session counters the reference keeps in `SessionState` live in
`alan_interview_states.ack_state` (JSON) — see `M4V13AckState`. Three of the
reference's counters are NOT duplicated here: `consecutiveMetaCount` and
`consecutiveProtectedTopicCount` because the state row already carries them
with the same semantics (the orchestrator increments them on META holds and
resets them on any real answer), and `consecutive_low_content_count` because
the brain team confirmed (2026-10-05) that the v13 prompt never reads the
`consecutiveLowContentForTarget` field it fed — it is a vestige of M4 v9.

Pure functions — no DI, no DB, no LLM. Unit-tested in
tests/test_m4_v13_ack_planner.py (port of the TS test, which ports the
reference's `tests/test_orchestrator_m4v13.py`).

All structures are plain dicts with the TS keys (JSON-safe; the ack state is
written straight back onto the JSON column).
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Literal, Optional, Sequence, TypedDict

from buddy.config import get_properties
from buddy.services.buddy.brain._js_compat import UNDEFINED, js_split_ws, js_trim, js_trim_start, js_truthy

M4V13AckShape = Literal["connector", "short_nod", "skip", "bridge", "direct"]

# Cheap pre-classifier verdict on the candidate's answer.
M4V13HeuristicState = Literal["substantive", "meta"]

# The reference's coarse per-turn `state`, derived from M4's output. Used
# only to drive the shape safety override (wait / meta / protected turns
# speak no ack) — routing reads M4's own fields directly.
M4V13TurnState = Literal["specific", "nonSpecific", "wait", "meta", "protected"]

# ═══════════════════════════════════════════════════════════════════════════
# CONSTANTS (mirror orchestrator_m4v13.py — tune there first, then here)
# ═══════════════════════════════════════════════════════════════════════════

# Seven connector openers — kept small so the model doesn't dilute Buddy's
# voice. Adding one requires an entry in CONNECTOR_ROOT_OF too.
M4V13_CONNECTORS: tuple[str, ...] = (
    "Got it —",
    "Makes sense —",
    "So",
    "I see —",
    "Hmm —",
    "OK —",
    "Right —",
)

# Root word(s) of each connector; what CAP/GAP are counted on.
CONNECTOR_ROOTS: tuple[str, ...] = (
    "Got it",
    "Makes sense",
    "So",
    "I see",
    "Hmm",
    "OK",
    "Right",
)

CONNECTOR_ROOT_OF: dict[str, str] = {
    "Got it —": "Got it",
    "Makes sense —": "Makes sense",
    "So": "So",
    "I see —": "I see",
    "Hmm —": "Hmm",
    "OK —": "OK",
    "Right —": "Right",
}

# Session-level connector rules.
#   CAP=2 : listeners notice when a connector is used more than twice in a
#           30-min interview — feels canned.
#   GAP=3 : never reuse the same connector within 3 acks, otherwise you get
#           "Got it — … Got it — …" patterns even when overall counts are fine.
M4V13_CONNECTOR_CAP = 2
M4V13_CONNECTOR_GAP = 3

# Ack shape distribution target across substantive turns (ordered — ties in
# the deficit scheduler resolve to the earlier entry, as in the reference).
#   45% connector — the "real" ack that reflects the answer's substance.
#   25% short_nod — keeps rhythm without over-narrating every answer.
#   25% skip      — silence is a valid signal; too much ack feels performative.
#    5% bridge    — occasional soft follow-through opens a topic naturally.
# `direct` is fallback-only: it fires when CAP/GAP exhaust all 7 connectors.
M4V13_TARGET_SHAPE_MIX: tuple[tuple[str, float], ...] = (
    ("connector", 0.45),
    ("short_nod", 0.25),
    ("skip", 0.25),
    ("bridge", 0.05),
)

# Short-nod pool, rotated so Buddy never uses the same nod twice in a row.
M4V13_SHORT_NOD_PHRASES: tuple[str, ...] = (
    "Understood.",
    "Right.",
    "Got it.",
    "That helps.",
)

# Opening ack variants — the ack after the candidate confirms their city.
# Rotated deterministically per session (md5 of the session id) so reviewers
# watching several sessions don't hear the same opener every time.
M4V13_OPENING_VARIANTS: tuple[str, ...] = (
    "Got it — thanks for confirming.",
    "Thanks for confirming — good to have you here.",
    "Makes sense — appreciate you confirming.",
    "Understood — thanks for that.",
)

M4V13_NEUTRAL_OPENING_VARIANTS: tuple[str, ...] = (
    # The greeting has already welcomed the candidate and thanked them for
    # joining; doing it again after the first answer sounded like a loop.
    "Thank you.",
    "Got it, thank you.",
    "Great, thanks.",
    "Okay, thank you.",
)

# Administrative stages that always force skip. candidateAddendum + closing
# are wrap-up turns where any ack would sound performative. Compared
# lower-cased (`candidateAddendum` on M1 v10 plans).
FORCED_SKIP_STAGES: frozenset[str] = frozenset({"candidateaddendum", "closing"})

# Cheap META markers for the pre-classifier. Short answers containing one of
# these are treated as META / wait / protected so the shape is forced to
# `skip` BEFORE the LLM call. The LLM's own routing stays authoritative —
# this only decides whether an ack is planned at all.
META_ANSWER_MARKERS: tuple[str, ...] = (
    # English clarification / pause requests
    "repeat",
    "what do you mean",
    "give me a moment",
    "give me a sec",
    "don't understand",
    "didn't understand",
    "did not understand",
    "confused",
    "cut me off",
    "sorry can you",
    "come again",
    "one moment please",
    "hold on please",
    # Non-English fillers that transcribe through ASR (Spanish, French, Portuguese)
    "un momento",
    "espera",
    "momentito",
    "espere",
    "un moment",
    "attendez",
    "um momento",
    # Hindi (romanized)
    "ek minute",
    "ek second",
    "ruko",
    # Chinese pinyin (rare but seen in transcripts)
    "deng yi xia",
    # ASR audio-noise patterns — STT often emits these for silence / static
    "[inaudible]",
    "[unintelligible]",
    "[music]",
    "[noise]",
    "(inaudible)",
    "(unintelligible)",
    "uhm uhm",
    "uh uh",
    "hmm hmm",
)

# Upper bound on the per-session history arrays (never reached in practice).
MAX_HISTORY = 256

# ═══════════════════════════════════════════════════════════════════════════
# Session state (persisted on alan_interview_states.ack_state)
# ═══════════════════════════════════════════════════════════════════════════


class M4V13AckState(TypedDict):
    """Per-interview counters that drive shape scheduling + rotation — the
    reference's `SessionState`, minus the three counters the module docstring
    explains. JSON-safe; written back on every evaluated turn."""

    version: int  # always 1
    # Evaluated turns recorded so far (drives the deficit scheduler).
    turnCount: int
    # Shape recorded per evaluated turn, in order.
    shapes: list[str]
    # Non-empty acks Buddy actually spoke (drives connector CAP / GAP).
    acksSpoken: list[str]
    # Non-empty short_nod acks spoken (drives nod rotation).
    shortNodsSpoken: list[str]


ACK_SHAPES: frozenset[str] = frozenset({"connector", "short_nod", "skip", "bridge", "direct"})


def empty_m4_v13_ack_state() -> M4V13AckState:
    return {
        "version": 1,
        "turnCount": 0,
        "shapes": [],
        "acksSpoken": [],
        "shortNodsSpoken": [],
    }


def m4_v13_ack_state_from_json(json_value: Any) -> M4V13AckState:
    """Hydrate the persisted JSON. Tolerant of None (session predates the column
    or has not had a v13 turn yet), garbage, and unknown fields — a bad row
    restarts the rhythm instead of failing the turn."""
    fresh = empty_m4_v13_ack_state()
    if not isinstance(json_value, dict):
        return fresh
    obj = json_value

    def strings(v: Any) -> list[str]:
        if not isinstance(v, list):
            return []
        return [x for x in v if isinstance(x, str)][-MAX_HISTORY:]

    def count(v: Any) -> int:
        # typeof v === 'number' && Number.isFinite(v) && v > 0 → Math.floor(v)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return 0
        if not math.isfinite(v) or v <= 0:
            return 0
        floored = math.floor(v)
        # Keep huge values a float, like the JS number (JSON renders 1e+300).
        return floored if abs(floored) < 2**53 else float(floored)

    return {
        "version": 1,
        "turnCount": count(obj.get("turnCount")),
        "shapes": [s for s in strings(obj.get("shapes")) if s in ACK_SHAPES],
        "acksSpoken": strings(obj.get("acksSpoken")),
        "shortNodsSpoken": strings(obj.get("shortNodsSpoken")),
    }


# ═══════════════════════════════════════════════════════════════════════════
# Pre-call: directives for the LLM
# ═══════════════════════════════════════════════════════════════════════════


class M4V13AckDirectives(TypedDict):
    """The four orchestrator-decided constraints the M4 v13 prompt must honour."""

    preferredAckShape: str
    availableConnectors: list[str]
    # Set only when preferredAckShape == 'short_nod'.
    preferredShortNodPhrase: Optional[str]
    # Set only on the opening stage when preferredAckShape == 'connector'.
    preferredOpeningVariant: Optional[str]
    # What the pre-classifier thought of the answer (feeds the overrides).
    heuristicState: str


class M4V13AckPlanArgs(TypedDict):
    # The candidate's answer being evaluated.
    answer: str
    # Stage the answer belongs to (`opening`, `employment0`, `closing`, …).
    stageId: str
    # Hydrated per-session ack state (pre-mutation).
    state: M4V13AckState
    # Stable per-session seed for the opening-variant rotation.
    sessionId: str


def plan_m4_v13_ack(args: M4V13AckPlanArgs) -> M4V13AckDirectives:
    """Decide the ack directives for one turn. Port of `build_llm_payload`'s
    decision half (the payload itself is assembled by the orchestrator)."""
    heuristic_state = m4_v13_heuristic_state(args["answer"])
    state = args["state"]
    shape = choose_m4_v13_shape(
        {
            "heuristicState": heuristic_state,
            "stageId": args["stageId"],
            "priorShapes": state["shapes"],
            "turnIdx": state["turnCount"],
        }
    )
    available_connectors = m4_v13_available_connectors(state["acksSpoken"])
    if shape == "connector" and len(available_connectors) == 0:
        shape = "direct"
    preferred_short_nod_phrase = (
        next_m4_v13_short_nod_phrase(state["shortNodsSpoken"]) if shape == "short_nod" else None
    )
    preferred_opening_variant = (
        m4_v13_opening_variant_for(args["sessionId"])
        if args["stageId"].lower() == "opening" and shape == "connector"
        else None
    )
    return {
        "preferredAckShape": shape,
        "availableConnectors": available_connectors,
        "preferredShortNodPhrase": preferred_short_nod_phrase,
        "preferredOpeningVariant": preferred_opening_variant,
        "heuristicState": heuristic_state,
    }


def m4_v13_heuristic_state(answer: Optional[str]) -> str:
    """Cheap pre-classifier: substantive vs META-looking pattern. Not
    authoritative — M4's own routing is final for everything but the shape."""
    a = js_trim((answer if answer is not None else "").lower())
    words = 0 if len(a) == 0 else len(js_split_ws(a))
    if words < 15 and any(marker in a for marker in META_ANSWER_MARKERS):
        return "meta"
    return "substantive"


class M4V13ChooseShapeArgs(TypedDict):
    heuristicState: str
    stageId: str
    priorShapes: Sequence[str]
    turnIdx: int


def choose_m4_v13_shape(args: M4V13ChooseShapeArgs) -> str:
    """Pick the ack shape for this turn. In order:
      1. Hard skip on administrative stages (closing / candidateAddendum).
      2. Hard skip when the pre-classifier saw a META-looking answer — an ack
         would compete with responseIfNo.
      3. Never two skips in a row on substantive turns — Buddy sounds absent.
      4. Greedy deficit scheduler: expected uses so far minus actual uses,
         highest deficit wins (earlier entry wins ties).
    """
    if args["stageId"].lower() in FORCED_SKIP_STAGES:
        return "skip"
    if args["heuristicState"] != "substantive":
        return "skip"

    prior_shapes = list(args["priorShapes"])
    last_shape = prior_shapes[-1] if prior_shapes else None
    candidates = [(shape, target) for shape, target in M4V13_TARGET_SHAPE_MIX if not (last_shape == "skip" and shape == "skip")]

    counts: dict[str, int] = {}
    for s in prior_shapes:
        counts[s] = counts.get(s, 0) + 1

    best = candidates[0][0]
    best_deficit = -math.inf
    for shape, target in candidates:
        deficit = target * (args["turnIdx"] + 1) - counts.get(shape, 0)
        if deficit > best_deficit:
            best = shape
            best_deficit = deficit
    return best


def _escape_reg_exp(s: str) -> str:
    return re.sub(r"[.*+?^${}()|\[\]\\]", lambda m: "\\" + m.group(0), s)


# JS `\b` (no `u` flag) is ASCII; re.ASCII keeps that.
_ROOT_PATTERNS: dict[str, "re.Pattern[str]"] = {
    root: re.compile(rf"^{_escape_reg_exp(root)}\b", re.IGNORECASE | re.ASCII) for root in CONNECTOR_ROOTS
}
_ROOT_STRIP_PATTERNS: dict[str, "re.Pattern[str]"] = {
    root: re.compile(rf"^{_escape_reg_exp(root)}\b[^A-Za-z0-9]*", re.IGNORECASE | re.ASCII) for root in CONNECTOR_ROOTS
}


def _which_connector(ack: Optional[str]) -> Optional[str]:
    """Root of the connector the ack opens with, or None. Case-insensitive."""
    if not ack:
        return None
    for root in CONNECTOR_ROOTS:
        if _ROOT_PATTERNS[root].search(ack):
            return root
    return None


def m4_v13_available_connectors(prior_acks: Sequence[str]) -> list[str]:
    """Connectors still legal this turn: under the session CAP and not opened in
    the last GAP acks. Short nods count too ("Got it." spends a "Got it —")."""
    counts: dict[str, int] = {}
    for ack in prior_acks:
        root = _which_connector(ack)
        if root:
            counts[root] = counts.get(root, 0) + 1
    recent_roots = {_which_connector(ack) for ack in list(prior_acks)[-M4V13_CONNECTOR_GAP:]}
    out: list[str] = []
    for connector in M4V13_CONNECTORS:
        root = CONNECTOR_ROOT_OF[connector]
        if counts.get(root, 0) < M4V13_CONNECTOR_CAP and root not in recent_roots:
            out.append(connector)
    return out


def next_m4_v13_short_nod_phrase(prior_nods: Sequence[str]) -> str:
    """Least-recently-used nod phrase; never the one just spoken."""
    if len(prior_nods) == 0:
        return M4V13_SHORT_NOD_PHRASES[0]
    recent = list(prior_nods)[-3:]
    for phrase in M4V13_SHORT_NOD_PHRASES:
        if phrase not in recent:
            return phrase
    last = prior_nods[-1]
    for phrase in M4V13_SHORT_NOD_PHRASES:
        if phrase != last:
            return phrase
    return M4V13_SHORT_NOD_PHRASES[0]


def m4_v13_opening_variant_for(session_id: str) -> str:
    """Deterministic per-session opening variant: first byte of md5(sessionId).
    Stable across pods and restarts, and identical to the Python reference for
    the same seed (same hash, same modulus)."""
    digest = hashlib.md5(session_id.encode("utf-8")).digest()
    variants = M4V13_NEUTRAL_OPENING_VARIANTS if get_properties().improved else M4V13_OPENING_VARIANTS
    return variants[digest[0] % len(variants)]


# ═══════════════════════════════════════════════════════════════════════════
# Post-call: safety overrides + validator
# ═══════════════════════════════════════════════════════════════════════════


class M4V13RoutingFields(TypedDict, total=False):
    """The M4 fields the post-processor reads (loose on purpose)."""

    nextQuestionCategory: Optional[str]
    responseIfNo: Optional[str]
    isWait: Optional[bool]
    classification: Optional[str]


def derive_m4_v13_turn_state(ev: M4V13RoutingFields) -> str:
    """Derive the reference's coarse turn state from M4's routing fields. On the
    META path the flavour is sniffed from responseIfNo (cheaper than another
    call): the wait phrase → `wait`, the process/English redirects → `meta`,
    anything else → `protected`."""
    if ev.get("nextQuestionCategory") == "no":
        reply = (ev.get("responseIfNo") or "").lower()
        if "of course" in reply or "take your time" in reply:
            return "wait"
        if "please respond" in reply or "back to the question" in reply:
            return "meta"
        return "protected"
    if js_truthy(ev.get("isWait")):
        return "wait"
    return "specific" if ev.get("classification") == "specific" else "nonSpecific"


class M4V13AckPostProcessArgs(TypedDict):
    directives: M4V13AckDirectives
    evaluation: M4V13RoutingFields
    # The `ack` string M4 emitted. None means the LLM output was unusable
    # (call failed, unparseable, schema mismatch) — the reference's safe
    # fallback: no ack, keep the interview flowing.
    rawAck: Optional[str]


class M4V13AckResult(TypedDict):
    # Shape after the safety overrides.
    shape: str
    # Validated ack text — '' means speak nothing before the next question.
    ack: str
    turnState: str
    # True when the validator had to change what the model wrote.
    corrected: bool


def post_process_m4_v13_ack(args: M4V13AckPostProcessArgs) -> M4V13AckResult:
    """Port of `post_process`'s ack half. Two safety overrides, in this order:
      1. Opening turn with an opening variant AND a substantive-looking answer:
         trust the heuristic (the model sometimes tags a city as protected PII)
         — no shape override.
      2. Otherwise, wait / meta / protected turns force `skip`: Buddy must not
         speak an ack that competes with responseIfNo or the wait reply.
    Then the validator forces the text to comply with the final shape.
    """
    directives = args["directives"]
    turn_state = derive_m4_v13_turn_state(args["evaluation"])
    # `args.rawAck === null` — strict: a MISSING rawAck (undefined) does not
    # take the safe-fallback path in the TS; it is validated as '' and always
    # reports corrected (ack !== undefined).
    raw_ack = args.get("rawAck", UNDEFINED)
    if raw_ack is None:
        return {"shape": "skip", "ack": "", "turnState": turn_state, "corrected": False}
    shape = directives["preferredAckShape"]
    opening_trusted = js_truthy(directives.get("preferredOpeningVariant")) and directives.get("heuristicState") == "substantive"
    if not opening_trusted and turn_state in ("wait", "meta", "protected"):
        shape = "skip"
    ack = validate_m4_v13_ack(
        raw_ack,
        shape,
        directives["availableConnectors"],
        directives.get("preferredShortNodPhrase"),
        directives.get("preferredOpeningVariant"),
    )
    return {"shape": shape, "ack": ack, "turnState": turn_state, "corrected": raw_ack is UNDEFINED or ack != raw_ack}


def validate_m4_v13_ack(
    raw_ack: Optional[str],
    shape: str,
    available_connectors: Sequence[str],
    expected_nod: Optional[str],
    expected_opening: Optional[str],
) -> str:
    """Force the ack to comply with the shape even if the model drifted
    (belt-and-suspenders — the prompt asks for compliance, this guarantees it).
      skip       → '' no matter what the model said
      short_nod  → exactly the expected nod phrase
      opening    → exactly the rotated opening variant
      connector  → must open with a connector that survived CAP/GAP; otherwise
                   strip whatever root the model used and splice in an allowed one
      bridge / direct → pass through (prompt rules only)
    An empty ack where content was planned falls back to a nod, so Buddy still
    says something rather than nothing.
    """
    ack = raw_ack if (raw_ack is not None and raw_ack is not UNDEFINED) else ""
    if shape == "skip":
        return ""
    if shape == "short_nod":
        return expected_nod if expected_nod is not None else M4V13_SHORT_NOD_PHRASES[0]
    if js_truthy(expected_opening):
        return expected_opening  # type: ignore[return-value]
    if not js_trim(ack):
        return expected_nod if expected_nod is not None else M4V13_SHORT_NOD_PHRASES[0]

    if shape == "connector":
        if not any(ack.startswith(c) for c in available_connectors):
            for root in CONNECTOR_ROOTS:
                match = _ROOT_STRIP_PATTERNS[root].search(ack)
                if match:
                    ack = js_trim_start(ack[len(match.group(0)) :])
                    break
            if len(available_connectors) > 0 and ack:
                ack = f"{available_connectors[0]} {ack[0].lower()}{ack[1:]}"
    return ack


# ═══════════════════════════════════════════════════════════════════════════
# Bookkeeping after the turn
# ═══════════════════════════════════════════════════════════════════════════


class M4V13AckRecord(TypedDict):
    shape: str
    # What Buddy actually spoke — '' when the ack was skipped or suppressed.
    ack: str


def record_m4_v13_ack_turn(state: M4V13AckState, record: M4V13AckRecord) -> None:
    """Record one evaluated turn (port of `update_session_state`, minus the
    counters this module does not keep). Call once per M4 v13 call. The
    orchestrator records a provisional `skip` right after the call — several of
    its paths (META hold, answer+wait, closing sign-off) never speak the ack —
    and then promotes the record at the single place the ack is prepended."""
    state["turnCount"] += 1
    state["shapes"].append(record["shape"])
    _apply_ack_to_history(state, record)
    _trim_history(state)


def promote_m4_v13_ack_record(state: M4V13AckState, record: M4V13AckRecord) -> bool:
    """Upgrade the most recent record from the provisional `skip` to what was
    actually spoken. Returns False (no-op) if the last record is not a skip —
    which would mean the ack was already recorded for this turn."""
    last_idx = len(state["shapes"]) - 1
    if last_idx < 0 or state["shapes"][last_idx] != "skip":
        return False
    state["shapes"][last_idx] = record["shape"]
    _apply_ack_to_history(state, record)
    _trim_history(state)
    return True


def _apply_ack_to_history(state: M4V13AckState, record: M4V13AckRecord) -> None:
    spoken = js_trim(record["ack"])
    if not spoken:
        return
    state["acksSpoken"].append(record["ack"])
    if record["shape"] == "short_nod":
        state["shortNodsSpoken"].append(spoken)


def _trim_history(state: M4V13AckState) -> None:
    if len(state["shapes"]) > MAX_HISTORY:
        state["shapes"] = state["shapes"][-MAX_HISTORY:]
    if len(state["acksSpoken"]) > MAX_HISTORY:
        state["acksSpoken"] = state["acksSpoken"][-MAX_HISTORY:]
    if len(state["shortNodsSpoken"]) > MAX_HISTORY:
        state["shortNodsSpoken"] = state["shortNodsSpoken"][-MAX_HISTORY:]
