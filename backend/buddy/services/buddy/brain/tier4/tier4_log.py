"""Port of server/services/alan/brain/tier4/Tier4Log.ts.

Per-session, per-pipeline log lines for the four Tier 4 checks — the
operator's answer to "did the voice check run for this session, and if
not, why?". `Tier4Runner` emits one line per pipeline as it settles.

Shape, following the repo's convention (`[Component] message` plus
structured context): the message is fixed per (pipeline, status) so lines
group and alert cleanly, and everything that varies — `sessionId`,
`pipeline`, `status`, `verdict`, the failure tag `error`, the human
`reason`, the counts — is a field.

  disabled → info  "[tier4/audio] voice analysis skipped"                      + reason
  error    → warn  "[tier4/video] screen recording analysis insufficient data"  + error, reason
  ok       → info  "[tier4/identity] face verification complete"               + verdict
"""
from __future__ import annotations

from typing import Any, Dict, TypedDict

from buddy.services.buddy.brain._js_compat import UNDEFINED, js_str

# Business names of the checks, as the handoff and the reviewer UI call them.
TIER4_CHECK_NAMES: Dict[str, str] = {
    "identity": "face verification",
    "curtain": "background analysis",
    "video": "screen recording analysis",
    "audio": "voice analysis",
}


class Tier4PipelineLogEntry(TypedDict):
    level: str  # 'info' | 'warn'
    msg: str
    fields: Dict[str, Any]


def _prop(obj: Any, key: str) -> Any:
    """`obj?.[key]` keeping JS's undefined (absent) apart from null (None)."""
    if not isinstance(obj, dict):
        return UNDEFINED
    return obj.get(key, UNDEFINED)


def tier4_pipeline_log_entry(result: dict) -> dict:
    """→ `{level: 'info' | 'warn', msg, fields}`."""
    pipeline = result.get("pipeline", UNDEFINED)
    check = TIER4_CHECK_NAMES.get(pipeline, UNDEFINED) if isinstance(pipeline, str) else UNDEFINED
    prefix = f"[tier4/{js_str(pipeline)}]"
    fields = _without_undefined(
        {
            "pipeline": pipeline,
            "check": check,
            "status": result.get("status", UNDEFINED),
            "verdict": result.get("finalVerdict", UNDEFINED),
            "error": result.get("error", UNDEFINED),
            "reason": result.get("reason", UNDEFINED),
            "latencyMs": result.get("latencyMs", UNDEFINED),
            **_pipeline_detail(result),
        }
    )
    status = result.get("status")
    if status == "disabled":
        return {"level": "info", "msg": f"{prefix} {js_str(check)} skipped", "fields": fields}
    if status == "error":
        return {"level": "warn", "msg": f"{prefix} {js_str(check)} insufficient data", "fields": fields}
    return {"level": "info", "msg": f"{prefix} {js_str(check)} complete", "fields": fields}


def _pipeline_detail(result: dict) -> Dict[str, Any]:
    """The numbers a reader needs to judge the line without opening the report."""
    if result.get("status") == "disabled":
        return {}
    pipeline = result.get("pipeline")
    if pipeline == "identity":
        r = result
        return {
            "adafaceSimilarity": _prop(r.get("adaface"), "similarity"),
            "adafaceVerdict": _prop(r.get("adaface"), "verdict"),
            "gptVerdict": _prop(r.get("gpt"), "verdict"),
            "referenceSource": r.get("referenceSource", UNDEFINED),
        }
    if pipeline == "curtain" or pipeline == "video":
        r = result
        return {
            "framesAvailable": r.get("framesAvailable", UNDEFINED),
            "framesTotal": r.get("framesTotal", UNDEFINED),
            "framesFlagged": r.get("framesFlagged", UNDEFINED),
            "framesUnknown": r.get("framesUnknown", UNDEFINED),
            "framesErrored": r.get("framesErrored", UNDEFINED),
        }
    if pipeline == "audio":
        r = result
        return {
            "clipsTotal": r.get("clipsTotal", UNDEFINED),
            "clipsMerged": r.get("clipsMerged", UNDEFINED),
            "requestId": r.get("requestId", UNDEFINED),
            "rdStatus": r.get("rdStatus", UNDEFINED),
            "rdScore": r.get("rdScore", UNDEFINED),
        }
    return {}


def _without_undefined(fields: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in fields.items() if value is not UNDEFINED}
