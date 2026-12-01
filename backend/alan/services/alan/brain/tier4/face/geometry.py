"""Port of server/services/alan/brain/tier4/face/geometry.ts.

The image geometry behind the brain's face alignment, as pure functions
over interleaved 8-bit pixel buffers — no OpenCV, no scikit-image:

  - `estimate_similarity_transform`  skimage `SimilarityTransform.estimate`
    (Umeyama, scale + rotation + translation, no reflection);
  - `warp_affine`                    `cv2.warpAffine(img, M, (w, h))` with
    its default bilinear sampling and a black (0) border;
  - `resize_bilinear`                `cv2.resize(img, (w, h))` with its
    default INTER_LINEAR sampling.

Pixel coordinates follow OpenCV: integer coordinates are pixel centres.

Python notes. A `RawImage` is a plain dict with the TS keys; its `data`
(`Uint8Array` upstream) is `bytes` on the way out and any bytes-like / int
sequence on the way in. Every function has a line-by-line pure-Python body
that needs nothing outside the stdlib. `warp_affine` and `resize_bilinear`
additionally have a numpy-vectorised twin, used automatically when numpy is
installed (the optional `face` extra — it always is when the verifier
actually runs, since onnxruntime needs it): the detector letterbox samples
up to 640×640 pixels per image, and the pure loop holds the GIL for all of it
(~2.5× the numpy time) in a process that is also serving live interviews.
Both bodies do the same IEEE-754 double operations in the same order and
round with the same `Math.round`, so they are byte-identical to each other
and to the TypeScript (pinned by the unit + parity tests, which run both).
"""
from __future__ import annotations

import math
from typing import Any, List, Optional, Sequence, TypedDict

Point = Sequence[float]

# Row-major 2×3 affine matrix `[[a, b, tx], [c, d, ty]]`:
# `(x, y) ↦ (a·x + b·y + tx, c·x + d·y + ty)`.
Affine2x3 = Sequence[Sequence[float]]


class RawImage(TypedDict):
    """Interleaved, row-major 8-bit pixels (`channels` per pixel)."""

    data: Any
    width: int
    height: int
    channels: int


# ── optional numpy accelerator ───────────────────────────────────────────────

#: Tests flip this off to pin the pure-Python bodies.
USE_NUMPY = True
_NUMPY: Any = None  # module once imported; False when not installed


def _numpy() -> Any:
    """numpy when installed (and not switched off), else None. Imported lazily
    so the app and the test-suite import cleanly without the `face` extra."""
    global _NUMPY
    if not USE_NUMPY:
        return None
    if _NUMPY is None:
        try:
            import numpy  # noqa: PLC0415

            _NUMPY = numpy
        except ImportError:
            _NUMPY = False
    return _NUMPY or None


def estimate_similarity_transform(src: Sequence[Point], dst: Sequence[Point]) -> Optional[List[List[float]]]:
    """Least-squares similarity transform mapping `src` onto `dst` (same point
    count, at least two distinct points). Umeyama's closed form for a proper
    rotation reduces, in 2-D, to: rotation angle `atan2(b, a)` where
    `a = Σ p·q` and `b = Σ p×q` over the demeaned points, scale
    `√(a² + b²) / Σ|p|²`, and the translation that maps the centroids — the
    same optimum skimage reaches through the SVD (its `d` vector exists only
    to forbid the reflection this form never produces). None for a degenerate
    source (all points coincide)."""
    n = len(src)
    if n < 2 or len(dst) != n:
        return None
    sx_mean = 0.0
    sy_mean = 0.0
    dx_mean = 0.0
    dy_mean = 0.0
    for i in range(n):
        sx_mean += src[i][0]
        sy_mean += src[i][1]
        dx_mean += dst[i][0]
        dy_mean += dst[i][1]
    sx_mean /= n
    sy_mean /= n
    dx_mean /= n
    dy_mean /= n

    dot = 0.0
    cross = 0.0
    src_norm = 0.0
    for i in range(n):
        px = src[i][0] - sx_mean
        py = src[i][1] - sy_mean
        qx = dst[i][0] - dx_mean
        qy = dst[i][1] - dy_mean
        dot += px * qx + py * qy
        cross += px * qy - py * qx
        src_norm += px * px + py * py
    if src_norm == 0:
        return None
    theta = math.atan2(cross, dot)
    scale = math.sqrt(dot * dot + cross * cross) / src_norm
    a = scale * math.cos(theta)
    b = -scale * math.sin(theta)
    c = scale * math.sin(theta)
    d = scale * math.cos(theta)
    tx = dx_mean - (a * sx_mean + b * sy_mean)
    ty = dy_mean - (c * sx_mean + d * sy_mean)
    return [
        [a, b, tx],
        [c, d, ty],
    ]


def apply_affine(m: Affine2x3, p: Point) -> List[float]:
    """`(x, y) ↦ M·(x, y, 1)`."""
    return [
        m[0][0] * p[0] + m[0][1] * p[1] + m[0][2],
        m[1][0] * p[0] + m[1][1] * p[1] + m[1][2],
    ]


def invert_affine(m: Affine2x3) -> Optional[List[List[float]]]:
    """The inverse of an invertible 2×3 affine (None when singular)."""
    (a, b, tx), (c, d, ty) = m
    det = a * d - b * c
    if not math.isfinite(det) or abs(det) < 1e-12:
        return None
    ia = d / det
    ib = -b / det
    ic = -c / det
    id_ = a / det
    return [
        [ia, ib, -(ia * tx + ib * ty)],
        [ic, id_, -(ic * tx + id_ * ty)],
    ]


def _sample_bilinear(
    data: Any,
    width: int,
    height: int,
    channels: int,
    sx: float,
    sy: float,
    out: bytearray,
    out_offset: int,
) -> None:
    """Bilinear sample of every channel at the (sub-pixel) source position, with
    taps outside the image reading 0 (OpenCV's BORDER_CONSTANT). Writes into
    `out[out_offset..]`."""
    if not (math.isfinite(sx) and math.isfinite(sy)):
        # JS: Math.floor(NaN/±Infinity) stays non-finite, no tap is inside the
        # image and every channel is written 0 (math.floor would raise here).
        for ch in range(channels):
            out[out_offset + ch] = 0
        return
    x0 = math.floor(sx)
    y0 = math.floor(sy)
    fx = sx - x0
    fy = sy - y0
    x1 = x0 + 1
    y1 = y0 + 1
    w00 = (1 - fx) * (1 - fy)
    w10 = fx * (1 - fy)
    w01 = (1 - fx) * fy
    w11 = fx * fy
    in00 = 0 <= x0 < width and 0 <= y0 < height
    in10 = 0 <= x1 < width and 0 <= y0 < height
    in01 = 0 <= x0 < width and 0 <= y1 < height
    in11 = 0 <= x1 < width and 0 <= y1 < height
    o00 = (y0 * width + x0) * channels
    o10 = (y0 * width + x1) * channels
    o01 = (y1 * width + x0) * channels
    o11 = (y1 * width + x1) * channels
    for ch in range(channels):
        v = 0.0
        if in00:
            v += w00 * data[o00 + ch]
        if in10:
            v += w10 * data[o10 + ch]
        if in01:
            v += w01 * data[o01 + ch]
        if in11:
            v += w11 * data[o11 + ch]
        # Math.round: nearest integer, ties toward +Infinity (v − floor(v) is
        # exact, so no floor(v + 0.5) double-rounding).
        f = math.floor(v)
        r = f + 1 if v - f >= 0.5 else f
        out[out_offset + ch] = max(0, min(255, r))


def _pixel_array(np: Any, img: RawImage) -> Any:
    """`img.data` as an `(height·width, channels)` uint8 array (no copy for bytes-likes)."""
    data = img["data"]
    if isinstance(data, (bytes, bytearray, memoryview)):
        flat = np.frombuffer(data, dtype=np.uint8)
    else:
        flat = np.asarray(data, dtype=np.uint8).reshape(-1)
    return flat.reshape(img["height"] * img["width"], img["channels"])


def _sample_bilinear_np(np: Any, img: RawImage, sx: Any, sy: Any) -> bytes:
    """`_sample_bilinear` for whole float64 coordinate arrays `sx`, `sy` (flat,
    in destination row-major order): the same four weighted taps added in the
    same order, the same out-of-image taps reading 0, the same Math.round and
    clamp — so the bytes equal the pure loop's."""
    width = img["width"]
    height = img["height"]
    pixels = _pixel_array(np, img)
    if pixels.shape[0] == 0:
        # No source pixel: no tap is ever inside, every sample is 0.
        return bytes(len(sx) * img["channels"])
    with np.errstate(invalid="ignore", over="ignore"):
        x0 = np.floor(sx)
        y0 = np.floor(sy)
        fx = sx - x0
        fy = sy - y0
        x1 = x0 + 1
        y1 = y0 + 1
        weights = (
            (x0, y0, (1 - fx) * (1 - fy)),
            (x1, y0, fx * (1 - fy)),
            (x0, y1, (1 - fx) * fy),
            (x1, y1, fx * fy),
        )
        v: Any = None
        for xs, ys, w in weights:
            # Comparisons on the floats (NaN/±Infinity are simply not inside),
            # and the index is only formed where the tap is inside.
            inside = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
            index = np.where(inside, ys * width + xs, 0).astype(np.int64)
            tap = np.where(inside[:, None], w[:, None] * pixels[index], 0.0)
            # A skipped tap adds +0.0, which leaves the running sum unchanged.
            v = tap if v is None else v + tap
        f = np.floor(v)
        r = f + (v - f >= 0.5)
    return np.clip(r, 0, 255).astype(np.uint8).tobytes()


def warp_affine(img: RawImage, m: Affine2x3, out_width: int, out_height: int) -> Optional[RawImage]:
    """`cv2.warpAffine(img, M, (out_width, out_height), borderValue=0)`: `M` maps
    source to destination; each destination pixel samples the source at the
    inverse-mapped position. None when `M` is singular."""
    inv = invert_affine(m)
    if not inv:
        return None
    (ia, ib, itx), (ic, id_, ity) = inv
    channels = img["channels"]
    np = _numpy()
    if np is not None:
        with np.errstate(invalid="ignore", over="ignore"):
            xs = np.arange(out_width, dtype=np.float64)[None, :]
            ys = np.arange(out_height, dtype=np.float64)[:, None]
            sx = (ia * xs + ib * ys + itx).reshape(-1)
            sy = (ic * xs + id_ * ys + ity).reshape(-1)
        data = _sample_bilinear_np(np, img, sx, sy)
    else:
        src = img["data"]
        width = img["width"]
        height = img["height"]
        out = bytearray(out_width * out_height * channels)
        for y in range(out_height):
            for x in range(out_width):
                sx = ia * x + ib * y + itx
                sy = ic * x + id_ * y + ity
                _sample_bilinear(src, width, height, channels, sx, sy, out, (y * out_width + x) * channels)
        data = bytes(out)
    return {
        "data": data,
        "width": out_width,
        "height": out_height,
        "channels": channels,
    }


def resize_bilinear(img: RawImage, out_width: int, out_height: int) -> RawImage:
    """`cv2.resize(img, (out_width, out_height))` (INTER_LINEAR): destination pixel
    `x` samples the source at `(x + 0.5)·(w / out_width) − 0.5`, clamped to the
    image, bilinear."""
    if out_width == img["width"] and out_height == img["height"]:
        return img
    channels = img["channels"]
    if out_width == 0 or out_height == 0:
        # JS: the scale is Infinity but no pixel is ever sampled — an empty image.
        return {"data": b"", "width": out_width, "height": out_height, "channels": channels}
    width = img["width"]
    height = img["height"]
    scale_x = width / out_width
    scale_y = height / out_height
    np = _numpy()
    if np is not None:
        ys = np.minimum(np.maximum((np.arange(out_height, dtype=np.float64) + 0.5) * scale_y - 0.5, 0), height - 1)
        xs = np.minimum(np.maximum((np.arange(out_width, dtype=np.float64) + 0.5) * scale_x - 0.5, 0), width - 1)
        sx = np.broadcast_to(xs[None, :], (out_height, out_width)).reshape(-1)
        sy = np.broadcast_to(ys[:, None], (out_height, out_width)).reshape(-1)
        data = _sample_bilinear_np(np, img, sx, sy)
    else:
        src = img["data"]
        out = bytearray(out_width * out_height * channels)
        for y in range(out_height):
            sy = min(max((y + 0.5) * scale_y - 0.5, 0), height - 1)
            for x in range(out_width):
                sx = min(max((x + 0.5) * scale_x - 0.5, 0), width - 1)
                _sample_bilinear(src, width, height, channels, sx, sy, out, (y * out_width + x) * channels)
        data = bytes(out)
    return {
        "data": data,
        "width": out_width,
        "height": out_height,
        "channels": channels,
    }
