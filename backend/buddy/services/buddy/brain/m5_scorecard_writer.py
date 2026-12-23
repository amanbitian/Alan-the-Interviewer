"""Port of server/services/alan/brain/M5ScorecardWriter.ts.

M5 v2.x scorecard writer (prompt `m5_scorer_summary`) — the brain team's
"M5 Summarizer" of the Nov 10 2026 handoff (`code/prompts/m5/m5_v2_9.py`,
`run.py:run_m5`). It reads the persisted report blob AS-IS (camelCase)
plus the paired transcript, the evidence index and the `tier4` /
`locationV2` blocks, and writes the reviewer-facing scorecard JSON the
brain's reviewer UI renders block by block (snake_case, verbatim).

Same key as the v6.x summariser it replaces (`m5_scorer_summary`): one
key, one job, and the newest active row is the summariser prompt. On the
tiered path the v6.x call no longer exists; the input is the structured
report without the claim-derived `summaryNarrative` (brain team, Nov 11-12
2026). The row's text therefore changes with this code: the v2.x text is
seeded over the SM-1.2 text in the same release.

What is locked before the call and corrected after it: the verdict. The
input `finalVerdict` already carries the deterministic R13/R14 outcome, and
`snap_scorecard_to_verdict` overwrites the scorecard's verdict-bearing fields
if the model disagreed (logged — that is a prompt-health signal). The brain
stamps `schema_version` from its prompt constant; here it is the prompt
row's `version`, with `_provenance` naming the row.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import json
import logging
import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional, TypedDict

from buddy.config import get_properties
from buddy.container import Container
from buddy.services.buddy.brain._js_compat import UNDEFINED
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore, SystemPromptConfig
from buddy.services.buddy.brain.scoring.fraud_stack_rules import snap_scorecard_to_verdict
from buddy.services.buddy.brain.scoring.m5_aggregator import (
    JS_UNDEFINED,
    js_in,
    js_number_str,
    js_object_keys,
    js_slice,
)
from buddy.services.buddy.brain.types._zod import safe_parse
from buddy.services.buddy.brain.types.fraud_stack import M5ScorecardSchema

logger = logging.getLogger("buddy.m5_scorecard_writer")

#: The summariser's prompt key, shared with the v6.x summariser it replaces.
#: The row's `version` is the brain's `M5_PROMPT_VERSION` (`v2.9`, `v2.15`, …)
#: and is stamped onto the output as `schema_version`.
M5_SUMMARY_PROMPT_KEY = "m5_scorer_summary"
#: `max_completion_tokens=20000` in the reference.
M5_SCORECARD_MAX_TOKENS = 20_000


class M5ScorecardWriterArgs(TypedDict):
    sessionId: str
    #: The full M5 input: report blob + transcript + evidenceIndex (+ tier4, locationV2).
    input: dict[str, Any]
    #: The deterministic verdict the scorecard must agree with.
    lockedVerdict: str
    trackChallengeId: Optional[int]


class M5ScorecardWriterOutcome(TypedDict):
    #: `M5Scorecard` dict plus `_provenance` (`M5ScorecardProvenance`).
    scorecard: dict[str, Any]
    #: The verdict the model wrote before snapping (prompt-health telemetry).
    modelVerdict: Optional[str]
    verdictFieldsSnapped: list[str]
    inputTokens: int
    outputTokens: int
    latencyMs: int
    repaired: bool
    promptVersion: str
    modelName: Optional[str]


# ───── JSON.stringify(value, null, 2) ───────────────────────────────────────

_LONE_SURROGATE_RE = re.compile("[\ud800-\udfff]")


def _is_undefined(v: Any) -> bool:
    """`undefined` (either of the port's two sentinels) or a function — the
    values JSON.stringify drops from objects and writes as null in arrays."""
    return v is JS_UNDEFINED or v is UNDEFINED or callable(v)


def _json_quote(s: str) -> str:
    # Well-formed JSON.stringify: a lone surrogate is written as a lowercase
    # \uXXXX escape. A Python str holds astral characters as single code
    # points, so any surrogate code point left in it is a lone one.
    out = json.dumps(s, ensure_ascii=False)
    if _LONE_SURROGATE_RE.search(out):
        out = _LONE_SURROGATE_RE.sub(lambda m: "\\u%04x" % ord(m.group(0)), out)
    return out


def _stringify(v: Any, indent: str, level: int) -> Optional[str]:
    """One value as `JSON.stringify(_, null, 2)` writes it; None means
    "omit" (`undefined`)."""
    if _is_undefined(v):
        return None
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, str):
        return _json_quote(v)
    if isinstance(v, int):
        # Beyond 2**53 JS holds (and prints) the nearest double.
        return js_number_str(v if abs(v) < 2**53 else float(v))
    if isinstance(v, (float, Decimal)):
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return "null"  # JSON.stringify(NaN) → null
        return js_number_str(f)
    if isinstance(v, datetime):
        # Date.prototype.toJSON
        return _json_quote(v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z")
    if isinstance(v, date):
        return _json_quote(v.isoformat())
    if hasattr(v, "model_dump") and not isinstance(v, (dict, list, tuple)):
        v = v.model_dump(mode="json")
    inner = "\n" + indent * (level + 1)
    close = "\n" + indent * level
    if isinstance(v, dict):
        # Property order is JS's: integer-like keys ascending, then insertion order.
        by_name = {str(k): val for k, val in v.items()}
        parts: list[str] = []
        for k in js_object_keys(by_name):
            enc = _stringify(by_name[k], indent, level + 1)
            if enc is None:
                continue
            parts.append(f"{_json_quote(k)}: {enc}")
        if not parts:
            return "{}"
        return "{" + inner + ("," + inner).join(parts) + close + "}"
    if isinstance(v, (list, tuple)):
        items = [_stringify(x, indent, level + 1) or "null" for x in v]
        if not items:
            return "[]"
        return "[" + inner + ("," + inner).join(items) + close + "]"
    return _json_quote(str(v))


def build_scorecard_user_message(input: Any) -> str:  # noqa: A002 — TS parameter name
    """`m5_v2_9.build_user_message`, verbatim."""
    encoded = _stringify(input, "  ", 0)
    return (
        "Produce the scorecard JSON for this session following all rules.\n\n"
        "INPUT:\n```json\n"
        # `'…' + JSON.stringify(undefined, null, 2)` concatenates the text "undefined".
        + (encoded if encoded is not None else "undefined")
        + "\n```"
    )


# ───── writer ───────────────────────────────────────────────────────────────


def _utc_now() -> datetime:
    """`new Date()` — naive UTC (PORTING.md rule 12). A function so tests can
    freeze the clock."""
    return utc_now()


def _to_iso_string(dt: datetime) -> str:
    """`Date.prototype.toISOString()` — always `YYYY-MM-DDTHH:mm:ss.sssZ`."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _issues(err: Any) -> list[Any]:
    errors = getattr(err, "errors", None)
    if callable(errors):
        try:
            return list(errors())
        except Exception:  # noqa: BLE001
            pass
    return [str(err)]


def _tcid(track_challenge_id: Any) -> str:
    return js_number_str(track_challenge_id) if track_challenge_id is not None else "null"


class M5ScorecardWriter:
    def __init__(self, brain: Optional[BrainLlmClient] = None, prompt_store: Optional[PromptStore] = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def resolve_prompt(self, track_challenge_id: Optional[int]) -> Optional[SystemPromptConfig]:
        """The active `m5_scorer_summary` row for this challenge, or None — no row, no scorecard."""
        return self.prompt_store.try_get_system_prompt_with_model(M5_SUMMARY_PROMPT_KEY, track_challenge_id)

    def write(
        self,
        args: dict[str, Any],
        resolved: Optional[SystemPromptConfig] = None,
    ) -> M5ScorecardWriterOutcome:
        from buddy.services.buddy.brain.build_info import BUDDY_BUILD_TAG, short_sha
        from buddy.services.buddy.brain.json_repair import parse_or_repair_plan_json

        build_tag = BUDDY_BUILD_TAG if isinstance(BUDDY_BUILD_TAG, dict) else dict(vars(BUDDY_BUILD_TAG))
        session_id = args.get("sessionId")
        locked_verdict = args.get("lockedVerdict")
        # `resolved ?? (await this.resolvePrompt(…))`
        prompt = resolved if resolved is not None else self.resolve_prompt(args.get("trackChallengeId"))
        if not prompt:
            raise RuntimeError(
                f"[brain/M5ScorecardWriter] no active {M5_SUMMARY_PROMPT_KEY} prompt for "
                f"trackChallengeId={_tcid(args.get('trackChallengeId'))}"
            )
        system_prompt = prompt.content
        model_name = prompt.modelName
        prompt_id = prompt.promptId
        prompt_version = prompt.version
        prompt_sha = short_sha(system_prompt)
        scorecard_input = args.get("input", JS_UNDEFINED)
        user_message = build_scorecard_user_message(scorecard_input)
        if get_properties().llm.runtime == "amd_dual_gpu":
            user_message += (
                "\n\nKeep the required scorecard structure and evidence references. Use one short "
                "sentence per finding, and avoid repeating a finding across prose fields."
            )
        transcript = scorecard_input.get("transcript") if isinstance(scorecard_input, dict) else None
        logger.info(
            "[brain/M5ScorecardWriter] scorecard prompt resolved %s",
            {
                "sessionId": session_id,
                "promptKey": M5_SUMMARY_PROMPT_KEY,
                "promptId": prompt_id,
                "promptVersion": prompt_version,
                "promptSha": prompt_sha,
                "promptChars": len(system_prompt),
                "inputChars": len(user_message),
                "model": model_name,
                "lockedVerdict": locked_verdict,
                # `'tier4' in args.input` — throws on a non-object input, as in the TS.
                "hasTier4": js_in("tier4", scorecard_input),
                "hasLocationV2": js_in("locationV2", scorecard_input),
                "transcriptPairs": len(transcript) if isinstance(transcript, list) else 0,
                **build_tag,
            },
        )

        result = self.brain.call(
            BrainCallArgs(
                model=model_name,
                system=system_prompt,
                user=user_message,
                maxTokens=M5_SCORECARD_MAX_TOKENS,
                # Reference: reasoning_effort="low", seed=42 (the Responses API has no seed).
                reasoningEffort="low",
                sessionId=session_id,
                callType="m5_scorer_summary",
                promptId=prompt_id,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            logger.error(
                "[brain/M5ScorecardWriter] JSON parse failed; raw payload (first 2KB) follows %s",
                {
                    "err": "M5 scorecard returned unparseable JSON",
                    "sessionId": session_id,
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "promptSha": prompt_sha,
                    "model": model_name,
                    "rawChars": len(result.text),
                    "outputTokens": result.usage.outputTokens,
                    "raw": js_slice(result.text, 0, 2048),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/M5ScorecardWriter] scorecard returned unparseable JSON for session {session_id}"
            )

        # snake_case stays snake_case: the reviewer UI reads the document verbatim.
        validated = safe_parse(M5ScorecardSchema, parsed["value"])
        if not validated["success"]:
            issues = _issues(validated["error"])
            logger.error(
                "[brain/M5ScorecardWriter] payload does not match M5Scorecard %s",
                {
                    "err": "M5 scorecard schema validation failed",
                    "sessionId": session_id,
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "promptSha": prompt_sha,
                    "model": model_name,
                    "issueCount": len(issues),
                    "issues": issues[:25],
                    "rawText": js_slice(result.text, 0, 2048),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/M5ScorecardWriter] scorecard schema validation failed for session {session_id}"
            )

        scorecard: dict[str, Any] = validated["data"]
        # `scorecard.overview.result ?? null`
        model_verdict = scorecard["overview"].get("result")
        verdict_fields_snapped = snap_scorecard_to_verdict(scorecard, locked_verdict)
        if len(verdict_fields_snapped) > 0:
            logger.warning(
                "[brain/M5ScorecardWriter] scorecard disagreed with the locked verdict; fields snapped %s",
                {
                    "sessionId": session_id,
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "model": model_name,
                    "lockedVerdict": locked_verdict,
                    "modelVerdict": model_verdict,
                    "verdictFieldsSnapped": verdict_fields_snapped,
                },
            )
        scorecard["schema_version"] = prompt_version
        provenance: dict[str, Any] = {
            "model": result.model,
            "promptId": prompt_id,
            "promptVersion": prompt_version,
            "seed": None,
            "systemFingerprint": None,
            "generatedAt": _to_iso_string(_utc_now()),
            "verdictFieldsSnapped": verdict_fields_snapped,
        }

        return {
            "scorecard": {**scorecard, "_provenance": provenance},
            "modelVerdict": model_verdict,
            "verdictFieldsSnapped": verdict_fields_snapped,
            "inputTokens": result.usage.inputTokens,
            "outputTokens": result.usage.outputTokens,
            "latencyMs": result.latencyMs,
            "repaired": bool(parsed["repaired"]),
            "promptVersion": prompt_version,
            "modelName": model_name,
        }


__all__ = [
    "M5_SUMMARY_PROMPT_KEY",
    "M5_SCORECARD_MAX_TOKENS",
    "M5ScorecardWriterArgs",
    "M5ScorecardWriterOutcome",
    "build_scorecard_user_message",
    "M5ScorecardWriter",
]
