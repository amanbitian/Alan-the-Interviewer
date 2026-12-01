"""Port of server/services/alan/brain/tier4/face/FaceVerifier.ts.

The AdaFace leg of the Tier 4 face check — the contract `identity_pipeline`
programs against. The brain's `_adaface_compare` returns the cosine
similarity of the two 512-d AdaFace embeddings plus a band, or no
similarity and the reason (`NO_FACE_IN_REFERENCE`, `NO_FACE_IN_TARGET`,
`NO_FACE_IN_BOTH`, `ERROR:<Type>`); `OnnxFaceVerifier` is the in-process
implementation.

Per PORTING.md rule 5 the values are plain dicts with the TS keys
(`{"similarity", "verdict"}`, `{"sessionId"}`); the TypedDicts are
documentation only. A `DownloadedImage` is `{"bytes": bytes, "mediaType": str}`
(`tier4/media_source.py`).
"""
from __future__ import annotations

from typing import Any, Literal, Optional, Protocol, TypedDict


class AdaFaceComparison(TypedDict):
    similarity: Optional[float]
    verdict: str


class FaceCompareContext(TypedDict, total=False):
    """Who is asking — carried into the verifier's own log lines so a failure reads against its session."""

    sessionId: str


class FaceVerifier(Protocol):
    def compare(
        self,
        reference: Any,
        target: Any,
        context: Optional[FaceCompareContext] = None,
    ) -> AdaFaceComparison: ...


AdaFaceBand = Literal["STRONG_MATCH", "LIKELY_MATCH", "AMBIGUOUS", "LIKELY_DIFFERENT"]


def ada_face_band(similarity: float) -> AdaFaceBand:
    """The reference's similarity bands (informational — the decision thresholds
    are `combine_identity_verdict`'s)."""
    if similarity >= 0.5:
        return "STRONG_MATCH"
    if similarity >= 0.3:
        return "LIKELY_MATCH"
    if similarity >= 0.2:
        return "AMBIGUOUS"
    return "LIKELY_DIFFERENT"
