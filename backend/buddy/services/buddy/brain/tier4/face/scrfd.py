"""Port of server/services/alan/brain/tier4/face/scrfd.ts.

SCRFD face detection (InsightFace `buffalo_l` / `det_10g.onnx`) as pure
functions around the ONNX session: the input letterbox, the output decode
and the NMS, ported from InsightFace's `model_zoo/scrfd.py` with the
defaults `FaceAnalysis.prepare(det_size=(640, 640))` gives the brain's
pipeline (`det_thresh` 0.5, `nms_thresh` 0.4). Everything here is
synchronous and model-free so it is unit-testable; `OnnxFaceVerifier`
runs the session in between.

Model contract (`det_10g.onnx`): input `1×3×H×W` float32 RGB normalised
`(x − 127.5) / 128`; nine outputs in model order — scores, then boxes,
then keypoints, each for strides 8 / 16 / 32 with two anchors per cell:
`[N×1] ×3, [N×4] ×3, [N×10] ×3`, distances expressed in stride units.

Python notes. Candidates / faces are plain dicts with the TS keys (`bbox`,
`score`, `kps`), points are `[x, y]` lists; the detector input's `data`
(`Float32Array` upstream) is an `array('f')`. Model outputs may be lists,
`array('f')` or numpy float32 arrays of any shape: they are flattened and
widened to Python floats first, so the decode arithmetic runs in doubles as
in JS (indexing a numpy float32 array would compute in float32).
"""
from __future__ import annotations

import functools
import math
from array import array
from typing import Any, Dict, List, Sequence, TypedDict

from buddy.services.buddy.brain.tier4.face.geometry import RawImage, _numpy, _pixel_array, resize_bilinear

SCRFD_INPUT_SIZE = 640
SCRFD_DET_THRESH = 0.5
SCRFD_NMS_THRESH = 0.4
SCRFD_STRIDES: Sequence[int] = (8, 16, 32)
SCRFD_NUM_ANCHORS = 2
INPUT_MEAN = 127.5
INPUT_STD = 128


class DetectedFace(TypedDict):
    # `[x1, y1, x2, y2]` in the original image's pixels.
    bbox: List[float]
    score: float
    # Left eye, right eye, nose tip, left mouth corner, right mouth corner.
    kps: List[List[float]]


class DetectorInput(TypedDict):
    # `1×3×SCRFD_INPUT_SIZE×SCRFD_INPUT_SIZE`, CHW.
    data: Any
    # Resized-pixel / original-pixel ratio (`det_scale`).
    scale: float


class ScrfdCandidate(TypedDict):
    bbox: List[float]
    score: float
    kps: List[List[float]]


def _js_div(a: float, b: float) -> float:
    """JS `/`: a zero divisor gives ±Infinity / NaN instead of raising."""
    try:
        return a / b
    except ZeroDivisionError:
        if a == 0 or math.isnan(a):
            return math.nan
        return math.copysign(math.inf, a) * math.copysign(1.0, b)


def _js_max(a: float, b: float) -> float:
    """`Math.max(a, b)` — NaN if either is NaN (Python's `max` depends on argument order)."""
    if math.isnan(a) or math.isnan(b):
        return math.nan
    return max(a, b)


def _js_min(a: float, b: float) -> float:
    """`Math.min(a, b)` — NaN if either is NaN."""
    if math.isnan(a) or math.isnan(b):
        return math.nan
    return min(a, b)


def detector_input_size(width: int, height: int, size: int = SCRFD_INPUT_SIZE) -> Dict[str, Any]:
    """`_detect_candidates`' letterbox: fit inside the square keeping aspect, pad bottom/right with black."""
    image_ratio = _js_div(height, width)
    if image_ratio > 1:
        new_height = size
        new_width = math.floor(new_height / image_ratio)
    else:
        new_width = size
        new_height = math.floor(new_width * image_ratio)
    return {"width": new_width, "height": new_height, "scale": _js_div(new_height, height)}


def prepare_detector_input(image: RawImage, size: int = SCRFD_INPUT_SIZE) -> DetectorInput:
    """The detector's input tensor for an RGB image (`blobFromImage(..., swapRB=True)` on the BGR original)."""
    if image["channels"] != 3:
        raise ValueError(f"detector input must be RGB, got {image['channels']} channels")
    target = detector_input_size(image["width"], image["height"], size)
    resized = resize_bilinear(image, target["width"], target["height"])
    plane = size * size
    # Padding is what `det_img = np.zeros(...)` gives: the reference pads the
    # uint8 image with zeros BEFORE normalising, so padded cells are
    # (0 − 127.5) / 128.
    pad_value = (0 - INPUT_MEAN) / INPUT_STD
    resized_width = resized["width"]
    resized_height = resized["height"]
    data = array("f")
    np = _numpy()
    if np is not None and resized_width <= size and resized_height <= size:
        # Same doubles, same float32 rounding on store as the loop below.
        tensor = np.full((3, size, size), pad_value, dtype=np.float32)
        if resized_width > 0 and resized_height > 0:
            pixels = _pixel_array(np, resized).reshape(resized_height, resized_width, 3)
            tensor[:, :resized_height, :resized_width] = (
                (pixels.astype(np.float64) - INPUT_MEAN) / INPUT_STD
            ).transpose(2, 0, 1)
        data.frombytes(tensor.tobytes())
        return {"data": data, "scale": target["scale"]}
    data.frombytes(bytes(4 * 3 * plane))
    source = resized["data"]
    for y in range(resized_height):
        for x in range(resized_width):
            src = (y * resized_width + x) * 3
            dst = y * size + x
            data[dst] = (source[src] - INPUT_MEAN) / INPUT_STD
            data[plane + dst] = (source[src + 1] - INPUT_MEAN) / INPUT_STD
            data[2 * plane + dst] = (source[src + 2] - INPUT_MEAN) / INPUT_STD
    for y in range(size):
        for x in range(size):
            if y < resized_height and x < resized_width:
                continue
            dst = y * size + x
            data[dst] = pad_value
            data[plane + dst] = pad_value
            data[2 * plane + dst] = pad_value
    return {"data": data, "scale": target["scale"]}


def _flat_floats(values: Any) -> Any:
    """One model output as a flat sequence of Python floats (`tensor.data`)."""
    if hasattr(values, "reshape"):  # numpy array, any shape
        values = values.reshape(-1)
    if hasattr(values, "tolist"):
        values = values.tolist()
    return values


def decode_scrfd(
    outputs: Sequence[Any],
    input_width: int,
    input_height: int,
    threshold: float = SCRFD_DET_THRESH,
) -> List[ScrfdCandidate]:
    """`SCRFD.forward`: anchors are the stride grid's cell origins, each
    repeated `SCRFD_NUM_ANCHORS` times consecutively; boxes and keypoints are
    distances from the anchor in stride units. Only cells scoring at least
    `threshold` are decoded. `outputs` is the session's outputs in model order."""
    fmc = len(SCRFD_STRIDES)
    if len(outputs) != fmc * 3:
        raise ValueError(
            f"SCRFD expects {fmc * 3} outputs (scores, boxes, keypoints × strides), got {len(outputs)}"
        )
    candidates: List[ScrfdCandidate] = []
    for idx, stride in enumerate(SCRFD_STRIDES):
        scores = _flat_floats(outputs[idx])
        boxes = _flat_floats(outputs[idx + fmc])
        kps = _flat_floats(outputs[idx + fmc * 2])
        grid_width = math.floor(input_width / stride)
        grid_height = math.floor(input_height / stride)
        count = grid_width * grid_height * SCRFD_NUM_ANCHORS
        if len(scores) != count:
            raise ValueError(f"SCRFD stride {stride}: expected {count} anchors, got {len(scores)}")
        for i in range(count):
            score = scores[i]
            if score < threshold:
                continue
            cell = i // SCRFD_NUM_ANCHORS
            cx = (cell % grid_width) * stride
            cy = (cell // grid_width) * stride
            b = i * 4
            k = i * 10
            candidates.append(
                {
                    "score": score,
                    "bbox": [
                        cx - boxes[b] * stride,
                        cy - boxes[b + 1] * stride,
                        cx + boxes[b + 2] * stride,
                        cy + boxes[b + 3] * stride,
                    ],
                    "kps": [
                        [cx + kps[k] * stride, cy + kps[k + 1] * stride],
                        [cx + kps[k + 2] * stride, cy + kps[k + 3] * stride],
                        [cx + kps[k + 4] * stride, cy + kps[k + 5] * stride],
                        [cx + kps[k + 6] * stride, cy + kps[k + 7] * stride],
                        [cx + kps[k + 8] * stride, cy + kps[k + 9] * stride],
                    ],
                }
            )
    return candidates


def nms(dets: Sequence[ScrfdCandidate], threshold: float = SCRFD_NMS_THRESH) -> List[int]:
    """`SCRFD.nms` over score-descending candidates (the reference's `+ 1` areas included); returns kept indices."""

    def area(d: ScrfdCandidate) -> float:
        return (d["bbox"][2] - d["bbox"][0] + 1) * (d["bbox"][3] - d["bbox"][1] + 1)

    order = list(range(len(dets)))
    keep: List[int] = []
    while len(order) > 0:
        i = order[0]
        keep.append(i)
        a = dets[i]
        remaining: List[int] = []
        for j in order[1:]:
            b = dets[j]
            xx1 = _js_max(a["bbox"][0], b["bbox"][0])
            yy1 = _js_max(a["bbox"][1], b["bbox"][1])
            xx2 = _js_min(a["bbox"][2], b["bbox"][2])
            yy2 = _js_min(a["bbox"][3], b["bbox"][3])
            w = _js_max(0, xx2 - xx1 + 1)
            h = _js_max(0, yy2 - yy1 + 1)
            inter = w * h
            overlap = _js_div(inter, area(a) + area(b) - inter)
            if overlap <= threshold:
                remaining.append(j)
        order = remaining
    return keep


def select_faces(
    candidates: Sequence[ScrfdCandidate],
    scale: float,
    nms_threshold: float = SCRFD_NMS_THRESH,
) -> List[DetectedFace]:
    """`SCRFD.detect` after the forward pass: map the candidates back to original
    pixels (`/ det_scale`), order by score, suppress overlaps."""
    scaled: List[ScrfdCandidate] = [
        {
            "score": c["score"],
            "bbox": [
                _js_div(c["bbox"][0], scale),
                _js_div(c["bbox"][1], scale),
                _js_div(c["bbox"][2], scale),
                _js_div(c["bbox"][3], scale),
            ],
            "kps": [[_js_div(x, scale), _js_div(y, scale)] for x, y in c["kps"]],
        }
        for c in candidates
    ]

    def by_score_then_index(p: Any, q: Any) -> float:
        # `q.c.score - p.c.score || p.i - q.i` (a 0 or NaN difference falls through to the index)
        diff = q[1]["score"] - p[1]["score"]
        if diff and not math.isnan(diff):
            return diff
        return p[0] - q[0]

    ordered = [c for _, c in sorted(enumerate(scaled), key=functools.cmp_to_key(by_score_then_index))]
    return [
        {"bbox": ordered[i]["bbox"], "score": ordered[i]["score"], "kps": ordered[i]["kps"]}
        for i in nms(ordered, nms_threshold)
    ]


def face_area(face: DetectedFace) -> float:
    """`(x2 − x1) · (y2 − y1)` — the brain sorts faces by this and keeps the largest."""
    return (face["bbox"][2] - face["bbox"][0]) * (face["bbox"][3] - face["bbox"][1])
