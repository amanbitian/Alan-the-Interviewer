"""Port of server/services/alan/brain/tier4/VideoPipeline.ts.

Tier 4 · video pipeline (business name "Screen recording analysis") — the
candidate's shared screen through the strict active-AI-use prompt. Port of
`pipelines/video/run.py` v2 (Nov 11 2026): no recording download and no
ffmpeg — the frames are the screen snapshots the candidate UI captures
itself (one every 10 s for the first two minutes after screen share
starts, stored under `<session>/screen_snapshots/`) and publishes as
`alanInterview.screenSnapshots[{imageUrl, timestampSec}]`.

Why not the recording (Faizan, Nov 11 standup): the recording is uploaded
after the session ends, so it is usually absent when scoring runs, and
fetching an hour-long file to look at its first two minutes bloats the
worker for nothing.

Frames are named `t000.jpg` … `t110.jpg` from their offset, exactly as the
reference names them, so `topFlaggedFrames[].frame` reads the same in the
scorecard. Any flagged frame → AI_TOOL_USAGE; any errored frame with
nothing flagged → INSUFFICIENT_DATA (fail closed); no snapshots →
INSUFFICIENT_DATA, which never escalates.
"""
from __future__ import annotations

import math
import time
from typing import Any, List

from buddy.services.buddy.brain._js_compat import js_num_str
from buddy.services.buddy.brain.brain_llm_content import image_part, text_part
from buddy.services.buddy.brain.tier4.tier4_context import (
    VISION_SYSTEM_MESSAGE,
    classify_with_vision,
    map_with_concurrency,
)
from buddy.services.buddy.brain.tier4.vision_verdict import decide_frame_set_verdict, parse_video_verdict

TIER4_VIDEO_PROMPT_KEY = "m5_tier4_video"
# v2 cadence — what the candidate UI captures.
SCREEN_FRAME_INTERVAL_SEC = 10
SCREEN_FRAME_MAX_SEC = 120
GPT_MAX_TOKENS = 250
PARALLEL_CALLS = 3


def _now_ms() -> int:
    return int(time.time() * 1000)


def _get(obj: Any, key: str) -> Any:
    """`obj?.[key]`."""
    return obj.get(key) if isinstance(obj, dict) else None


def _is_js_number(value: Any) -> bool:
    """`typeof value === 'number'`."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def screen_frame_name(timestamp_sec: float) -> str:
    """`t{ts:03d}.jpg` — the reference's frame name for an offset in seconds."""
    # `Math.max(0, Math.round(timestampSec))` then `String(ts).padStart(3, '0')`.
    x = float(timestamp_sec)
    if math.isnan(x):
        ts: Any = x  # Math.max(0, NaN) is NaN
    elif math.isinf(x):
        ts = x if x > 0 else 0
    else:
        floor = math.floor(x)
        rounded = floor + 1 if x - floor >= 0.5 else floor  # Math.round: halves toward +∞
        ts = max(0, rounded)
        if abs(ts) >= 2**53:
            ts = float(ts)  # prints the way the JS double does (1e+21, …)
    return f"t{js_num_str(ts).rjust(3, '0')}.jpg"


def run_video_pipeline(ctx: dict) -> dict:
    """`ctx`: `Tier4PipelineContext` → `Tier4FramesResult`."""
    started_at = _now_ms()

    def done(partial: dict) -> dict:
        return {
            "pipeline": "video",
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
    snapshots = _get(_get(media, "alanInterview"), "screenSnapshots") or []
    if len(snapshots) == 0:
        return done(
            {
                "status": "error",
                "finalVerdict": "INSUFFICIENT_DATA",
                "error": "no_screen_snapshots",
                "reason": (
                    "No screen snapshots were captured for this session "
                    "(screen share never started, or the capture failed)."
                ),
            }
        )

    frames: List[dict] = []
    for i, snapshot in enumerate(snapshots):
        timestamp_sec = _get(snapshot, "timestampSec")
        ts = timestamp_sec if _is_js_number(timestamp_sec) else i * SCREEN_FRAME_INTERVAL_SEC
        image = ctx["media"].download_image(_get(snapshot, "imageUrl"), screen_frame_name(ts))
        if image:
            frames.append({"name": screen_frame_name(ts), "image": image})
    if len(frames) == 0:
        return done(
            {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_screen_snapshots_downloaded"}
        )

    def classify(frame: dict, _index: int) -> dict:
        reply = classify_with_vision(
            ctx,
            {
                "callType": "m5_tier4_video",
                "system": VISION_SYSTEM_MESSAGE,
                "parts": [
                    text_part(ctx["prompt"].content),
                    image_part(frame["image"]["bytes"], frame["image"]["mediaType"]),
                ],
                "maxTokens": GPT_MAX_TOKENS,
            },
        )
        if "error" in reply:
            return {"frame": frame["name"], "verdict": "ERROR", "reasoning": reply["error"], "content": ""}
        parsed = parse_video_verdict(reply.get("raw"))
        return {
            "frame": frame["name"],
            "verdict": parsed["verdict"],
            "reasoning": parsed["reasoning"],
            "content": parsed["content"],
        }

    per_frame: List[dict] = map_with_concurrency(frames, PARALLEL_CALLS, classify)

    decision = decide_frame_set_verdict(per_frame, "AI_TOOL_USAGE")
    insufficient = decision["finalVerdict"] == "INSUFFICIENT_DATA"
    return done(
        {
            "status": "error" if insufficient else "ok",
            "finalVerdict": decision["finalVerdict"],
            **(
                {"error": "frame_classification_errors" if decision["errored"] > 0 else "frame_verdicts_unparseable"}
                if insufficient
                else {}
            ),
            "framesTotal": len(per_frame),
            "framesFlagged": decision["flagged"],
            "framesUnknown": decision["unknown"],
            "framesErrored": decision["errored"],
            "perFrame": per_frame,
        }
    )
