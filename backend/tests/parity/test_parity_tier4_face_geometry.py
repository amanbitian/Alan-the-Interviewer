"""Parity: brain/tier4/face/{geometry,embedding,scrfd,FaceVerifyConfig,FaceVerifier}.ts
(+ OnnxFaceVerifier.ts's embed/compare flow) vs the Python port.

Every pure numeric helper is driven with fixed-seed random inputs plus
hand-picked edge cases and must return what the ORIGINAL TypeScript returns
under Node. Integer / pixel / float32 results are compared EXACTLY (both
sides do the same IEEE-754 double operations in the same order); only the
similarity transform — which goes through libm's atan2/sin/cos, where V8 and
the platform libm may differ in the last bit — uses a 1e-9 tolerance.

`OnnxFaceVerifier.ts` itself is bundled with its two native imports swapped
for fakes (`source_patches`: `import('onnxruntime-node')` / `import('sharp')`
→ globals the prelude defines): a pass-through "decoder" for a toy image
format, a detector that replays a scripted face list and a recognition model
that is a fixed projection of its input tensor. The Python verifier gets the
same fakes, so `embed` / `compare` — letterbox → decode → NMS → largest face
→ alignment → warp → tensor → L2 → cosine → rounding → band — are compared
end to end. NOT parity-tested (needs the real libraries / models): sharp's
image decode vs Pillow's (`decode_to_rgb`), the real ONNX sessions, the model
load + sha256 path (`_load_models`, covered with fakes in
tests/test_tier4_face_models.py), and `is_face_verify_configured` for a
non-blank bucket (locally it also checks the model files on disk).
"""
from __future__ import annotations

import hashlib
import math
import random
from array import array
from typing import Any, Callable, Optional

import pytest

from buddy.services.buddy.brain.tier4.face import embedding as emb
from buddy.services.buddy.brain.tier4.face import face_verifier as fv
from buddy.services.buddy.brain.tier4.face import face_verify_config as cfg
from buddy.services.buddy.brain.tier4.face import geometry as geo
from buddy.services.buddy.brain.tier4.face import onnx_face_verifier as verifier_module
from buddy.services.buddy.brain.tier4.face import scrfd
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.m5_bridge import ts_const
from tests.parity.ts_bridge import requires_ts

FACE = "server/services/alan/brain/tier4/face/"
GEOMETRY = FACE + "geometry"
EMBEDDING = FACE + "embedding"
SCRFD = FACE + "scrfd"
CONFIG = FACE + "FaceVerifyConfig"
VERIFIER = FACE + "FaceVerifier"
ONNX = FACE + "OnnxFaceVerifier"

# Typed arrays would cross the JSON bridge as `{"0": …, "1": …}` objects.
TYPED_ARRAYS_AS_LISTS = (
    "Float32Array.prototype.toJSON = function () { return Array.from(this); };"
    "Uint8Array.prototype.toJSON = function () { return Array.from(this); };"
)


def ts(module: str, fn: str, arg_lists: list[list[Any]], prelude: str = "", **kwargs: Any) -> list[Any]:
    return ts_call_batch_ext(module, fn, arg_lists, prelude=TYPED_ARRAYS_AS_LISTS + prelude, **kwargs)


def plain(value: Any) -> Any:
    """A Python result as the JSON value its JS twin serialises to."""
    if isinstance(value, (bytes, bytearray)):
        return list(value)
    if isinstance(value, array):
        return value.tolist()
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None  # JSON.stringify(NaN / ±Infinity) === 'null'
    return value


def same(py: Any, js: Any, tol: float) -> bool:
    if isinstance(py, dict) and isinstance(js, dict):
        return py.keys() == js.keys() and all(same(py[k], js[k], tol) for k in py)
    if isinstance(py, list) and isinstance(js, list):
        return len(py) == len(js) and all(same(a, b, tol) for a, b in zip(py, js))
    if isinstance(py, bool) or isinstance(js, bool) or py is None or js is None or isinstance(py, str):
        return py is js if not isinstance(py, str) else py == js
    if isinstance(py, (int, float)) and isinstance(js, (int, float)):
        if tol == 0:
            return py == js
        return abs(py - js) <= tol * max(1.0, abs(py), abs(js))
    return False


def check(
    module: str,
    ts_fn: str,
    py_fn: Callable[..., Any],
    arg_lists: list[list[Any]],
    tol: float = 0,
    prelude: str = "",
) -> int:
    results = ts(module, ts_fn, arg_lists, prelude)
    mismatches = []
    for args, expected in zip(arg_lists, results):
        try:
            actual: Any = plain(py_fn(*args))
        except Exception as err:  # noqa: BLE001
            actual = {"__error__": str(err)}
        if isinstance(expected, dict) and "__error__" in expected:
            # Both must reject the input, with the same message.
            ok = isinstance(actual, dict) and actual.get("__error__") == expected["__error__"]
        else:
            ok = same(actual, expected, tol)
        if not ok:
            mismatches.append((args, actual, expected))
    assert not mismatches, (
        f"{ts_fn}: {len(mismatches)}/{len(arg_lists)} mismatches; first:\n"
        f" args={str(mismatches[0][0])[:600]}\n py={str(mismatches[0][1])[:600]}\n ts={str(mismatches[0][2])[:600]}"
    )
    return len(arg_lists)


@pytest.fixture(params=["numpy", "pure"])
def backend(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Both bodies of the pixel loops (numpy accelerator / pure-Python port) against the TS."""
    if request.param == "numpy":
        pytest.importorskip("numpy")
    monkeypatch.setattr(geo, "USE_NUMPY", request.param == "numpy")
    return request.param


def f32(value: float) -> float:
    """The nearest float32, as a double — what a Float32Array holds."""
    return array("f", [value])[0]


def random_image(rng: random.Random, width: int, height: int, channels: int = 3) -> dict[str, Any]:
    return {
        "data": [rng.randrange(256) for _ in range(width * height * channels)],
        "width": width,
        "height": height,
        "channels": channels,
    }


def py_image(image: dict[str, Any]) -> dict[str, Any]:
    return {**image, "data": bytes(image["data"])}


def random_points(rng: random.Random, n: int, spread: float = 300) -> list[list[float]]:
    return [[rng.uniform(-spread, spread), rng.uniform(-spread, spread)] for _ in range(n)]


def random_affine(rng: random.Random) -> list[list[float]]:
    kind = rng.random()
    if kind < 0.6:  # a similarity, like the ones the aligner produces
        angle = rng.uniform(-math.pi, math.pi)
        scale = rng.uniform(0.1, 4)
        return [
            [scale * math.cos(angle), -scale * math.sin(angle), rng.uniform(-60, 60)],
            [scale * math.sin(angle), scale * math.cos(angle), rng.uniform(-60, 60)],
        ]
    if kind < 0.9:  # any affine
        return [[rng.uniform(-3, 3) for _ in range(3)], [rng.uniform(-3, 3) for _ in range(3)]]
    row = [rng.uniform(-2, 2), rng.uniform(-2, 2), rng.uniform(-5, 5)]
    k = rng.uniform(-2, 2)
    return [row, [row[0] * k, row[1] * k, rng.uniform(-5, 5)]]  # singular


# ─── geometry.ts ──────────────────────────────────────────────────────────


@requires_ts
def test_estimate_similarity_transform():
    rng = random.Random(1)
    cases: list[list[Any]] = []
    for _ in range(400):
        n = rng.choice([2, 3, 5, 5, 5, 8])
        cases.append([random_points(rng, n), random_points(rng, n, 112)])
    for _ in range(200):  # five landmarks onto the ArcFace template, as the verifier calls it
        cases.append([random_points(rng, 5, 2000), emb.ARCFACE_TEMPLATE])
    cases += [
        [[[1, 1], [1, 1]], [[0, 0], [1, 1]]],  # degenerate source
        [[[1, 1]], [[0, 0]]],  # fewer than two points
        [[[1, 1], [2, 2]], [[0, 0]]],  # length mismatch
        [[], []],
        [[[0, 0], [1, 0]], [[5, 5], [5, 5]]],  # degenerate destination → zero scale
        [[[0, 0], [1, 0], [0, 1]], [[0, 0], [-1, 0], [0, 1]]],  # a reflection is never chosen
        [emb.ARCFACE_TEMPLATE, emb.ARCFACE_TEMPLATE],
    ]
    assert check(GEOMETRY, "estimateSimilarityTransform", geo.estimate_similarity_transform, cases, tol=1e-9) >= 600


@requires_ts
def test_apply_and_invert_affine():
    rng = random.Random(2)
    affines = [random_affine(rng) for _ in range(500)]
    affines += [
        [[1, 2, 0], [2, 4, 0]],
        [[2, 0, 10], [0, 2, -4]],
        [[1e-6, 0, 0], [0, 1e-6, 0]],  # det = 1e-12 boundary
        [[1e-7, 0, 0], [0, 1e-6, 0]],
        [[0, 0, 0], [0, 0, 0]],
        [[1e200, 0, 0], [0, 1e200, 0]],  # det overflows → not finite → null
    ]
    check(GEOMETRY, "invertAffine", geo.invert_affine, [[m] for m in affines])
    check(GEOMETRY, "applyAffine", geo.apply_affine, [[m, random_points(rng, 1)[0]] for m in affines])


@requires_ts
def test_warp_affine(backend):
    rng = random.Random(3)
    cases: list[list[Any]] = []
    for _ in range(120):
        image = random_image(rng, rng.randint(1, 24), rng.randint(1, 24), rng.choice([1, 3, 3, 4]))
        cases.append([image, random_affine(rng), rng.randint(1, 20), rng.randint(1, 20)])
    image = random_image(rng, 6, 5)
    cases += [
        [image, [[1, 0, 0], [0, 1, 0]], 6, 5],  # identity
        [image, [[1, 0, 1], [0, 1, 0]], 6, 5],  # shift: black border
        [image, [[1, 0, -0.5], [0, 1, 0]], 2, 1],  # half-pixel ties round up
        [image, [[1, 0, 0.5], [0, 1, 0.5]], 7, 6],
        [image, [[1, 1, 0], [1, 1, 0]], 2, 2],  # singular → null
        [image, [[1, 0, 1000], [0, 1, 1000]], 4, 4],  # entirely outside
        [image, [[1e-5, 0, 1e305], [0, 1e-5, 0]], 3, 3],  # sample positions overflow to −Infinity
        [image, [[1, 0, 0], [0, 1, 0]], 0, 3],  # empty output
    ]
    for _ in range(4):  # the verifier's own call: a five-point alignment to the 112×112 crop
        image = random_image(rng, 60, 48)
        m = geo.estimate_similarity_transform(random_points(rng, 5, 40), emb.ARCFACE_TEMPLATE)
        cases.append([image, m, 112, 112])
    check(GEOMETRY, "warpAffine", lambda img, m, w, h: geo.warp_affine(py_image(img), m, w, h), cases)


@requires_ts
def test_resize_bilinear(backend):
    rng = random.Random(4)
    cases: list[list[Any]] = []
    for _ in range(150):
        image = random_image(rng, rng.randint(1, 30), rng.randint(1, 30), rng.choice([1, 3, 3, 4]))
        cases.append([image, rng.randint(1, 40), rng.randint(1, 40)])
    image = random_image(rng, 4, 2)
    cases += [
        [image, 4, 2],  # same size: the input itself
        [image, 2, 1],
        [image, 8, 4],
        [image, 1, 1],
        [image, 0, 5],  # degenerate letterbox
        [image, 5, 0],
        [random_image(rng, 1, 1), 7, 3],
        [random_image(rng, 90, 70), 64, 49],
        [random_image(rng, 33, 21), 160, 101],
    ]
    check(GEOMETRY, "resizeBilinear", lambda img, w, h: geo.resize_bilinear(py_image(img), w, h), cases)


# ─── scrfd.ts ─────────────────────────────────────────────────────────────


@requires_ts
def test_scrfd_constants():
    assert scrfd.SCRFD_INPUT_SIZE == ts_const(SCRFD, "SCRFD_INPUT_SIZE")
    assert scrfd.SCRFD_DET_THRESH == ts_const(SCRFD, "SCRFD_DET_THRESH")
    assert scrfd.SCRFD_NMS_THRESH == ts_const(SCRFD, "SCRFD_NMS_THRESH")
    assert list(scrfd.SCRFD_STRIDES) == ts_const(SCRFD, "SCRFD_STRIDES")
    assert scrfd.SCRFD_NUM_ANCHORS == ts_const(SCRFD, "SCRFD_NUM_ANCHORS")
    assert emb.FACE_CROP_SIZE == ts_const(EMBEDDING, "FACE_CROP_SIZE")
    assert emb.ARCFACE_TEMPLATE == ts_const(EMBEDDING, "ARCFACE_TEMPLATE")
    assert cfg.FACE_MODELS == ts_const(CONFIG, "FACE_MODELS")


@requires_ts
def test_detector_input_size():
    rng = random.Random(5)
    cases: list[list[Any]] = [[rng.randint(1, 5000), rng.randint(1, 5000)] for _ in range(500)]
    cases += [[rng.randint(1, 3000), rng.randint(1, 3000), rng.choice([32, 64, 320, 1024])] for _ in range(200)]
    cases += [[1280, 720], [480, 640], [300, 900], [640, 640], [1, 1], [1, 2000], [2000, 1], [641, 640], [640, 641]]
    assert check(SCRFD, "detectorInputSize", scrfd.detector_input_size, cases) >= 700


@requires_ts
def test_prepare_detector_input(backend):
    rng = random.Random(6)
    cases: list[list[Any]] = []
    for _ in range(30):
        cases.append([random_image(rng, rng.randint(1, 90), rng.randint(1, 90)), rng.choice([16, 32, 64])])
    cases += [
        [random_image(rng, 64, 64), 64],  # no resize, no padding
        [random_image(rng, 1, 40), 32],  # letterbox collapses to zero width: all padding
        [random_image(rng, 40, 1), 32],
        [random_image(rng, 3, 3, 4), 16],  # not RGB → throws
    ]
    if backend == "numpy":  # one full-size input (seconds in the pure-Python body)
        cases.append([random_image(rng, 200, 150)])
    check(
        SCRFD,
        "prepareDetectorInput",
        lambda img, *size: scrfd.prepare_detector_input(py_image(img), *size),
        cases,
    )


def scrfd_outputs(rng: random.Random, width: int, height: int, hit_rate: float) -> list[list[float]]:
    counts = [(width // s) * (height // s) * scrfd.SCRFD_NUM_ANCHORS for s in scrfd.SCRFD_STRIDES]
    scores = [
        [f32(rng.uniform(0.5, 1) if rng.random() < hit_rate else rng.uniform(0, 0.5)) for _ in range(c)]
        for c in counts
    ]
    boxes = [[f32(rng.uniform(-1, 6)) for _ in range(c * 4)] for c in counts]
    kps = [[f32(rng.uniform(-4, 4)) for _ in range(c * 10)] for c in counts]
    return scores + boxes + kps


@requires_ts
def test_decode_scrfd():
    rng = random.Random(7)
    cases: list[list[Any]] = []
    for _ in range(60):
        width, height = rng.choice([32, 64, 96, 128]), rng.choice([32, 64, 96, 128])
        args: list[Any] = [scrfd_outputs(rng, width, height, rng.choice([0, 0.05, 0.3, 1])), width, height]
        if rng.random() < 0.4:
            args.append(f32(rng.uniform(0.1, 0.95)))
        cases.append(args)
    outputs = scrfd_outputs(rng, 64, 64, 0.2)
    exact = scrfd_outputs(rng, 32, 32, 0)
    exact[0][3] = 0.5  # exactly the threshold is kept
    cases += [
        [outputs[:8], 64, 64],  # wrong output count → throws
        [outputs, 32, 32],  # wrong anchor count → throws
        [exact, 32, 32],
        [scrfd_outputs(rng, 640, 640, 0.001), 640, 640],  # the real model's shape
        [scrfd_outputs(rng, 100, 70, 0.3), 100, 70],  # sizes that are not multiples of the strides
    ]
    check(SCRFD, "decodeScrfd", scrfd.decode_scrfd, cases)


def random_candidates(rng: random.Random, n: int, canvas: float = 300) -> list[dict[str, Any]]:
    out = []
    for _ in range(n):
        x1, y1 = rng.uniform(-20, canvas), rng.uniform(-20, canvas)
        w, h = rng.uniform(-3, 120), rng.uniform(-3, 120)
        if rng.random() < 0.3:  # integer boxes hit the `overlap <= threshold` edge more often
            x1, y1, w, h = float(round(x1 / 10) * 10), float(round(y1 / 10) * 10), float(round(w / 10) * 10), float(round(h / 10) * 10)
        out.append(
            {
                "bbox": [x1, y1, x1 + w, y1 + h],
                "score": rng.choice([0.5, 0.75, 0.9]) if rng.random() < 0.3 else f32(rng.uniform(0.5, 1)),
                "kps": random_points(rng, 5, canvas),
            }
        )
    return out


@requires_ts
def test_nms_select_faces_and_face_area():
    rng = random.Random(8)
    nms_cases: list[list[Any]] = []
    select_cases: list[list[Any]] = []
    for _ in range(300):
        candidates = random_candidates(rng, rng.randint(0, 14))
        ordered = sorted(candidates, key=lambda c: -c["score"])
        nms_cases.append([ordered] if rng.random() < 0.6 else [ordered, rng.choice([0, 0.2, 0.4, 0.7, 1])])
        args: list[Any] = [candidates, rng.choice([0.5, 1, 640 / 900, rng.uniform(0.05, 3)])]
        if rng.random() < 0.3:
            args.append(rng.choice([0, 0.3, 0.9]))
        select_cases.append(args)
    box = {"bbox": [0, 0, 100, 100], "score": 0.9, "kps": random_points(rng, 5)}
    nms_cases += [
        [[]],
        [[box, box]],
        [[{**box, "bbox": [0, 0, -1, -1]}, {**box, "bbox": [0, 0, -1, -1]}]],  # zero areas: 0 / 0
        [[box, {**box, "bbox": [100, 100, 200, 200]}], 0],
    ]
    select_cases += [[[], 0.5], [[box], 0.5], [[box, {**box, "score": 0.95}], 2]]
    assert check(SCRFD, "nms", scrfd.nms, nms_cases) >= 300
    assert check(SCRFD, "selectFaces", scrfd.select_faces, select_cases) >= 300
    faces = [c for case in select_cases[:80] for c in case[0]]
    check(SCRFD, "faceArea", scrfd.face_area, [[face] for face in faces])


# ─── embedding.ts / FaceVerifier.ts ───────────────────────────────────────


@requires_ts
def test_recognition_tensor():
    rng = random.Random(9)
    cases: list[list[Any]] = []
    for _ in range(40):
        cases.append([random_image(rng, rng.randint(1, 12), rng.randint(1, 12)), rng.choice(["bgr", "rgb"])])
    crop = random_image(rng, 112, 112)
    cases += [[crop, "bgr"], [crop, "rgb"], [crop, "RGB"], [crop, ""]]  # anything but 'bgr' is RGB order
    all_values = {"data": [v for v in range(256) for _ in range(3)], "width": 16, "height": 16, "channels": 3}
    cases.append([all_values, "bgr"])
    check(EMBEDDING, "recognitionTensor", lambda crop, order: emb.recognition_tensor(py_image(crop), order), cases)


@requires_ts
def test_l2_normalise_and_cosine_similarity():
    rng = random.Random(10)
    vectors: list[list[float]] = []
    for _ in range(300):
        n = rng.choice([1, 2, 16, 512])
        scale = rng.choice([1e-20, 1e-3, 1, 1, 50, 1e18])
        vectors.append([f32(rng.gauss(0, 1) * scale) for _ in range(n)])
    vectors += [[0.0, 0.0], [3.0, 4.0], [f32(1e-30)] * 4, [-1.0]]
    check(EMBEDDING, "l2Normalise", emb.l2_normalise, [[v] for v in vectors])
    units = [emb.l2_normalise(v).tolist() for v in vectors]
    pairs: list[list[Any]] = []
    for _ in range(300):
        a = rng.choice(units)
        same_length = [u for u in units if len(u) == len(a)]
        pairs.append([a, rng.choice(same_length)])
    pairs += [[units[0], units[0]], [[1.0, 0.0], [0.0, 1.0]], [[], []]]
    assert check(EMBEDDING, "cosineSimilarity", emb.cosine_similarity, pairs) >= 300


@requires_ts
def test_ada_face_band():
    rng = random.Random(11)
    cases = [[rng.uniform(-1, 1)] for _ in range(500)]
    cases += [[v] for v in (0.5, 0.3, 0.2, 0.19999999999999998, 0.49999999999999994, 0.29999999999999993, 0, 1, -1)]
    cases += [[f32(v)] for v in (0.5, 0.3, 0.2)]
    assert check(VERIFIER, "adaFaceBand", fv.ada_face_band, cases) >= 500


# ─── FaceVerifyConfig.ts ──────────────────────────────────────────────────


@requires_ts
def test_face_model_object_name_and_blank_bucket():
    rng = random.Random(12)
    pieces = ["buddy", "models", "face", "/", "//", " ", "\t", " ", "a b", "x", "﻿", ""]
    cases: list[list[Any]] = []
    for _ in range(300):
        prefix = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 6)))
        cases.append([{"bucket": "b", "prefix": prefix, "recognitionInput": "bgr"}, rng.choice(["detector", "recognition"])])
    cases += [
        [{"bucket": "b", "prefix": "buddy/models/face", "recognitionInput": "bgr"}, "detector"],
        [{"bucket": "b", "prefix": "/buddy/models/face/", "recognitionInput": "bgr"}, "recognition"],
        [{"bucket": "b", "prefix": "", "recognitionInput": "bgr"}, "recognition"],
        [{"bucket": "b", "prefix": None, "recognitionInput": "bgr"}, "detector"],
        [{"bucket": "b", "prefix": "///", "recognitionInput": "bgr"}, "detector"],
    ]
    assert check(CONFIG, "faceModelObjectName", cfg.face_model_object_name, cases) >= 300
    # Only the blank-bucket half is comparable: locally a non-blank "bucket" is
    # a directory that must also hold the model files.
    blank = [[{"bucket": b, "prefix": "buddy/models/face", "recognitionInput": "bgr"}] for b in ("", "  ", "\t\n", " ", None)]
    check(CONFIG, "isFaceVerifyConfigured", cfg.is_face_verify_configured, blank)


@requires_ts
def test_sha256_and_model_hash_assertion():
    texts = ["abc", "", "not a model", "héllo ✓", "x" * 5000]
    # Strings cross the bridge; Node hashes their UTF-8 bytes.
    check(CONFIG, "sha256Hex", lambda text: cfg.sha256_hex(text.encode("utf-8")), [[t] for t in texts])
    assert cfg.sha256_hex(b"abc") == hashlib.sha256(b"abc").hexdigest()
    cases = [[kind, text] for kind in ("detector", "recognition") for text in texts]
    # Every one is rejected, with the same message on both sides.
    results = ts(CONFIG, "assertFaceModelHash", cases)
    assert all("__error__" in r for r in results)
    check(CONFIG, "assertFaceModelHash", lambda kind, text: cfg.assert_face_model_hash(kind, text.encode("utf-8")), cases)


# ─── OnnxFaceVerifier.ts: embed / compare with fake decoder + fake sessions ───

EMBEDDING_DIMS = 32
EMBEDDING_TAPS = 64
LEVEL_COUNTS = [12800, 3200, 800]

SOURCE_PATCHES = [
    ("onnxRuntime = import('onnxruntime-node')", "onnxRuntime = Promise.resolve((globalThis as any).__fakeOrt)"),
    ("import('sharp').then((m) => m.default)", "Promise.resolve((globalThis as any).__fakeSharp)"),
]

FAKES_PRELUDE = """
const state = { faces: [] };
// "sharp": the toy image is already RGB; decoding hands back its pixels and
// tells the fake detector which faces this image "contains".
globalThis.__fakeSharp = (bytes) => {
  const chain = {
    rotate: () => chain, removeAlpha: () => chain, toColourspace: () => chain, raw: () => chain,
    toBuffer: async () => {
      if (bytes.fail) throw new Error('decode failed');
      state.faces = bytes.faces;
      return { data: Buffer.from(bytes.data), info: { width: bytes.width, height: bytes.height, channels: 3 } };
    },
  };
  return chain;
};
class Tensor { constructor(type, data, dims) { this.type = type; this.data = data; this.dims = dims; } }
globalThis.__fakeOrt = { Tensor };
const counts = [12800, 3200, 800];
const widths = [1, 4, 10];
const detector = {
  inputNames: ['input.1'],
  outputNames: ['s8', 's16', 's32', 'b8', 'b16', 'b32', 'k8', 'k16', 'k32'],
  run: async (feeds) => {
    const tensor = feeds['input.1'];
    if (tensor.dims.join() !== '1,3,640,640' || tensor.data.length !== 3 * 640 * 640) throw new Error('bad detector input');
    const out = {};
    detector.outputNames.forEach((name, i) => {
      out[name] = { data: new Float32Array(counts[i % 3] * widths[Math.floor(i / 3)]) };
    });
    for (const f of state.faces) {
      out[detector.outputNames[f.level]].data[f.anchor] = f.score;
      out[detector.outputNames[3 + f.level]].data.set(f.box, f.anchor * 4);
      out[detector.outputNames[6 + f.level]].data.set(f.kps, f.anchor * 10);
    }
    return out;
  },
};
const recognition = {
  inputNames: ['x'],
  outputNames: ['y'],
  run: async (feeds) => {
    const data = feeds['x'].data;
    if (feeds['x'].dims.join() !== '1,3,112,112') throw new Error('bad recognition input');
    const n = data.length;
    const out = new Float32Array(DIMS);
    for (let j = 0; j < DIMS; j += 1) {
      let s = 0;
      for (let k = 0; k < TAPS; k += 1) s += data[(j * 977 + k * 7919 + 13) % n] * ((k % 7) - 3);
      out[j] = s;
    }
    return { y: { data: out } };
  },
};
self.config = { bucket: 'b', prefix: 'p', recognitionInput: ORDER };
self.logger = { info() {}, warn() {}, error() {} };
self.models = Promise.resolve({ ort: globalThis.__fakeOrt, detector, recognition });
"""


def fakes_prelude(order: str) -> str:
    return (
        FAKES_PRELUDE.replace("DIMS", str(EMBEDDING_DIMS))
        .replace("TAPS", str(EMBEDDING_TAPS))
        .replace("ORDER", repr(order))
    )


class _Named:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeDetector:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    def get_inputs(self) -> list[_Named]:
        return [_Named("input.1")]

    def get_outputs(self) -> list[_Named]:
        return [_Named(n) for n in ("s8", "s16", "s32", "b8", "b16", "b32", "k8", "k16", "k32")]

    def run(self, output_names: list[str], feeds: dict[str, Any]) -> list[Any]:
        import numpy as np

        assert feeds["input.1"].shape == (1, 3, 640, 640)
        outputs = [np.zeros((count, width), dtype=np.float32) for width in (1, 4, 10) for count in LEVEL_COUNTS]
        for face in self.state["faces"]:
            outputs[face["level"]][face["anchor"], 0] = face["score"]
            outputs[3 + face["level"]][face["anchor"]] = face["box"]
            outputs[6 + face["level"]][face["anchor"]] = face["kps"]
        return outputs


class FakeRecognition:
    def get_inputs(self) -> list[_Named]:
        return [_Named("x")]

    def get_outputs(self) -> list[_Named]:
        return [_Named("y")]

    def run(self, output_names: list[str], feeds: dict[str, Any]) -> list[Any]:
        import numpy as np

        assert feeds["x"].shape == (1, 3, 112, 112)
        data = feeds["x"].reshape(-1).tolist()
        n = len(data)
        out = []
        for j in range(EMBEDDING_DIMS):
            s = 0.0
            for k in range(EMBEDDING_TAPS):
                s += data[(j * 977 + k * 7919 + 13) % n] * ((k % 7) - 3)
            out.append(s)
        return [np.array(out, dtype=np.float32).reshape(1, -1)]


def python_verifier(order: str, monkeypatch: pytest.MonkeyPatch) -> verifier_module.OnnxFaceVerifier:
    import logging

    state: dict[str, Any] = {"faces": []}

    def fake_decode(toy: dict[str, Any]) -> dict[str, Any]:
        if toy.get("fail"):
            raise ValueError("decode failed")
        state["faces"] = toy["faces"]
        return {"data": bytes(toy["data"]), "width": toy["width"], "height": toy["height"], "channels": 3}

    monkeypatch.setattr(verifier_module, "decode_to_rgb", fake_decode)
    verifier = verifier_module.OnnxFaceVerifier(
        {"bucket": "b", "prefix": "p", "recognitionInput": order}, store=None, logger=logging.getLogger("parity.face")
    )
    verifier.models = {"ort": None, "detector": FakeDetector(state), "recognition": FakeRecognition()}
    return verifier


def scripted_face(rng: random.Random, width: int, height: int, score: Optional[float] = None) -> dict[str, Any]:
    """One detector hit: an anchor somewhere over the letterboxed image with a
    plausibly laid-out (but noisy, possibly tilted) five-point face."""
    letterbox = scrfd.detector_input_size(width, height)
    level = rng.randrange(3)
    stride = scrfd.SCRFD_STRIDES[level]
    grid = 640 // stride
    cell_x = rng.randrange(max(1, min(grid, letterbox["width"] // stride)))
    cell_y = rng.randrange(max(1, min(grid, letterbox["height"] // stride)))
    anchor = (cell_y * grid + cell_x) * 2 + rng.randrange(2)
    size = rng.uniform(0.6, 6)  # in stride units
    tilt = rng.uniform(-0.6, 0.6)
    layout = [(-0.35, -0.3), (0.35, -0.3), (0, 0.1), (-0.3, 0.45), (0.3, 0.45)]
    kps: list[float] = []
    for lx, ly in layout:
        x = (lx * math.cos(tilt) - ly * math.sin(tilt)) * size * 2 + rng.uniform(-0.1, 0.1)
        y = (lx * math.sin(tilt) + ly * math.cos(tilt)) * size * 2 + rng.uniform(-0.1, 0.1)
        kps += [x, y]
    return {
        "level": level,
        "anchor": anchor,
        "score": rng.uniform(0.5, 1) if score is None else score,
        "box": [size * rng.uniform(0.7, 1.3) for _ in range(4)],
        "kps": kps,
    }


def toy_photo(rng: random.Random, faces: Optional[int] = None) -> dict[str, Any]:
    """`{bytes: <toy image>}`: random RGB noise plus the faces the fake detector reports for it."""
    width, height = rng.choice([(64, 48), (48, 64), (80, 60), (50, 50), (96, 40)])
    image = random_image(rng, width, height)
    count = rng.choice([1, 1, 1, 2, 3]) if faces is None else faces
    image["faces"] = [scripted_face(rng, width, height) for _ in range(count)]
    return {"bytes": image, "mediaType": "image/jpeg"}


@requires_ts
@pytest.mark.parametrize("order", ["bgr", "rgb"])
def test_onnx_face_verifier_embed_and_compare_end_to_end(order, monkeypatch):
    pytest.importorskip("numpy")
    rng = random.Random(13 if order == "bgr" else 14)
    prelude = fakes_prelude(order)
    verifier = python_verifier(order, monkeypatch)

    photos = [toy_photo(rng) for _ in range(14)]
    no_face = toy_photo(rng, faces=0)
    below_threshold = toy_photo(rng, faces=0)
    below_threshold["bytes"]["faces"] = [scripted_face(rng, 64, 48, score=0.49)]
    collapsed = toy_photo(rng, faces=0)  # all five landmarks on one point: no transform, no crop
    collapsed["bytes"]["faces"] = [{**scripted_face(rng, 64, 48), "kps": [1.5, 1.5] * 5}]
    overlapping = toy_photo(rng, faces=0)  # two hits on one anchor cell: NMS keeps the better
    first = scripted_face(rng, 80, 60)
    overlapping["bytes"]["faces"] = [first, {**first, "anchor": first["anchor"] ^ 1, "score": 0.97}]
    broken = {"bytes": {"fail": True}, "mediaType": "image/jpeg"}

    embed_cases = [[p] for p in photos + [no_face, below_threshold, collapsed, overlapping]]
    results = ts(ONNX, "proto:OnnxFaceVerifier.embed", embed_cases, prelude, source_patches=SOURCE_PATCHES)
    found = 0
    for (photo,), expected in zip(embed_cases, results):
        actual = verifier.embed(photo)
        if expected is None:
            assert actual is None
            continue
        found += 1
        assert actual is not None and len(expected) == EMBEDDING_DIMS
        assert actual.tolist() == pytest.approx(expected, abs=1e-6)
    assert found >= len(photos)  # the scripted faces really were detected, aligned and embedded
    assert results[len(photos)] is None and results[len(photos) + 1] is None and results[len(photos) + 2] is None

    compare_cases: list[list[Any]] = []
    for _ in range(30):
        compare_cases.append([rng.choice(photos), rng.choice(photos), {"sessionId": "parity"}])
    compare_cases += [
        [photos[0], photos[0]],  # the same photo: similarity 1
        [no_face, photos[1], {"sessionId": "parity"}],
        [photos[1], no_face, {}],
        [no_face, below_threshold],
        [collapsed, photos[2]],
        [photos[3], overlapping],
        [broken, photos[0], {"sessionId": "parity"}],
        [photos[0], broken],
    ]
    results = ts(ONNX, "proto:OnnxFaceVerifier.compare", compare_cases, prelude, source_patches=SOURCE_PATCHES)
    verdicts = set()
    for args, expected in zip(compare_cases, results):
        actual = verifier.compare(*args)
        if str(expected["verdict"]).startswith("ERROR:"):
            # Same branch; the name after the colon is the host language's error class.
            assert expected == {"similarity": None, "verdict": "ERROR:Error"}
            assert actual == {"similarity": None, "verdict": "ERROR:ValueError"}
            continue
        assert actual["verdict"] == expected["verdict"], (actual, expected)
        if expected["similarity"] is None:
            assert actual["similarity"] is None
        else:
            assert actual["similarity"] == pytest.approx(expected["similarity"], abs=1e-9)
        verdicts.add(expected["verdict"])
    assert {"NO_FACE_IN_REFERENCE", "NO_FACE_IN_TARGET", "NO_FACE_IN_BOTH", "STRONG_MATCH"} <= verdicts
    assert results[30] == {"similarity": 1, "verdict": "STRONG_MATCH"}
