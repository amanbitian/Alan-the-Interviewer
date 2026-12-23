"""Port of server/services/alan/brain/tier4/CurtainPipeline.ts.

Tier 4 · curtain pipeline (business name "Background analysis") — a fixed
sample of the interview's face snapshots through the background prompt.
Port of `pipelines/curtain/run.py` v2 (Nov 11 2026):

  - three labels per frame: FABRIC_CURTAIN (BPO / cyber-café backdrop),
    HEAVILY_DARK, HEAVILY_BLURRED;
  - one FABRIC_CURTAIN frame → CURTAIN_BACKGROUND → FAKE (R13), as before;
  - HEAVILY_DARK / HEAVILY_BLURRED need a majority of frames and NEVER
    move the verdict: they are "could not verify" signals the scorecard
    carries as info-level reviewer notes (`append_curtain_soft_note`).

Call shape, as the reference's: a one-line system message, the prompt row
as the user text, then the frame. The prompt row's text is still the
brain's prompt; only its position in the message differs from the other
Tier 4 calls, matching the reference exactly.

Sampling (brain team, Nov 12 2026): the candidate UI captures one frame
per liveness check (~1/min, ~30 per interview) where the reference saw
~5, so `CURTAIN_SAMPLE_SIZE` frames evenly spaced across the interview
are classified — the verdict is about the room, not a moment, and five
frames keep the majority rule stable at a sixth of the cost. A frame's
name keeps the snapshot's position in the full (chronological) list.
"""
from __future__ import annotations

import math
import time
from typing import Any, List, Sequence

from buddy.services.buddy.brain.brain_llm_content import image_part, text_part
from buddy.services.buddy.brain.tier4.tier4_context import classify_with_vision, map_with_concurrency
from buddy.services.buddy.brain.tier4.vision_verdict import decide_curtain_verdict, parse_curtain_verdict

TIER4_CURTAIN_PROMPT_KEY = "m5_tier4_curtain"
# `curtain/run.py` v2 system message, verbatim.
CURTAIN_SYSTEM_MESSAGE = "You are a strict image reviewer. Default is REAL. Follow the format exactly."
# `max_completion_tokens=2000` in v2 (up from 200).
GPT_MAX_TOKENS = 2000
PARALLEL_CALLS = 3
# Face snapshots classified per session (brain team, Nov 12 2026).
CURTAIN_SAMPLE_SIZE = 5


def _now_ms() -> int:
    return int(time.time() * 1000)


def _get(obj: Any, key: str) -> Any:
    """`obj?.[key]`."""
    return obj.get(key) if isinstance(obj, dict) else None


def _js_round(x: float) -> int:
    """`Math.round` — halves round toward +∞ (Python's `round` is half-to-even)."""
    floor = math.floor(x)
    return floor + 1 if x - floor >= 0.5 else floor


def sample_evenly(items: Sequence[Any], count: int) -> List[dict]:
    """`count` items evenly spaced across `items` — first and last always
    included — each with its original index (`{index, item}`); every item when
    there are no more than `count`."""
    if count <= 0:
        return []
    if len(items) <= count:
        return [{"index": index, "item": item} for index, item in enumerate(items)]
    step = 0 if count == 1 else (len(items) - 1) / (count - 1)
    out: List[dict] = []
    for i in range(count):
        index = _js_round(i * step)
        out.append({"index": index, "item": items[index]})
    return out


def run_curtain_pipeline(ctx: dict) -> dict:
    """`ctx`: `Tier4PipelineContext` → `Tier4FramesResult`."""
    started_at = _now_ms()

    def done(partial: dict) -> dict:
        return {
            "pipeline": "curtain",
            "framesTotal": 0,
            "framesFlagged": 0,
            "framesUnknown": 0,
            "framesErrored": 0,
            "perFrame": [],
            **partial,
            "latencyMs": _now_ms() - started_at,
        }

    try:
        media = ctx["media"].load()
    except Exception as err:  # noqa: BLE001
        return done({"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": f"ve_media: {err}"})
    snapshots = _get(_get(media, "alanInterview"), "faceSnapshots") or []
    if len(snapshots) == 0:
        return done({"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_snapshots"})

    sampled = sample_evenly(snapshots, CURTAIN_SAMPLE_SIZE)
    frames: List[dict] = []
    for entry in sampled:
        index = entry["index"]
        image = ctx["media"].download_image(_get(entry["item"], "imageUrl"), f"snap_{index}")
        if image:
            frames.append({"name": f"snap_{str(index).rjust(2, '0')}.jpg", "image": image})
    if len(frames) == 0:
        return done(
            {
                "status": "error",
                "finalVerdict": "INSUFFICIENT_DATA",
                "error": "no_snapshots_downloaded",
                "framesAvailable": len(snapshots),
            }
        )

    def classify(frame: dict, _index: int) -> dict:
        reply = classify_with_vision(
            ctx,
            {
                "callType": "m5_tier4_curtain",
                "system": CURTAIN_SYSTEM_MESSAGE,
                "parts": [
                    text_part(ctx["prompt"].content),
                    image_part(frame["image"]["bytes"], frame["image"]["mediaType"]),
                ],
                "maxTokens": GPT_MAX_TOKENS,
            },
        )
        if "error" in reply:
            return {"frame": frame["name"], "verdict": "ERROR", "reasoning": reply["error"]}
        parsed = parse_curtain_verdict(reply.get("raw"))
        return {"frame": frame["name"], "verdict": parsed["verdict"], "reasoning": parsed["reasoning"]}

    per_frame: List[dict] = map_with_concurrency(frames, PARALLEL_CALLS, classify)

    decision = decide_curtain_verdict(per_frame)
    insufficient = decision["finalVerdict"] == "INSUFFICIENT_DATA"
    return done(
        {
            "status": "error" if insufficient else "ok",
            "finalVerdict": decision["finalVerdict"],
            **(
                {
                    "error": "frame_classification_errors"
                    if decision["errored"] > 0 and decision["errored"] == len(per_frame)
                    else "frame_verdicts_unparseable"
                }
                if insufficient
                else {}
            ),
            "framesAvailable": len(snapshots),
            "framesTotal": len(per_frame),
            "framesFlagged": decision["flagged"],
            "framesUnknown": decision["unknown"],
            "framesErrored": decision["errored"],
            "perFrame": per_frame,
        }
    )
