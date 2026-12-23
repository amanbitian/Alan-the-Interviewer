"""Port of server/services/alan/brain/tier4/face/embedding.ts.

The recognition half of the brain's `_embed`, model-free: the ArcFace
landmark template the crop is aligned to, the crop → input-tensor
conversion, and the L2 normalisation + dot product that make the cosine
similarity.

Python notes. A `Float32Array` is an `array('f')` here: the stdlib type with
the same storage (every write rounds the double to float32, every read widens
it back), so the arithmetic below — done in doubles, like JS — rounds exactly
where the TypeScript does. Sums are explicit left-to-right loops: `sum()`
(compensated since Python 3.12) and numpy's pairwise/BLAS reductions would
round differently from the JS `for` loop.
"""
from __future__ import annotations

import math
from array import array
from typing import Any, List

from buddy.services.buddy.brain.tier4.face.geometry import RawImage

FACE_CROP_SIZE = 112
# InsightFace's `arcface_dst`: left eye, right eye, nose tip, left mouth corner, right mouth corner.
ARCFACE_TEMPLATE: List[List[float]] = [
    [38.2946, 51.6963],
    [73.5318, 51.5014],
    [56.0252, 71.7366],
    [41.5493, 92.3655],
    [70.7299, 92.2041],
]
# AdaFace's `((x / 255) − 0.5) / 0.5`.
RECOGNITION_MEAN = 127.5
RECOGNITION_STD = 127.5


def float32_array(values: Any) -> "array[float]":
    """`new Float32Array(values)` / `tensor.data as Float32Array`: any flat or
    shaped numeric container (list, `array`, numpy array) as a flat
    `array('f')`. Values that are already float32 pass through unchanged."""
    if isinstance(values, array) and values.typecode == "f":
        return values
    if hasattr(values, "reshape"):  # numpy array: flatten in C order, as `.data`
        values = values.reshape(-1)
    if hasattr(values, "tolist"):
        values = values.tolist()
    return array("f", values)


def recognition_tensor(crop: RawImage, order: str) -> "array[float]":
    """The 112×112 RGB crop as the recognition model's `1×3×112×112` input (CHW, `(x − 127.5) / 127.5`)."""
    plane = crop["width"] * crop["height"]
    out = array("f", bytes(4 * 3 * plane))
    channels = [2, 1, 0] if order == "bgr" else [0, 1, 2]
    data = crop["data"]
    for i in range(plane):
        src = i * 3
        for c in range(3):
            out[c * plane + i] = (data[src + channels[c]] - RECOGNITION_MEAN) / RECOGNITION_STD
    return out


def l2_normalise(vector: Any) -> "array[float]":
    values = float32_array(vector).tolist()
    total = 0.0
    for x in values:
        total += x * x
    norm = math.sqrt(total)
    return array("f", [x / norm if norm > 0 else x for x in values])


def cosine_similarity(a: Any, b: Any) -> float:
    """Dot product — the cosine similarity of two L2-normalised embeddings."""
    left = float32_array(a).tolist()
    right = float32_array(b).tolist()
    total = 0.0
    for i in range(len(left)):
        # JS: reading past the end of `b` is `undefined` → the sum is NaN.
        total += left[i] * (right[i] if i < len(right) else math.nan)
    return total
