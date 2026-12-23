"""Port of server/services/alan/brain/tier4/VisionVerdict.ts.

Parsers for the three Tier 4 vision prompts' two/three-line replies
(`REASONING: …` / `VERDICT: …`, plus `CONTENT: …` for the screen prompt),
ported line for line from `pipelines/{identity,curtain,video}/run.py`
(curtain v2 and video v2 of Nov 11 2026), and the identity verdict
combination (`identity/run.py:_combine`).

Pure functions: the pipelines feed them the raw model text.
"""
from __future__ import annotations

import re
from typing import Any, List, Literal, Optional, Sequence, Tuple, TypedDict

from buddy.services.buddy.brain._js_compat import js_trim

IdentityGptVerdict = Literal[
    "SAME",
    "DIFFERENT_PERSON",
    "AI_IMAGE",
    "NO_FACE",
    "DARK",
    "UNCERTAIN",
    "UNKNOWN",
]

# `_gpt_compare`'s token table: first key found on the VERDICT line wins.
IDENTITY_VERDICT_TOKENS: Tuple[Tuple[str, str], ...] = (
    ("SAME_PERSON", "SAME"),
    ("DIFFERENT_PERSON", "DIFFERENT_PERSON"),
    ("AI_IMAGE", "AI_IMAGE"),
    ("NO_FACE", "NO_FACE"),
    ("DARK", "DARK"),
    ("UNCERTAIN", "UNCERTAIN"),
)

_LINE_SPLIT_RE = re.compile(r"\r?\n")


def _lines(raw: Optional[str]) -> List[str]:
    """`(raw ?? '').split(/\\r?\\n/)`."""
    return _LINE_SPLIT_RE.split(raw if raw is not None else "")


def _after_colon(line: str) -> str:
    return js_trim(":".join(line.split(":")[1:]))


def parse_identity_verdict(raw: Optional[str]) -> dict:
    """→ `{verdict: IdentityGptVerdict, reasoning: str}`."""
    verdict = "UNKNOWN"
    reasoning = ""
    for line in _lines(raw):
        u = js_trim(line.upper())
        if u.startswith("VERDICT"):
            for key, mapped in IDENTITY_VERDICT_TOKENS:
                if key in u:
                    verdict = mapped
                    break
        if u.startswith("REASONING"):
            reasoning = _after_colon(line)
    return {"verdict": verdict, "reasoning": reasoning}


# ───────────────────────────────────────────────────────────────────────────
# Curtain v2 — `curtain/run.py` (2026-11-11)
# ───────────────────────────────────────────────────────────────────────────

# Per-frame curtain labels, the v2 prompt's own vocabulary. The v1 prompt
# answered FAKE / REAL; FAKE is read as FABRIC_CURTAIN so a challenge still
# on the v1 row rolls up identically. UNKNOWN is a reply with no readable
# VERDICT line (the reference defaults that to REAL; kept distinct here so a
# drifted prompt surfaces as "could not verify" rather than as a clean pass).
CurtainFrameVerdict = Literal[
    "FABRIC_CURTAIN",
    "HEAVILY_DARK",
    "HEAVILY_BLURRED",
    "REAL",
    "UNKNOWN",
]

CURTAIN_VERDICT_TOKENS: Tuple[Tuple[str, str], ...] = (
    ("FABRIC_CURTAIN", "FABRIC_CURTAIN"),
    ("HEAVILY_DARK", "HEAVILY_DARK"),
    ("HEAVILY_BLURRED", "HEAVILY_BLURRED"),
    ("FAKE", "FABRIC_CURTAIN"),
    ("REAL", "REAL"),
)


def parse_curtain_verdict(raw: Optional[str]) -> dict:
    """→ `{verdict: CurtainFrameVerdict, reasoning: str}`."""
    verdict = "UNKNOWN"
    reasoning = ""
    for line in _lines(raw):
        u = js_trim(line.upper())
        if u.startswith("VERDICT"):
            for key, mapped in CURTAIN_VERDICT_TOKENS:
                if key in u:
                    verdict = mapped
                    break
        if u.startswith("REASONING"):
            reasoning = _after_colon(line)
    return {"verdict": verdict, "reasoning": reasoning}


# Session-level curtain verdicts (`_session_verdict`). Only CURTAIN_BACKGROUND is fraud.
CurtainSessionVerdict = Literal[
    "CURTAIN_BACKGROUND",
    "HEAVILY_DARK",
    "HEAVILY_BLURRED",
    "REAL",
    "INSUFFICIENT_DATA",
]


class CurtainDecision(TypedDict):
    finalVerdict: str
    # Frames carrying any non-REAL label (curtain, dark, blurred) — the evidence count.
    flagged: int
    unknown: int
    errored: int


def _verdict_of(frame: Any) -> Any:
    return frame.get("verdict") if isinstance(frame, dict) else None


def decide_curtain_verdict(per_frame: Sequence[dict]) -> dict:
    """Port of `curtain/run.py:_session_verdict` (Nov 11 decision, confirmed by
    the brain team):
      - FABRIC_CURTAIN on ONE frame → CURTAIN_BACKGROUND (curtain is binary);
      - HEAVILY_DARK / HEAVILY_BLURRED need a MAJORITY (> 50 % of the readable
        frames) — a single webcam-blink frame must not flag a session. Both
        are non-escalating "could not verify" signals: the verdict stays at
        Tier 1-3, and the scorecard carries them as info-level notes;
      - no readable frame at all → INSUFFICIENT_DATA.
    Errored frames are excluded from the count (the reference's behaviour; an
    error on one of thirty snapshots is not a reason to drop the others), and
    a majority of unparseable replies is treated as "could not verify"."""
    readable = [f for f in per_frame if _verdict_of(f) != "ERROR"]
    errored = len(per_frame) - len(readable)
    unknown = sum(1 for f in readable if _verdict_of(f) == "UNKNOWN")
    flagged = sum(1 for f in readable if _verdict_of(f) != "REAL" and _verdict_of(f) != "UNKNOWN")
    if len(readable) == 0:
        return {"finalVerdict": "INSUFFICIENT_DATA", "flagged": flagged, "unknown": unknown, "errored": errored}
    n = len(readable)

    def count(label: str) -> int:
        return sum(1 for f in readable if _verdict_of(f) == label)

    if count("FABRIC_CURTAIN") >= 1:
        final_verdict = "CURTAIN_BACKGROUND"
    elif count("HEAVILY_DARK") > n / 2:
        final_verdict = "HEAVILY_DARK"
    elif count("HEAVILY_BLURRED") > n / 2:
        final_verdict = "HEAVILY_BLURRED"
    elif unknown > n / 2:
        final_verdict = "INSUFFICIENT_DATA"
    else:
        final_verdict = "REAL"
    return {"finalVerdict": final_verdict, "flagged": flagged, "unknown": unknown, "errored": errored}


# ───────────────────────────────────────────────────────────────────────────
# Video / screen — `video/run.py` v2
# ───────────────────────────────────────────────────────────────────────────

VideoFrameVerdict = Literal["FAKE", "REAL", "UNKNOWN"]


def parse_video_verdict(raw: Optional[str]) -> dict:
    """→ `{verdict: VideoFrameVerdict, reasoning: str, content: str}`."""
    verdict = "UNKNOWN"
    reasoning = ""
    content = ""
    for line in _lines(raw):
        u = js_trim(line.upper())
        if u.startswith("VERDICT"):
            if "FAKE" in u:
                verdict = "FAKE"
            elif "REAL" in u:
                verdict = "REAL"
        elif u.startswith("REASONING"):
            reasoning = _after_colon(line)
        elif u.startswith("CONTENT"):
            content = _after_colon(line)
    return {"verdict": verdict, "reasoning": reasoning, "content": content}


class FrameSetDecision(TypedDict):
    finalVerdict: str  # the fraud verdict | 'REAL' | 'INSUFFICIENT_DATA'
    flagged: int
    unknown: int
    errored: int


def decide_frame_set_verdict(per_frame: Sequence[dict], fraud_verdict: str) -> dict:
    """The screen pipeline's fail-closed precedence (`video/run.py`, unchanged in
    v2): ANY flagged frame → the fraud verdict; otherwise ANY errored frame →
    INSUFFICIENT_DATA (an API error must not silently pass as REAL — the
    brain's Nov-10 fix); otherwise > 50 % unparseable → INSUFFICIENT_DATA;
    otherwise REAL."""
    flagged = sum(1 for f in per_frame if _verdict_of(f) == "FAKE")
    unknown = sum(1 for f in per_frame if _verdict_of(f) == "UNKNOWN")
    errored = sum(1 for f in per_frame if _verdict_of(f) == "ERROR")
    if flagged > 0:
        final_verdict = fraud_verdict
    elif errored > 0:
        final_verdict = "INSUFFICIENT_DATA"
    elif unknown > len(per_frame) // 2:
        final_verdict = "INSUFFICIENT_DATA"
    else:
        final_verdict = "REAL"
    return {"finalVerdict": final_verdict, "flagged": flagged, "unknown": unknown, "errored": errored}


# ───────────────────────────────────────────────────────────────────────────
# Identity combination — `identity/run.py:_combine`
# ───────────────────────────────────────────────────────────────────────────

# AdaFace similarity thresholds, calibrated by the brain team on the Oct-27 eval batch.
ADAFACE_CONFIDENT_SAME = 0.3
ADAFACE_LIKELY_DIFFERENT = 0.2
ADAFACE_CONFIDENT_DIFFERENT = 0.1


def combine_identity_verdict(ada: dict, gpt: dict, has_reference: bool) -> str:
    """AdaFace is primary; GPT is the sanity check in the uncertain zone. With no
    AdaFace similarity the reference takes its "AdaFace found no face" branch:
    GPT's answer decides, and anything short of SAME / DIFFERENT_PERSON is a
    review verdict. `ada`: `{similarity: number | None}`; `gpt`: `{verdict}`."""
    if not has_reference:
        return "NO_REFERENCE"
    sim = ada.get("similarity")
    g = gpt.get("verdict")
    # Edge categories from GPT override (these are about the IMAGE, not the identity).
    if g == "AI_IMAGE":
        return "AI_PROFILE"
    if g == "NO_FACE":
        return "NO_FACE"
    if g == "DARK":
        return "NEEDS_REVIEW_DARK"
    if sim is None:
        if g == "DIFFERENT_PERSON":
            return "FRAUD_IMPERSONATION"
        if g == "SAME":
            return "REAL"
        return "NEEDS_REVIEW_UNCERTAIN"
    if sim >= ADAFACE_CONFIDENT_SAME:
        return "REAL"
    if sim < ADAFACE_CONFIDENT_DIFFERENT:
        if g == "SAME":
            return "NEEDS_REVIEW_CONFLICT"
        return "FRAUD_IMPERSONATION"
    if sim < ADAFACE_LIKELY_DIFFERENT:
        if g == "SAME":
            return "NEEDS_REVIEW_CONFLICT"
        return "FRAUD_IMPERSONATION"
    # Ambiguous zone (0.20 <= sim < 0.30): GPT breaks the tie.
    if g == "DIFFERENT_PERSON":
        return "FRAUD_IMPERSONATION"
    if g == "SAME":
        return "REAL"
    return "NEEDS_REVIEW_UNCERTAIN"
