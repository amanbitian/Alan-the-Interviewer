"""Port of server/services/alan/brain/types/integrity.ts.

Track A (Identity Consistency) and Track C (Liveness) input signal types.

Source-of-truth: brain 1B integrity-scoring reference.
camelCase wire format end-to-end.

Track A inputs come from:
  - alan_liveness_results rows (one per 60-s check)
  - alan_interview_sessions.{biometric_consent}

Track C inputs come from:
  - alan_interview_sessions.{tab_switch_count, fullscreen_exit_count,
                             external_screen_count, network_unstable,
                             duration_seconds}
  - alan_interview_turns response timing (latency stats)
  - alan_liveness_results (multipleFaces aggregate, virtualBackground note)
"""
from __future__ import annotations

from typing import List, Literal, Optional, TypedDict

from pydantic import Field, StrictBool
from typing_extensions import Annotated

from buddy.services.buddy.brain.types._zod import Num, ZodModel, parse, safe_parse  # noqa: F401

# ───── Track A: Identity Consistency ────────────────────────────────────────


class LivenessClientResult(ZodModel):
    """Per-check raw signal payload. Matches the data contract defined in the
    1B doc — the candidate UI POSTs this on every 60-s liveness check.

    Persisted on alan_liveness_results.raw_signal.clientResult.
    """

    # `.optional().default(false)`: explicit null is rejected, absence → false.
    ZOD_NOT_NULL = frozenset({"multipleFaces", "virtualBackground"})

    # Was a face detected at all in this 60-s window?
    detected: StrictBool
    # MediaPipe face-confidence average for this window.
    confidence: Annotated[Num, Field(ge=0, le=1)]
    # True if a 2nd face was visible in this window (numFaces ≥ 2).
    #
    # OPTIONAL since the identity-scoring fix (brain team, Sep 2026). The
    # candidate UI has never sent this key, so requiring it made `safeParse`
    # reject EVERY real row, which sent every sample down
    # `buildIdentitySignals`' fallback path. That fallback counted any nonzero
    # confidence as "face visible", so a `not_detected` sample (confidence 0.1)
    # scored as visible and 117 prod sessions with an absent face stored
    # identity 5/5 PASS. Defaulting to false is safe: nothing reads these two
    # fields off the parsed payload — the multi-face / virtual-background
    # aggregates come from the denormalised `multiple_faces_seen` /
    # `virtual_background_active` columns.
    multipleFaces: StrictBool = False
    # True if Dyte VB is on or our heuristic OS-blur detector triggered.
    # Optional for the same reason as `multipleFaces` above.
    virtualBackground: StrictBool = False


LivenessClientResultSchema = LivenessClientResult


class IdentitySignals(TypedDict, total=False):
    """Aggregated Track A signals across all liveness checks in a session.
    Built by IdentityConsistencyScorer from the row-level samples.
    """

    numChecks: int  # Total liveness checks recorded for this session.
    faceVisibleRatio: float  # Mean face_visible_ratio across all checks (0..1).
    avgConfidence: float  # Mean MediaPipe gaze + head-pose confidence (0..1).
    multipleFacesInstances: int  # Number of checks where multipleFaces=true.
    virtualBackgroundInstances: int  # Number of checks where virtualBackground=true.
    biometricConsent: bool  # Whether the candidate granted biometric consent.


# ───── Track C: Liveness ────────────────────────────────────────────────────


class LivenessSignals(TypedDict, total=False):
    """Track C session-level signals. Some come from session counters, some from
    per-turn timing aggregates.
    """

    # Tab + fullscreen-exit + external-screen total. Brain bands into 0/1/2-3/≥4.
    tabSwitchAndFullscreenExitCount: int
    # Fraction of turns whose response-start latency exceeded 3 / 5 / 7 seconds
    # (0..1 each). Three thresholds, not one, because the slow-response penalty
    # is GRADED by severity (brain team, Sep 2026): a thoughtful pauser at a
    # median of 3-4 s and a candidate reading from an AI at a median of 10 s
    # used to earn the identical penalty. "More than half the turns exceeded T"
    # is the same statement as "the median exceeds T"; three ratios are carried
    # rather than one median so the scorer can name the exact proportion in its
    # reviewer-facing bullet.
    slowResponseFraction: float
    slowResponseFraction5s: float
    slowResponseFraction7s: float
    # Total session duration in seconds.
    durationSeconds: float
    # Coefficient of variation of latencies (stddev / mean), n ≥ 6.
    latencyCv: Optional[float]
    # Network-unstable flag from the candidate UI. Suppresses duration penalty.
    networkUnstable: bool
    # Count of candidate turns with VALID per-turn response-latency data.
    # Used for the latencyCv check (needs ≥ 6 samples) and the confidence
    # baseline (≥ 8 → 0.85, else 0.65). Excludes turns where the FE failed
    # to capture latency.
    numTurns: int
    # Total count of candidate turns in the interview, regardless of whether
    # latency telemetry was captured. Used for the substance penalty so a
    # session with full turn coverage but missing latency rows isn't
    # mis-labelled as "only N turns".
    candidateTurnCount: int
    # Aggregate Track A multi-face count — for the §3.6 "concern" tally.
    multipleFacesInstances: int
    # Aggregate Track A virtual-background count — note only.
    virtualBackgroundInstances: int


# ───── Output: integrity score atom ─────────────────────────────────────────


class AppliedRuleEntry(TypedDict):
    rule: str
    effect: str


class IntegrityScoreResult(TypedDict, total=False):
    """Output of IdentityConsistencyScorer / LivenessScorer. The status enum +
    1-5 score plug directly into BuddyTrackScore (the deterministic Track A/C
    rows alongside the LLM-driven B/D/CX rows).

    Notes accumulate human-readable reasons used by the reviewer summary.
    """

    # 1..5 final, post-floor, post-cap, post-gate. 0 if fully gated.
    score: float
    # Mapped status string per brain rubric.
    status: Literal["verified", "likelyTrue", "unclear", "inconsistent", "highRisk"]
    # 0..1 confidence after all adjustments.
    confidence: float
    # Reasons that drove the score (1-3 short lines).
    topEvidence: List[str]
    # Reasons that pulled the score down (0-3 short lines).
    topConcerns: List[str]
    # One-line reviewer summary.
    summary: str
    # Trace of every penalty / gate / floor applied. Persisted for audit.
    appliedRules: List[AppliedRuleEntry]
