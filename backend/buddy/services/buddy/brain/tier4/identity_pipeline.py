"""Port of server/services/alan/brain/tier4/IdentityPipeline.ts.

Tier 4 · identity pipeline (business name "Face verification") — the Buddy
interview's first face snapshot against the candidate's profile picture.
Port of `pipelines/identity/run.py`.

AdaFace is primary, exactly as in the reference: `OnnxFaceVerifier`
(face/) runs the same two models the brain's Python stack loads —
InsightFace's SCRFD detector and the AdaFace IR-101 WebFace12M embedding,
through onnxruntime in this process — and returns the cosine similarity; the
vision model is consulted only when the similarity is below 0.30 (or AdaFace
has none), and `combine_identity_verdict` applies the brain's thresholds. A
verifier failure is recorded as the reference records an AdaFace error
(`ERROR:<name>`, no similarity) and the vision model decides on its own,
which is the reference's "AdaFace found no face" branch.

Without the face models the pipeline runs that vision-only branch for every
session; the brain team designed against GPT alone driving a FAKE, so
activate the `m5_tier4_face` prompt row only with the models in place.

The reference image is the live profile picture only. The reference's
other fallbacks (a cached local copy; a frame from a non-Buddy challenge
video with a detected face) are not ported, so a candidate without a
profile picture reads NO_REFERENCE — a review verdict, never fraud.
"""
from __future__ import annotations

import time
from typing import Any

from buddy.services.buddy.brain.brain_llm_content import image_part, text_part
from buddy.services.buddy.brain.tier4.tier4_context import VISION_SYSTEM_MESSAGE, classify_with_vision
from buddy.services.buddy.brain.tier4.vision_verdict import (
    ADAFACE_CONFIDENT_SAME,
    combine_identity_verdict,
    parse_identity_verdict,
)

TIER4_IDENTITY_PROMPT_KEY = "m5_tier4_face"
GPT_MAX_TOKENS = 300
# What the reference records when the AdaFace leg is not run at all.
ADAFACE_NOT_AVAILABLE = {"similarity": None, "verdict": "NOT_AVAILABLE"}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _get(obj: Any, key: str) -> Any:
    """`obj?.[key]`."""
    return obj.get(key) if isinstance(obj, dict) else None


def run_identity_pipeline(ctx: dict) -> dict:
    """`ctx`: `Tier4PipelineContext` → `Tier4IdentityResult`."""
    started_at = _now_ms()
    base = {
        "pipeline": "identity",
        "adaface": dict(ADAFACE_NOT_AVAILABLE),
        "gpt": {"verdict": "NOT_RUN", "reasoning": ""},
        "referenceSource": "none",
    }

    def done(partial: dict) -> dict:
        return {**base, **partial, "latencyMs": _now_ms() - started_at}

    try:
        media = ctx["media"].load()
    except Exception as err:  # noqa: BLE001
        return done({"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": f"ve_media: {err}"})
    snapshots = _get(_get(media, "alanInterview"), "faceSnapshots") or []
    if len(snapshots) == 0:
        return done({"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_buddy_face_snapshots"})

    # The first snapshot: the consent-screen identity check frame.
    buddy = ctx["media"].download_image(_get(snapshots[0], "imageUrl"), "buddy_snapshot_0")
    if not buddy:
        return done({"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "buddy_download_failed"})

    reference = ctx["media"].download_image(_get(media, "profilePicUrl"), "profile_pic")
    if not reference:
        return done({"status": "ok", "finalVerdict": "NO_REFERENCE", "referenceSource": "none"})

    # 1. AdaFace is primary.
    face_verify = ctx.get("faceVerify")
    adaface = (
        _compare_with_ada_face(ctx, face_verify, reference, buddy)
        if face_verify is not None
        else dict(ADAFACE_NOT_AVAILABLE)
    )
    similarity = adaface.get("similarity")

    # 2. The vision model only when AdaFace is not confident the faces match
    #    (sim < 0.30, or no similarity), to save cost and avoid GPT's
    #    documented unreliability on clear matches.
    if similarity is not None and similarity >= ADAFACE_CONFIDENT_SAME:
        gpt = {"verdict": "NOT_RUN", "reasoning": "AdaFace sim >= 0.30; GPT skipped"}
    else:
        reply = classify_with_vision(
            ctx,
            {
                "callType": "m5_tier4_face",
                "system": VISION_SYSTEM_MESSAGE,
                "parts": [
                    text_part(ctx["prompt"].content),
                    text_part("Photo A (Buddy interview):"),
                    image_part(buddy["bytes"], buddy["mediaType"]),
                    text_part("Photo B (Turing profile pic):"),
                    image_part(reference["bytes"], reference["mediaType"]),
                ],
                "maxTokens": GPT_MAX_TOKENS,
            },
        )
        gpt = (
            {"verdict": "ERROR", "reasoning": reply["error"]}
            if "error" in reply
            else parse_identity_verdict(reply.get("raw"))
        )

        if gpt["verdict"] == "ERROR" and similarity is None:
            # The only engine with a say failed: no verdict, not a silent pass.
            # With a similarity in hand the reference still decides (a GPT error
            # counts as "not SAME, not DIFFERENT"), so that case falls through.
            return done(
                {
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": f"gpt: {gpt['reasoning']}",
                    "adaface": adaface,
                    "gpt": gpt,
                    "referenceSource": "profile_pic_live",
                }
            )

    return done(
        {
            "status": "ok",
            "finalVerdict": combine_identity_verdict(adaface, gpt, True),
            "adaface": adaface,
            "gpt": gpt,
            "referenceSource": "profile_pic_live",
        }
    )


def _compare_with_ada_face(ctx: dict, verifier: Any, reference: dict, target: dict) -> dict:
    """The AdaFace leg. Never throws: the reference's `_adaface_compare` turns
    any exception into `{similarity: None, verdict: "ERROR:<type>"}` and lets
    GPT decide, and so does this."""
    try:
        return _as_comparison(verifier.compare(reference, target, {"sessionId": ctx["sessionId"]}))
    except Exception as err:  # noqa: BLE001
        ctx["logger"].error(
            "[tier4] identity: face-verify failed %s",
            {"sessionId": ctx["sessionId"]},
            exc_info=err,
        )
        return {"similarity": None, "verdict": f"ERROR:{type(err).__name__ or 'Error'}"}


def _as_comparison(result: Any) -> dict:
    """`AdaFaceComparison` is a `{similarity, verdict}` dict; a verifier that
    hands back an object with those attributes is read the same way."""
    if isinstance(result, dict):
        return result
    return {"similarity": getattr(result, "similarity", None), "verdict": getattr(result, "verdict", None)}
