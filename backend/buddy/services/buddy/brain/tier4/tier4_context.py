"""Port of server/services/alan/brain/tier4/Tier4Context.ts.

The context one Tier 4 vision pipeline run receives from the runner, the
shared vision call, and the bounded-concurrency map.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, List, Optional, Sequence, TypedDict, TypeVar

from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs

T = TypeVar("T")
R = TypeVar("R")


class Tier4PipelineContext(TypedDict, total=False):
    """Everything one Tier 4 vision pipeline run receives from the runner
    (a plain dict with the TS keys; documentation only)."""

    sessionId: str
    media: Any  # Tier4MediaSource
    # The pipeline's own prompt row (its presence is the pipeline's switch).
    prompt: Any  # SystemPromptConfig
    brain: Any  # BrainLlmClient
    logger: Any  # logging.Logger
    # The in-process AdaFace verifier; None when no face-model store is configured (identity runs GPT-only).
    faceVerify: Optional[Any]  # FaceVerifier


# The reference's shared vision call shape (PROMPT_INPUTS.md): a one-line
# system message, then the prompt text and the image(s) in the user turn.
# The curtain pipeline uses its own variant of the line.
VISION_SYSTEM_MESSAGE = "You are a strict image reviewer. Follow the format exactly."


def classify_with_vision(ctx: dict, args: dict) -> dict:
    """One vision call. Never throws: a failed call comes back as `{"error": …}`
    so the pipeline records an ERROR frame and the frame-set rule decides, as
    in the reference. `args`: `{callType, system, parts, maxTokens}`; returns
    `{"raw": str}` or `{"error": str}`.

    Locally this is also where a model without vision support surfaces: the
    client refuses (or the server rejects) the image parts, and the pipeline
    sees an errored frame — never a crash."""
    try:
        prompt = ctx["prompt"]
        result = ctx["brain"].call(
            BrainCallArgs(
                model=prompt.modelName,
                system=args["system"],
                user=args["parts"],
                maxTokens=args["maxTokens"],
                sessionId=ctx["sessionId"],
                callType=args["callType"],
                promptId=prompt.promptId,
            )
        )
        text = getattr(result, "text", None)
        return {"raw": text if text is not None else ""}
    except Exception as err:  # noqa: BLE001
        return {"error": str(err)[:200]}


def map_with_concurrency(items: Sequence[T], limit: int, fn: Callable[[T, int], R]) -> List[R]:
    """Run `fn` over `items` with at most `limit` in flight (the reference's
    3-worker pool). Results keep the order of `items`; the first exception
    propagates, as a rejected `Promise.all` does."""
    items = list(items)
    if not items:
        return []
    workers = max(1, min(limit, len(items)))
    if workers == 1:
        return [fn(item, index) for index, item in enumerate(items)]
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="buddy-tier4") as pool:
        futures = [pool.submit(fn, item, index) for index, item in enumerate(items)]
        return [future.result() for future in futures]
