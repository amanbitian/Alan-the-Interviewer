"""Port of server/services/alan/brain/BuildInfo.ts.

Runtime self-description of the Buddy brain build.

WHY THIS EXISTS: on 2026-08-07 a staging session failed with "M5 schema
validation failed" while the DB prompt was correct and the model output was
valid — the pod was simply running a build older than the commit. Nothing in
the logs could distinguish "stale code" from "bad prompt".

Rather than depend on the deploy pipeline to inject a SHA, this derives the
build's identity from the COMPILED SCHEMA ITSELF. `m5OutputKeys` literally
tells you whether this build expects `trackScores` (SC-3.0 final) or `dims`
(an intermediate build) — it cannot drift from the code because it IS the code.

Locally `buildSha` comes from `BUDDY_BUILD_SHA`, else `git rev-parse HEAD`
when available, else "local". `nodeVersion` carries the Python version (the
key name is kept so log consumers read one stable field).
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path
from typing import List, Optional, TypedDict

from buddy.services.buddy.brain.prompts.version import PROMPT_VERSION, SCORER_PROMPT_VERSION
from buddy.services.buddy.brain.types.evaluation import FastEvaluation
from buddy.services.buddy.brain.types.score import M5Output, M5TrackScores


def short_sha(value: str) -> str:
    """Short, stable digest — enough to compare two builds/prompts, not reversible."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


_m5_output_keys = sorted(M5Output.model_fields.keys())
_m5_track_score_keys = sorted(M5TrackScores.model_fields.keys())
_m4_fast_keys = sorted(FastEvaluation.model_fields.keys())


def _git_sha() -> str:
    # TS: `process.env.BUDDY_BUILD_SHA ?? null` — an explicitly set (even empty)
    # value wins. The git / "local" fallback is the local stand-in for the
    # deploy pipeline that would set it.
    env = os.environ.get("BUDDY_BUILD_SHA")
    if env is not None:
        return env
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(Path(__file__).resolve().parent),
            capture_output=True,
            text=True,
            timeout=2,
        )
        sha = out.stdout.strip()
        if out.returncode == 0 and sha:
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    return "local"


class BuddyBuildInfo(TypedDict, total=False):
    # Compiled-in interviewer prompt version stamped on new sessions.
    promptVersion: str
    # Compiled-in scorer version.
    scorerPromptVersion: str
    # Top-level keys THIS BUILD requires from the M5 model output. The single
    # most diagnostic field here: `trackScores` present => SC-3.0 final build;
    # `dims` present => pre-rename intermediate build.
    m5OutputKeys: List[str]
    # Dimensions this build expects inside the M5 trackScores object.
    m5TrackScoreKeys: List[str]
    # Fields this build reads from the M4 evaluator.
    m4FastKeys: List[str]
    # Fingerprint of the schema shapes above. Changes whenever the M5/M4
    # contract changes, so one value per build is enough to compare pods.
    schemaFingerprint: str
    # From the deploy pipeline if it ever sets them; None otherwise.
    serviceVersion: Optional[str]
    buildSha: Optional[str]
    nodeVersion: str


BUDDY_BUILD_INFO: BuddyBuildInfo = {
    "promptVersion": PROMPT_VERSION,
    "scorerPromptVersion": SCORER_PROMPT_VERSION,
    "m5OutputKeys": _m5_output_keys,
    "m5TrackScoreKeys": _m5_track_score_keys,
    "m4FastKeys": _m4_fast_keys,
    # JSON.stringify-compatible (no spaces) so the fingerprint matches the TS
    # build for an identical contract.
    "schemaFingerprint": short_sha(
        json.dumps(
            {
                "m5OutputKeys": _m5_output_keys,
                "m5TrackScoreKeys": _m5_track_score_keys,
                "m4FastKeys": _m4_fast_keys,
            },
            separators=(",", ":"),
        )
    ),
    "serviceVersion": os.environ.get("VERSION"),
    "buildSha": _git_sha(),
    "nodeVersion": f"python-{platform.python_version()}",
}

# The compact form embedded in per-call logs, so any Buddy log line can be tied
# back to the build that produced it without cross-referencing the boot banner.
BUDDY_BUILD_TAG = {
    "scorerPromptVersion": BUDDY_BUILD_INFO["scorerPromptVersion"],
    "schemaFingerprint": BUDDY_BUILD_INFO["schemaFingerprint"],
    "buildSha": BUDDY_BUILD_INFO["buildSha"],
}
