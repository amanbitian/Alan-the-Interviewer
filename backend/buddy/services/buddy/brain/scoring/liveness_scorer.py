"""Port of server/services/alan/brain/scoring/LivenessScorer.ts.

Track C — Liveness scorer.

Deterministic. No LLM. Reference: brain 1B Integrity Scoring doc.

Penalty model:
  score = clamp(round(5 - totalPenalty), 1, 5)

Penalty sources (all add up):
  1. Tab + fullscreen-exit + external-screen count. There is no good reason
     to leave the interview window mid-interview — it is the common pattern
     when reading answers off another screen. Tiers confirmed by the brain
     team, Aug 2026 (previously 2-3 shared the -2.0 band):
       0    → 0.0
       1    → 1.0
       2    → 2.0
       ≥ 3  → 3.0   (systematic tier — counts as 2 concern signals)
  2. Slow-response, GRADED by severity (brain team, Sep 2026). A sustained
     pattern of delayed starts suggests off-channel assistance; occasional
     slow turns are normal thinking time. The tier is the highest threshold
     more than half the turns exceed — equivalently, where the median
     falls. Skipped with an audit note when no latency telemetry exists:
       > 50% of turns over 7 s  → 4.0  (severe     → score 1)
       > 50% of turns over 5 s  → 3.0  (borderline → score 2)
       > 50% of turns over 3 s  → 2.0  (mild       → score 3)
       otherwise                → 0.0
     See SLOW_RESPONSE_TIERS for why the middle band exists.
  3. Interview substance — candidate turn count (suppressed if
     networkUnstable). Confirmed by brain team over the scoring doc's
     10-minute duration rule (VE-5072); duration is naturally
     plan-dependent (fresher plans target ~6 min), turn count is not:
       ≥ 8 turns  → 0.0
       5-7 turns  → 1.0
       < 5 turns  → 2.0
  4. Latency CV (n ≥ 6 turns; reviewed scoring doc §3.7):
       < 0.04 (AI-like) → 3.0
       ≥ 0.20 (natural) → 0.0
       else             → 0.0  (insufficient data)

Notes (no penalty, recorded in topConcerns):
  - virtualBackgroundInstances > 0 → off-camera assistance undetectable
  - multipleFacesInstances ≥ 2 → already penalised in Track A

§3.6 floor: REMOVED (brain team, Sep 2026). It used to lift a
  single-concern session back to 3 — i.e. to PASS — which hid the pattern
  Track C is for: one sustained signal (93 % of turns starting > 3 s late,
  AI-uniform cadence, ≥ 3 tab switches) is enough on its own. The penalty
  result now stands as the final score, so a lone -3 signal publishes 2 /
  inconsistent / CONCERNING instead of 3 / unclear / PASS.

Confidence:
  baseline = 0.85 if numTurns ≥ 8 else 0.65
  - 0.15 if proctoring data missing
    (tab/fullscreen/external-screen count is null)
  virtualBackground does NOT deduct here (note only).

Input is a `LivenessSignals` dict and the result an `IntegrityScoreResult`
dict (TS keys).
"""
from __future__ import annotations

import math
from typing import Any, Callable, Optional, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import js_number_str, js_round, js_to_fixed

_UNDEFINED = object()


def _num(v: Any) -> Any:
    """Relational-comparison coercion for a possibly-null count: JS compares
    `null` as 0 (`null >= 3` is false, `null >= 0` is true)."""
    return 0 if v is None or v is _UNDEFINED else v


def _arith(v: Any) -> Any:
    """Arithmetic coercion (`v / 60`, `v * 100`): `null` → 0, `undefined` → NaN."""
    if v is _UNDEFINED:
        return math.nan
    return 0 if v is None else v


def _tpl(v: Any) -> str:
    """Template-literal interpolation (`${v}`) of a possibly-absent number."""
    if v is _UNDEFINED:
        return "undefined"
    if v is None:
        return "null"
    return js_number_str(v)


class _SlowTier(TypedDict):
    rule: str
    thresholdSeconds: int
    severity: str
    penalty: float
    fractionOf: Callable[[dict[str, Any]], Any]


#: Slow-response severity tiers (brain team, Sep 2026).
#:
#: A flat "more than half the turns took over 3 s → -3" gave a thoughtful
#: pauser at a median of 3-4 s the same score as a candidate reading answers
#: off an AI at a median of 10 s. Derived from their bucket analysis over 236
#: sessions, the bands are:
#:
#:   median > 7s   severe      -4 → score 1 → CONCERNING → FAKE / fraud ops
#:   median > 5s   borderline  -3 → score 2 → UNCERTAIN  → recruiter review
#:   median > 3s   mild        -2 → score 3 → PASS       → no verdict override
#:   otherwise     —            0 → score 5 → PASS
#:
#: The middle band is the point of the change: on that batch the old flat rule
#: called 93 sessions FAKE when only ~14 were claim-driven, so ~79 were pure
#: slow-response overrides. Grading sends the borderline ones to a human, who
#: can tell a careful thinker from an AI-reader, and keeps FAKE for the
#: dramatic cases.
#:
#: Ordered severe → mild: the first tier whose fraction clears 50% wins, so a
#: session at a 10 s median is scored severe rather than also matching mild.
SLOW_RESPONSE_TIERS: tuple[_SlowTier, ...] = (
    {
        "rule": "penalty.slowResponses.severe",
        "thresholdSeconds": 7,
        "severity": "severe",
        "penalty": 4.0,
        "fractionOf": lambda signals: signals.get("slowResponseFraction7s"),
    },
    {
        "rule": "penalty.slowResponses.borderline",
        "thresholdSeconds": 5,
        "severity": "borderline",
        "penalty": 3.0,
        "fractionOf": lambda signals: signals.get("slowResponseFraction5s"),
    },
    {
        "rule": "penalty.slowResponses.mild",
        "thresholdSeconds": 3,
        "severity": "mild",
        "penalty": 2.0,
        "fractionOf": lambda signals: signals.get("slowResponseFraction"),
    },
)


def _slow_response_tier(signals: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The most severe tier this session triggers, or None for a natural cadence."""
    for tier in SLOW_RESPONSE_TIERS:
        fraction = tier["fractionOf"](signals)
        # `undefined > 0.5` / `null > 0.5` are both false in JS.
        if fraction is not None and fraction > 0.5:
            return {
                "rule": tier["rule"],
                "thresholdSeconds": tier["thresholdSeconds"],
                "severity": tier["severity"],
                "penalty": tier["penalty"],
                "fraction": fraction,
            }
    return None


def _pct(fraction: Any) -> str:
    """A 0..1 fraction as a whole-number percentage, for reviewer-facing prose."""
    # (null * 100).toFixed(0) is "0"; (undefined * 100).toFixed(0) is "NaN".
    return js_to_fixed(_arith(fraction) * 100, 0)


class LivenessScorer:
    def score(self, signals: dict[str, Any]) -> dict[str, Any]:
        applied: list[dict[str, str]] = []
        evidence: list[str] = []
        concerns: list[str] = []
        concern_count = 0
        total_penalty: float = 0

        # ── 1. Tab + fullscreen + external screen ────────────────────────────────
        tab_raw = signals.get("tabSwitchAndFullscreenExitCount", _UNDEFINED)
        tab = _num(tab_raw)
        tab_penalty: float = 0
        tab_floor_override = False
        if tab_raw is not _UNDEFINED and tab >= 3:
            tab_penalty = 3.0
            # Retained as an audit annotation only: with the §3.6 floor removed
            # there is no floor left to override. It still marks the tier in the
            # applied-rules trace, which reviewers read to explain a score.
            tab_floor_override = True
            concern_count += 2  # counts as 2 concerns
            concerns.append(f"Tab/fullscreen/external-screen events: {_tpl(tab_raw)} (systematic pattern)")
        elif tab_raw is not None and tab_raw is not _UNDEFINED and tab == 2:
            tab_penalty = 2.0
            concern_count += 1
            concerns.append(f"Tab/fullscreen/external-screen events: {_tpl(tab_raw)}")
        elif tab_raw is not None and tab_raw is not _UNDEFINED and tab == 1:
            tab_penalty = 1.0
            concern_count += 1
            # A single accidental cmd-tab is normal browser behaviour — don't
            # surface it as a red concern bullet. The penalty (-1.0) and
            # concernCount still apply so the score reflects the event;
            # we just stop calling it out in the UI.
        if tab_penalty > 0:
            applied.append(
                {
                    "rule": "penalty.tabSwitch",
                    "effect": (
                        f"count={_tpl(tab_raw)} → -{js_number_str(tab_penalty)}"
                        f"{' (systematic tier)' if tab_floor_override else ''}"
                    ),
                }
            )
            total_penalty += tab_penalty

        # ── 2. Slow-response, GRADED by severity ────────────────────────────────
        # The tier is the highest threshold that more than half the turns exceed,
        # which is the same statement as the median crossing that threshold. See
        # SLOW_RESPONSE_TIERS for the bands and what each one routes to.
        num_turns = signals.get("numTurns")
        if num_turns == 0:
            # Without the guard this branch would claim "cadence natural" off
            # zero data (the fractions default to 0 when the FE never reported
            # latency) — surface the gap in the audit trail instead.
            applied.append(
                {
                    "rule": "note.latencyTelemetryMissing",
                    "effect": "no turns with response_start_latency_ms — slow-response rule skipped",
                }
            )
        else:
            tier = _slow_response_tier(signals)
            if tier:
                applied.append(
                    {
                        "rule": tier["rule"],
                        "effect": (
                            f"{_pct(tier['fraction'])}% turns > {tier['thresholdSeconds']}s "
                            f"({tier['severity']}) → -{js_to_fixed(tier['penalty'], 0)}"
                        ),
                    }
                )
                concern_count += 1
                concerns.append(
                    f"{_pct(tier['fraction'])}% of turns took over {tier['thresholdSeconds']} "
                    f"seconds to start answering ({tier['severity']})"
                )
                total_penalty += tier["penalty"]
            else:
                evidence.append(f"Response cadence natural ({_pct(signals.get('slowResponseFraction', _UNDEFINED))}% over 3s)")

        # ── 3. Interview substance (turn count) ─────────────────────────────────
        # Previously this used `durationSeconds` against a hardcoded 10-min
        # target, which mis-flagged short-but-complete fresher interviews
        # (plan target ~6 min) and let bot-paced long-but-thin interviews slide.
        # Turn count is a better proxy for "did we actually get signal?" and
        # is naturally adaptive to the per-profile plan.
        #
        # Uses `candidateTurnCount` (total turns) NOT `numTurns` (turns with
        # valid latency telemetry) — otherwise a session with full turn
        # coverage but missing latency rows would get wrongly penalised here.
        if not signals.get("networkUnstable"):
            turns_raw = signals.get("candidateTurnCount", _UNDEFINED)
            dur_raw = signals.get("durationSeconds", _UNDEFINED)
            turns = _num(turns_raw)
            if turns >= 8:
                dur_penalty: float = 0
            elif turns >= 5:
                dur_penalty = 1.0
            else:
                dur_penalty = 2.0
            if dur_penalty > 0:
                applied.append(
                    {
                        "rule": "penalty.substance",
                        "effect": (
                            f"turns={_tpl(turns_raw)}, duration={_tpl(dur_raw)}s → "
                            f"-{js_number_str(dur_penalty)}"
                        ),
                    }
                )
                concern_count += 1
                concerns.append(
                    f"Only {_tpl(turns_raw)} candidate turn{'' if turns_raw == 1 else 's'} recorded (target ≥ 8)"
                )
                total_penalty += dur_penalty
            else:
                evidence.append(f"{_tpl(turns_raw)} candidate turns over {js_number_str(js_round(_arith(dur_raw) / 60))} min")
        else:
            applied.append({"rule": "note.networkUnstable", "effect": "duration penalty suppressed"})
            concerns.append("Network unstable during session — duration not penalised")

        # ── 4. Latency CV (cadence uniformity) ──────────────────────────────────
        latency_cv = signals.get("latencyCv")
        if num_turns is not None and num_turns >= 6 and latency_cv is not None:
            if latency_cv < 0.04:
                applied.append(
                    {
                        "rule": "penalty.latencyCv",
                        "effect": f"cv={js_to_fixed(latency_cv, 3)} < 0.04 (AI-like) → -3",
                    }
                )
                concern_count += 1
                concerns.append(f"Response timing unusually uniform (CV {js_to_fixed(latency_cv, 2)})")
                total_penalty += 3.0
            elif latency_cv >= 0.2:
                evidence.append(f"Response cadence variable (CV {js_to_fixed(latency_cv, 2)})")

        # ── Track A spillover: notes only ───────────────────────────────────────
        mfi = signals.get("multipleFacesInstances")
        if mfi is not None and mfi >= 2:
            applied.append(
                {
                    "rule": "note.multipleFaces",
                    "effect": f"{js_number_str(mfi)} instances — penalty already in Track A",
                }
            )
            concern_count += 1
            concerns.append(f"Second face seen {js_number_str(mfi)}× (Track A penalised)")
        vbi = signals.get("virtualBackgroundInstances")
        if vbi is not None and vbi > 0:
            applied.append({"rule": "note.virtualBackground", "effect": "note only (Track C does not deduct)"})
            concerns.append(f"Virtual background active in {js_number_str(vbi)} checks")

        # ── Apply penalties (no §3.6 floor — penalties stand) ───────────────────
        # The §3.6 floor used to lift a single-concern session back to 3, which
        # maps to PASS. Removed by the brain team (Sep 2026): it hid exactly the
        # fraud pattern Track C exists to catch. Session 75e6c27d took > 3 s to
        # start answering on 93 % of turns (-3, raw 2) and the floor published it
        # as 3/PASS. The penalty result is now the final score.
        raw = js_round(5 - total_penalty)
        if raw < 1:
            raw = 1
        if raw > 5:
            raw = 5

        final = raw
        # `concernCount` is still tallied above because it is the count the audit
        # trail explains the score with; it no longer gates the score itself.
        applied.append(
            {
                "rule": "floor.removed",
                "effect": (
                    f"{concern_count} concern signal{'' if concern_count == 1 else 's'} → no floor "
                    f"(penalty {js_to_fixed(total_penalty, 1)} stands)"
                ),
            }
        )

        # ── Confidence ──────────────────────────────────────────────────────────
        confidence = 0.85 if (num_turns is not None and num_turns >= 8) else 0.65
        proctoring_missing = tab_raw is None or tab_raw is _UNDEFINED
        if proctoring_missing:
            confidence = max(0, confidence - 0.15)
            applied.append(
                {
                    "rule": "confidence.proctoringMissing",
                    "effect": "tab_switch_count missing from DB → -0.15",
                }
            )

        return {
            "score": final,
            "status": _score_to_status(final),
            "confidence": confidence,
            "topEvidence": evidence[0:3],
            "topConcerns": concerns[0:3],
            "summary": _build_summary(final, total_penalty, signals),
            "appliedRules": applied,
        }


# ───── helpers ──────────────────────────────────────────────────────────────


def _score_to_status(score: Any) -> str:
    if score >= 5:
        return "verified"
    if score >= 4:
        return "likelyTrue"
    if score >= 3:
        return "unclear"
    if score >= 2:
        return "inconsistent"
    return "highRisk"


def _build_summary(score: Any, total_penalty: float, s: dict[str, Any]) -> str:
    dur = js_round(_arith(s.get("durationSeconds", _UNDEFINED)) / 60)
    # The severity phrase is what tells a reviewer at a glance why a 2 is a 2 —
    # borderline slow cadence reads very differently from a claim concern, and
    # the two route to different queues.
    tier = _slow_response_tier(s)
    if s.get("numTurns") == 0:
        severity = "no latency telemetry"
    elif tier:
        severity = f"{tier['severity']} slow-response"
    else:
        severity = "normal cadence"
    return (
        f"Liveness {js_number_str(score)}/5 ({severity}, penalty {js_to_fixed(total_penalty, 1)}) "
        f"over {js_number_str(dur)} min, "
        f"{_tpl(s.get('candidateTurnCount', _UNDEFINED))} turns; "
        f"{_tpl(s.get('tabSwitchAndFullscreenExitCount', _UNDEFINED))} tab/fullscreen/external-screen events."
    )


# ───── liveness trigger reason (summariser / scorecard input) ───────────────


class LivenessTriggerInputs(TypedDict):
    """Everything `liveness_trigger_reason` reads; all deterministic signals."""

    #: Fraction (0-1) of candidate turns that took > 7 s to start answering.
    slowResponseFraction7s: float
    #: How many candidate turns carried a latency; 0 → no latency signal.
    numTurns: int
    tabSwitchCount: int
    fullscreenExitCount: int
    externalScreenCount: int
    #: Liveness samples where no face was detected.
    avFailureCount: int
    multipleFacesSeen: bool
    virtualBackgroundActive: bool


#: `slow_pct >= 70` in the reference.
LIVENESS_TRIGGER_SLOW_PCT = 70


def liveness_trigger_reason(s: dict[str, Any]) -> str:
    """Port of the fix package's `compute_liveness_trigger_reason`: a short,
    human-readable string naming what drove the liveness score, so the
    reviewer-facing liveness narrative blames the real trigger (behavioural
    latency, browser events, AV outcomes) rather than "video verification".
    Strings are the reference's, verbatim; the prompts branch on them.
    """
    reasons: list[str] = []
    # `s.numTurns > 0` / `s.tabSwitchCount >= 1`: a null / undefined operand
    # compares false in JS, hence the explicit None guards.
    num_turns = s.get("numTurns")
    slow7 = s.get("slowResponseFraction7s")
    slow_pct = js_round((slow7 if slow7 is not None else 0) * 100) if (num_turns is not None and num_turns > 0) else 0
    if slow_pct >= LIVENESS_TRIGGER_SLOW_PCT:
        reasons.append(
            f"behavioral_latency: {js_number_str(slow_pct)}% of candidate turns took >7s to start answering"
        )
    tab = s.get("tabSwitchCount")
    if tab is not None and tab >= 1:
        reasons.append(f"tab_switch: candidate switched browser tabs {js_number_str(tab)} times")
    fs = s.get("fullscreenExitCount")
    if fs is not None and fs >= 1:
        reasons.append(f"fullscreen_exit: candidate exited fullscreen {js_number_str(fs)} times")
    ext = s.get("externalScreenCount")
    if ext is not None and ext >= 1:
        reasons.append(f"external_screen: {js_number_str(ext)} external screens detected")
    av = s.get("avFailureCount")
    if av is not None and av > 0:
        reasons.append(f"av_face_detection_failed: {js_number_str(av)} failed AV checks")
    if s.get("multipleFacesSeen"):
        reasons.append("multiple_faces_seen: more than one face detected during the interview")
    if s.get("virtualBackgroundActive"):
        reasons.append("virtual_background_active: candidate used a virtual background")
    return " | ".join(reasons) if len(reasons) > 0 else "no specific trigger identified"


__all__ = [
    "SLOW_RESPONSE_TIERS",
    "LivenessScorer",
    "LivenessTriggerInputs",
    "LIVENESS_TRIGGER_SLOW_PCT",
    "liveness_trigger_reason",
]
