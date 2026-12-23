"""Port of server/services/alan/brain/LocationV2Extractor.ts.

Location v2 · candidate-said extractor (prompt `m5_location_extractor`) —
the LLM half of the five-problem classifier. Port of
`code/prompts/location_v2/llm_extract.py`: the first five Q/A pairs of the
transcript go to the model, which returns the ISO country the candidate
explicitly stated (or `BLANK`), the city, and the verbatim phrase.

Replaces the legacy regex over the opening answer ("95% wrong on blank
detection" per the brain team). The ACTIVE row for this key is the switch
for Location v2 as a whole: without an extractor there is no said-country,
and the classifier would read every session as PROBLEM_2 (BLANK).

One deliberate divergence (upstream's, kept): the reference swallows an
extraction error into `country_iso: "BLANK"`, which the classifier then
reads as PROBLEM_2 and the verdict as an UNCERTAIN floor — an infrastructure
failure penalising the candidate. Here the error propagates; the pipeline
records Location v2 as unavailable for the session and the legacy location
rule stays in force, which is what the v2.9 prompt does when the block is
absent.
"""
from __future__ import annotations

import dataclasses
import logging
from typing import Any, Optional, Sequence, TypedDict

from buddy.container import Container
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore, SystemPromptConfig
from buddy.services.buddy.brain.scoring.m5_aggregator import (
    js_number_str,
    js_slice,
    js_string,
    js_trim,
    js_truthy,
)
from buddy.services.buddy.brain.scoring.transcript_pairs import TranscriptPair

logger = logging.getLogger("buddy.location_v2_extractor")

M5_LOCATION_EXTRACTOR_PROMPT_KEY = "m5_location_extractor"
#: `first5 = transcript_turns[:5]`.
LOCATION_EXTRACTOR_PAIR_COUNT = 5
MAX_TOKENS = 150


class CandidateSaidCountry(TypedDict):
    #: ISO-3166 alpha-2, or the literal `BLANK`.
    countryIso: str
    city: Optional[str]
    verbatim: str


class LocationV2ExtractorArgs(TypedDict):
    sessionId: str
    #: The paired transcript; only the first five pairs are sent.
    pairs: Sequence[TranscriptPair]
    trackChallengeId: Optional[int]


class LocationV2ExtractorOutcome(TypedDict):
    said: CandidateSaidCountry
    inputTokens: int
    outputTokens: int
    latencyMs: int
    repaired: bool
    promptVersion: str
    modelName: Optional[str]


def _js_length(s: str) -> int:
    """`String.prototype.length` — UTF-16 code units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def _interp(v: Any) -> str:
    """`${v ?? ''}`."""
    return "" if v is None else js_string(v)


def build_location_extractor_user_message(pairs: Sequence[dict[str, Any]]) -> str:
    """The user message, verbatim from the reference:
      [Q1] BUDDY: <question>
      CANDIDATE: <answer>
    blocks separated by a blank line, first five pairs only.
    """
    blocks: list[str] = []
    for p in list(pairs)[:LOCATION_EXTRACTOR_PAIR_COUNT]:
        q = p.get("q")
        blocks.append(
            f"[{js_string(q) if js_truthy(q) else 'Q?'}] BUDDY: {_interp(p.get('question'))}\n"
            f"CANDIDATE: {_interp(p.get('candidateResponse'))}"
        )
    return "\n\n".join(blocks)


def normalise_candidate_said(data: Any) -> CandidateSaidCountry:
    """The reference's normalisation: upper-case, UK → GB, anything not two letters or BLANK → BLANK."""
    # `data && typeof data === 'object' ? data : {}` — an array is an object
    # too, but carries none of the keys read below.
    obj: dict[str, Any] = data if isinstance(data, dict) else {}
    raw = obj.get("country_iso")
    if raw is None:
        raw = obj.get("countryIso")
    if raw is None:
        raw = "BLANK"
    cc = js_trim(js_string(raw).upper())
    if cc == "":
        cc = "BLANK"
    if cc in ("UK", "U.K."):
        cc = "GB"
    city = obj.get("city")
    verbatim = obj.get("verbatim")
    return {
        "countryIso": cc if _js_length(cc) == 2 or cc == "BLANK" else "BLANK",
        "city": js_trim(city) if isinstance(city, str) and js_trim(city) else None,
        "verbatim": verbatim if isinstance(verbatim, str) else "",
    }


#: `jsonObject` is an upstream `BrainCallArgs` field (OpenAI `json_object`
#: response format). Sent only when the local dataclass declares it, so this
#: module imports cleanly against a client that predates the field — the local
#: client then infers JSON mode from the call type.
_BRAIN_CALL_FIELDS = frozenset(f.name for f in dataclasses.fields(BrainCallArgs))


class LocationV2Extractor:
    def __init__(self, brain: Optional[BrainLlmClient] = None, prompt_store: Optional[PromptStore] = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def resolve_prompt(self, track_challenge_id: Optional[int]) -> Optional[SystemPromptConfig]:
        """The active extractor row for this challenge, or None — the Location v2 switch."""
        return self.prompt_store.try_get_system_prompt_with_model(M5_LOCATION_EXTRACTOR_PROMPT_KEY, track_challenge_id)

    def extract(
        self, args: dict[str, Any], resolved: Optional[SystemPromptConfig] = None
    ) -> LocationV2ExtractorOutcome:
        from buddy.services.buddy.brain.build_info import BUDDY_BUILD_TAG, short_sha
        from buddy.services.buddy.brain.json_repair import parse_or_repair_plan_json

        build_tag = BUDDY_BUILD_TAG if isinstance(BUDDY_BUILD_TAG, dict) else dict(vars(BUDDY_BUILD_TAG))
        prompt = resolved if resolved is not None else self.resolve_prompt(args.get("trackChallengeId"))
        if not prompt:
            tcid = args.get("trackChallengeId")
            raise RuntimeError(
                f"[brain/LocationV2Extractor] no active {M5_LOCATION_EXTRACTOR_PROMPT_KEY} prompt for "
                f"trackChallengeId={js_number_str(tcid) if tcid is not None else 'null'}"
            )
        system_prompt = prompt.content
        model_name = prompt.modelName
        prompt_id = prompt.promptId
        prompt_version = prompt.version
        pairs = args.get("pairs") or []
        logger.info(
            "[brain/LocationV2Extractor] prompt resolved %s",
            {
                "sessionId": args.get("sessionId"),
                "promptKey": M5_LOCATION_EXTRACTOR_PROMPT_KEY,
                "promptId": prompt_id,
                "promptVersion": prompt_version,
                "promptSha": short_sha(system_prompt),
                "model": model_name,
                "pairsSent": min(len(pairs), LOCATION_EXTRACTOR_PAIR_COUNT),
                **build_tag,
            },
        )

        call_args: dict[str, Any] = {
            "model": model_name,
            "system": system_prompt,
            "user": build_location_extractor_user_message(pairs),
            "maxTokens": MAX_TOKENS,
            # Reference: response_format json_object, seed 42 (the Responses API has no seed).
            "jsonObject": True,
            "sessionId": args.get("sessionId"),
            "callType": "m5_location_extractor",
            "promptId": prompt_id,
        }
        result = self.brain.call(BrainCallArgs(**{k: v for k, v in call_args.items() if k in _BRAIN_CALL_FIELDS}))

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            logger.error(
                "[brain/LocationV2Extractor] JSON parse failed; raw payload follows %s",
                {
                    "err": "location extractor returned unparseable JSON",
                    "sessionId": args.get("sessionId"),
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "model": model_name,
                    "raw": js_slice(result.text, 0, 512),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/LocationV2Extractor] unparseable JSON for session {args.get('sessionId')}"
            )

        return {
            "said": normalise_candidate_said(parsed["value"]),
            "inputTokens": result.usage.inputTokens,
            "outputTokens": result.usage.outputTokens,
            "latencyMs": result.latencyMs,
            "repaired": bool(parsed["repaired"]),
            "promptVersion": prompt_version,
            "modelName": model_name,
        }


__all__ = [
    "M5_LOCATION_EXTRACTOR_PROMPT_KEY",
    "LOCATION_EXTRACTOR_PAIR_COUNT",
    "CandidateSaidCountry",
    "LocationV2ExtractorArgs",
    "LocationV2ExtractorOutcome",
    "build_location_extractor_user_message",
    "normalise_candidate_said",
    "LocationV2Extractor",
]
