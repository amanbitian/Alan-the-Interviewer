"""Port of server/services/alan/brain/tier4/Tier4Compact.ts.

The two pure steps at the end of `run.py:run_tier4` /
`compact_tier4_for_m5`: the binary overall verdict and the compact
camelCase block the M5 v2.9 prompt reads.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from buddy.services.buddy.brain._js_compat import js_str, js_truthy
from buddy.services.buddy.brain.types.fraud_stack import TIER4_FRAUD_VERDICTS, TIER4_PIPELINES


def _get(obj: Any, key: str) -> Any:
    """`obj?.[key]` — None for a missing object or key."""
    return obj.get(key) if isinstance(obj, dict) else None


def _nullish(value: Any, fallback: Any) -> Any:
    """`value ?? fallback`."""
    return fallback if value is None else value


def _is_js_number(value: Any) -> bool:
    """`typeof value === 'number'`."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def combine_tier4(pipelines: Dict[str, dict]) -> dict:
    """`run_tier4`'s overall rule: any fraud → FRAUD; else any error → SUSPICIOUS;
    else REAL. `pipelines`: `{identity, curtain, video, audio}` → pipeline
    result; returns `{overallVerdict, overallReason}`."""
    fraud = [
        name
        for name in TIER4_PIPELINES
        if _nullish(_get(pipelines.get(name), "finalVerdict"), "") in TIER4_FRAUD_VERDICTS
    ]
    if len(fraud) > 0:
        return {"overallVerdict": "FRAUD", "overallReason": f"flagged by: {', '.join(fraud)}"}
    errors = [name for name in TIER4_PIPELINES if _get(pipelines.get(name), "status") == "error"]
    if len(errors) > 0:
        return {"overallVerdict": "SUSPICIOUS", "overallReason": f"errors: {', '.join(errors)}"}
    return {"overallVerdict": "REAL", "overallReason": "all pipelines passed"}


TOP_FLAGGED_FRAMES = 3
FRAME_TEXT_MAX_CHARS = 200
GPT_REASONING_MAX_CHARS = 300

# Frame labels that carry no evidence worth quoting to the scorecard.
UNFLAGGED_FRAME_VERDICTS = frozenset({"REAL", "ERROR", "UNKNOWN"})


def _truncate(text: Optional[str], max_chars: int) -> str:
    """`(text ?? '').slice(0, max)` — `max` counts UTF-16 code units, as in JS
    (a cut through an astral character leaves its lone high surrogate)."""
    s = text if text is not None else ""
    head = s[:max_chars]
    if all(ord(ch) < 0x10000 for ch in head):
        # All BMP: the first `max` characters ARE the first `max` code units.
        return head
    units = s.encode("utf-16-le", "surrogatepass")
    return units[: 2 * max_chars].decode("utf-16-le", "surrogatepass")


def compact_tier4_pipeline(name: str, result: Optional[dict]) -> dict:
    """Preserves the top-3 flagged frames' reasoning for the screen / curtain
    pipelines so the scorecard can cite real evidence rather than invent the
    "why" from a count. "Flagged" is any readable non-REAL label (brain commit
    698da78): curtain v2 answers FABRIC_CURTAIN / HEAVILY_DARK /
    HEAVILY_BLURRED, so matching FAKE alone silently dropped every curtain
    quote; the screen pipeline still answers FAKE."""
    if result is None or result.get("status") == "disabled":
        return {"verdict": "NOT_CHECKED", "evidence": _nullish(_get(result, "reason"), "skipped")}
    verdict = result.get("finalVerdict") if js_truthy(result.get("finalVerdict")) else "?"
    if name == "identity":
        r = result
        ada = _nullish(r.get("adaface"), {"similarity": None, "verdict": None})
        gpt = _nullish(r.get("gpt"), {"verdict": None, "reasoning": ""})
        return {
            "verdict": verdict,
            "adaFaceSim": _get(ada, "similarity"),
            "adaFaceVerdict": _get(ada, "verdict"),
            "gptVerdict": _get(gpt, "verdict"),
            "gptReasoning": _truncate(_get(gpt, "reasoning"), GPT_REASONING_MAX_CHARS),
            "referenceSource": _nullish(r.get("referenceSource"), "?"),
            "evidence": (
                f"AdaFace sim={js_str(_get(ada, 'similarity'))} ({js_str(_get(ada, 'verdict'))}), "
                f"GPT={js_str(_get(gpt, 'verdict'))}, ref={js_str(_nullish(r.get('referenceSource'), '?'))}"
            ),
        }
    if name == "curtain" or name == "video":
        r = result
        per_frame = _nullish(r.get("perFrame"), [])
        flagged = [f for f in per_frame if _get(f, "verdict") not in UNFLAGGED_FRAME_VERDICTS]
        frames_flagged = _nullish(r.get("framesFlagged"), 0)
        frames_total = _nullish(r.get("framesTotal"), 0)
        return {
            "verdict": verdict,
            "framesFlagged": frames_flagged,
            "framesTotal": frames_total,
            "topFlaggedFrames": [
                {
                    "frame": _get(f, "frame"),
                    "content": _truncate(_get(f, "content"), FRAME_TEXT_MAX_CHARS),
                    "reasoning": _truncate(_get(f, "reasoning"), FRAME_TEXT_MAX_CHARS),
                }
                for f in flagged[:TOP_FLAGGED_FRAMES]
            ],
            "evidence": f"{js_str(frames_flagged)}/{js_str(frames_total)} frames flagged",
        }
    if name == "audio":
        r = result
        parts = [
            f"Reality Defender {js_str(r.get('rdStatus'))}" if js_truthy(r.get("rdStatus")) else None,
            f"score {js_str(r.get('rdScore'))}" if _is_js_number(r.get("rdScore")) else None,
            (
                f"{js_str(r.get('clipsMerged'))}/{js_str(_nullish(r.get('clipsTotal'), r.get('clipsMerged')))} clips"
                if _is_js_number(r.get("clipsMerged"))
                else None
            ),
        ]
        parts = [p for p in parts if p]
        return {
            "verdict": verdict,
            "evidence": ", ".join(parts)
            if len(parts) > 0
            else _nullish(result.get("reason"), _nullish(result.get("error"), "")),
        }
    return {"verdict": verdict, "evidence": _nullish(result.get("reason"), _nullish(result.get("error"), ""))}


def compact_tier4_for_m5(outcome: dict) -> dict:
    """`Tier4Outcome` → the `Tier4Block` (`{overallVerdict, overallReason, pipelines}`)."""
    pipelines: Dict[str, dict] = {}
    for name in TIER4_PIPELINES:
        pipelines[name] = compact_tier4_pipeline(name, outcome["pipelines"].get(name))
    return {
        "overallVerdict": outcome["overallVerdict"],
        "overallReason": outcome["overallReason"],
        "pipelines": pipelines,
    }
