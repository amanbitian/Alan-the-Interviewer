"""Port of test/server/unit/services/alan/Tier4FaceModels.test.ts — every case —
plus the local-only halves the TS suite cannot reach: the directory-backed
model store / configuration check, the verifier's load / compare paths driven
with fakes (model store, onnxruntime sessions), the Pillow decode, and the
numpy accelerator against the line-by-line pure-Python bodies.

The pure halves of the in-process face verifier, checked against the
Python libraries the brain's pipeline uses (scikit-image for the
similarity transform, OpenCV semantics for the warps, InsightFace's SCRFD
decode). The expected matrices below were produced by
`skimage.transform.SimilarityTransform().estimate(src, dst)`.
"""
from __future__ import annotations

import hashlib
import io
import logging
import math
import random
import subprocess
import sys
from array import array
from pathlib import Path
from typing import Any, Optional

import pytest

from buddy.services.buddy.brain.tier4.face import geometry as geometry_module
from buddy.services.buddy.brain.tier4.face import onnx_face_verifier as verifier_module
from buddy.services.buddy.brain.tier4.face.embedding import (
    ARCFACE_TEMPLATE,
    FACE_CROP_SIZE,
    cosine_similarity,
    l2_normalise,
    recognition_tensor,
)
from buddy.services.buddy.brain.tier4.face.face_verifier import ada_face_band
from buddy.services.buddy.brain.tier4.face.face_verify_config import (
    FACE_MODELS,
    FaceModelIntegrityError,
    LocalDirectoryFaceModelStore,
    assert_face_model_hash,
    face_model_object_name,
    is_face_verify_configured,
    local_face_model_store,
    sha256_hex,
)
from buddy.services.buddy.brain.tier4.face.geometry import (
    apply_affine,
    estimate_similarity_transform,
    invert_affine,
    resize_bilinear,
    warp_affine,
)
from buddy.services.buddy.brain.tier4.face.onnx_face_verifier import OnnxFaceVerifier, decode_to_rgb
from buddy.services.buddy.brain.tier4.face.scrfd import (
    SCRFD_INPUT_SIZE,
    SCRFD_NUM_ANCHORS,
    SCRFD_STRIDES,
    decode_scrfd,
    detector_input_size,
    face_area,
    nms,
    prepare_detector_input,
    select_faces,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def close_to(expected: float, precision: int = 2) -> Any:
    """jest `toBeCloseTo(expected, precision)`: |diff| < 10^-precision / 2."""
    return pytest.approx(expected, abs=0.5 * 10**-precision, rel=0)


def expect_affine_close(actual: Any, expected: list[list[float]], precision: int = 6) -> None:
    assert actual is not None
    for r in range(2):
        for c in range(3):
            assert actual[r][c] == close_to(expected[r][c], precision)


@pytest.fixture(params=["numpy", "pure"])
def backend(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Runs a test once per pixel-loop body: the numpy accelerator and the pure-Python port."""
    if request.param == "numpy":
        pytest.importorskip("numpy")
    monkeypatch.setattr(geometry_module, "USE_NUMPY", request.param == "numpy")
    return request.param


# ── similarity transform (Umeyama) ───────────────────────────────────────────


def test_similarity_matches_scikit_image_on_a_typical_face_landmark_set():
    src = [
        [120.3, 150.1],
        [180.9, 148.7],
        [150.2, 185.4],
        [128.5, 215.0],
        [176.1, 213.8],
    ]
    expect_affine_close(
        estimate_similarity_transform(src, ARCFACE_TEMPLATE),
        [
            [0.611234436, -0.012079048, -34.186852551],
            [0.012079048, 0.611234436, -41.53697994],
        ],
    )


def test_similarity_matches_scikit_image_on_a_mirrored_looking_landmark_set():
    # (no reflection is ever chosen)
    src = [
        [200, 100],
        [140, 102],
        [170, 140],
        [195, 170],
        [145, 172],
    ]
    expect_affine_close(
        estimate_similarity_transform(src, ARCFACE_TEMPLATE),
        [
            [0.133098921, 0.008834157, 32.190830868],
            [-0.008834157, 0.133098921, 55.19465432],
        ],
    )


def test_similarity_recovers_an_exact_similarity_and_maps_the_points_back():
    # rotation 30°, scale 2.5, translation
    src = [
        [318.289866, 279.794023],
        [394.824267, 323.418552],
        [331.627366, 345.345795],
        [274.499998, 371.913799],
        [337.879601, 408.040107],
    ]
    m = estimate_similarity_transform(src, ARCFACE_TEMPLATE)
    # The source points above are rounded to 6 decimals, so the fit is only
    # exact to ~1e-5.
    expect_affine_close(
        m,
        [
            [0.346410162, 0.2, -127.923048454],
            [-0.2, 0.346410162, 18.430780618],
        ],
        4,
    )
    for i, p in enumerate(src):
        x, y = apply_affine(m, p)
        assert x == close_to(ARCFACE_TEMPLATE[i][0], 4)
        assert y == close_to(ARCFACE_TEMPLATE[i][1], 4)


def test_similarity_is_null_for_a_degenerate_source_and_inverts_cleanly_otherwise():
    assert estimate_similarity_transform([[1, 1], [1, 1]], [[0, 0], [1, 1]]) is None
    m = [
        [2, 0, 10],
        [0, 2, -4],
    ]
    inv = invert_affine(m)
    x, y = apply_affine(inv, apply_affine(m, [3, 7]))
    assert x == close_to(3, 9)
    assert y == close_to(7, 9)
    assert invert_affine([[1, 2, 0], [2, 4, 0]]) is None
    # Not in the TS suite: the length guards.
    assert estimate_similarity_transform([[1, 1]], [[0, 0]]) is None
    assert estimate_similarity_transform([[1, 1], [2, 2]], [[0, 0]]) is None


# ── warpAffine / resizeBilinear (OpenCV semantics) ───────────────────────────


def gradient(width: int, height: int) -> dict[str, Any]:
    data = bytearray(width * height * 3)
    for y in range(height):
        for x in range(width):
            o = (y * width + x) * 3
            data[o] = (x * 10) & 0xFF  # a Uint8Array store wraps modulo 256
            data[o + 1] = (y * 10) & 0xFF
            data[o + 2] = 100
    return {"data": bytes(data), "width": width, "height": height, "channels": 3}


def test_identity_warp_reproduces_the_image_and_a_shift_reads_neighbours_with_a_black_border(backend):
    img = gradient(6, 5)
    same = warp_affine(img, [[1, 0, 0], [0, 1, 0]], 6, 5)
    assert list(same["data"]) == list(img["data"])

    # M shifts the source one pixel right: destination x reads source x − 1.
    shifted = warp_affine(img, [[1, 0, 1], [0, 1, 0]], 6, 5)
    assert list(shifted["data"][0:3]) == [0, 0, 0]  # border
    assert list(shifted["data"][3:6]) == [0, 0, 100]  # src (0,0)
    assert list(shifted["data"][6:9]) == [10, 0, 100]  # src (1,0)


def test_interpolates_half_pixel_positions_bilinearly_and_refuses_a_singular_matrix(backend):
    img = gradient(4, 4)
    half = warp_affine(img, [[1, 0, -0.5], [0, 1, 0]], 2, 1)
    # destination x=0 samples source x=0.5 → red channel (0 + 10) / 2.
    assert half["data"][0] == 5
    assert warp_affine(img, [[1, 1, 0], [1, 1, 0]], 2, 2) is None


def test_resizes_with_cv2_inter_linear_sampling_and_returns_the_input_untouched_at_the_same_size(backend):
    img = gradient(4, 2)
    assert resize_bilinear(img, 4, 2) is img
    down = resize_bilinear(img, 2, 1)
    assert down["width"] == 2
    assert down["height"] == 1
    # x=0 → source 0.5 → red (0 + 10) / 2; y → source 0.5 → green (0 + 10) / 2.
    assert list(down["data"][0:3]) == [5, 5, 100]
    # x=1 → source 2.5 → red (20 + 30) / 2.
    assert list(down["data"][3:6]) == [25, 5, 100]


# ── SCRFD letterbox, decode and NMS ──────────────────────────────────────────


def test_fits_the_image_inside_the_640_square_keeping_its_aspect_ratio():
    assert detector_input_size(1280, 720) == {"width": 640, "height": 360, "scale": 0.5}
    assert detector_input_size(480, 640) == {"width": 480, "height": 640, "scale": 1}
    assert detector_input_size(300, 900) == {"width": 213, "height": 640, "scale": 640 / 900}


def test_normalises_the_resized_pixels_and_pads_the_rest_like_a_black_pixel(backend):
    prepared = prepare_detector_input(gradient(1280, 720))
    data, scale = prepared["data"], prepared["scale"]
    assert scale == 0.5
    assert len(data) == 3 * SCRFD_INPUT_SIZE * SCRFD_INPUT_SIZE
    plane = SCRFD_INPUT_SIZE * SCRFD_INPUT_SIZE
    # blue channel is a constant 100 everywhere inside the image.
    assert data[2 * plane] == close_to((100 - 127.5) / 128, 6)
    # below row 360 is padding: (0 − 127.5) / 128 on every channel.
    pad = 400 * SCRFD_INPUT_SIZE + 5
    assert data[pad] == close_to(-127.5 / 128, 6)
    assert data[2 * plane + pad] == close_to(-127.5 / 128, 6)
    # Not in the TS suite: the input must be RGB.
    with pytest.raises(ValueError):
        prepare_detector_input({"data": bytes(4), "width": 1, "height": 1, "channels": 4})


def empty_outputs() -> list[Any]:
    counts = [(SCRFD_INPUT_SIZE // s) ** 2 * SCRFD_NUM_ANCHORS for s in SCRFD_STRIDES]
    return [array("f", bytes(4 * count * width)) for width in (1, 4, 10) for count in counts]


def set_values(target: Any, values: list[float], offset: int) -> None:
    """`Float32Array.prototype.set(values, offset)`."""
    for i, value in enumerate(values):
        target[offset + i] = value


def test_decodes_one_scoring_anchor_into_a_box_and_five_keypoints_in_input_pixels():
    outputs = empty_outputs()
    # stride 16 (index 1): cell (x=10, y=5) of the 40×40 grid, second anchor.
    grid_width = SCRFD_INPUT_SIZE // 16
    anchor = (5 * grid_width + 10) * SCRFD_NUM_ANCHORS + 1
    outputs[1][anchor] = 0.9
    set_values(outputs[4], [1, 2, 3, 4], anchor * 4)
    set_values(outputs[7], [0.5, 0.25, 1, 1, 1.5, 2, 0, 3, 2, 3], anchor * 10)
    c = decode_scrfd(outputs, SCRFD_INPUT_SIZE, SCRFD_INPUT_SIZE)[0]
    assert len(decode_scrfd(outputs, SCRFD_INPUT_SIZE, SCRFD_INPUT_SIZE)) == 1
    assert c["score"] == close_to(0.9, 6)
    # centre (160, 80); distances × stride.
    assert c["bbox"] == [160 - 16, 80 - 32, 160 + 48, 80 + 64]
    assert c["kps"][0] == [168, 84]
    assert c["kps"][4] == [192, 128]
    with pytest.raises(ValueError):
        decode_scrfd(outputs[0:8], 640, 640)
    # Not in the TS suite: a wrong anchor count is refused too.
    with pytest.raises(ValueError):
        decode_scrfd(outputs, 320, 320)


def box(x1: float, y1: float, x2: float, y2: float, score: float) -> dict[str, Any]:
    return {
        "bbox": [x1, y1, x2, y2],
        "score": score,
        "kps": [
            [x1, y1],
            [x2, y1],
            [x1, y2],
            [x2, y2],
            [x1, y1],
        ],
    }


def test_suppresses_overlapping_boxes_keeps_the_best_score_first_and_maps_back_through_the_scale():
    ordered = [
        box(0, 0, 100, 100, 0.95),
        box(5, 5, 105, 105, 0.9),  # overlaps the first → dropped
        box(300, 300, 400, 400, 0.8),
    ]
    assert nms(ordered) == [0, 2]

    faces = select_faces([box(300, 300, 400, 400, 0.8), box(0, 0, 100, 100, 0.95)], 0.5)
    assert [f["score"] for f in faces] == [0.95, 0.8]
    assert faces[0]["bbox"] == [0, 0, 200, 200]
    assert faces[1]["kps"][3] == [800, 800]


def test_select_faces_orders_equal_scores_by_index_and_measures_face_area():
    # Not in the TS suite: the comparator's `|| p.i - q.i` tie-break.
    faces = select_faces([box(0, 0, 10, 10, 0.7), box(100, 100, 130, 120, 0.7), box(300, 300, 310, 310, 0.9)], 1)
    assert [f["bbox"][0] for f in faces] == [300, 0, 100]
    assert face_area(faces[2]) == 30 * 20


# ── recognition input and configuration ──────────────────────────────────────


def test_builds_the_chw_tensor_in_the_requested_channel_order_with_adaface_normalisation():
    crop = {
        # `new Uint8Array([255, 0, 127.5, 0, 255, 0])` — the store truncates 127.5 to 127.
        "data": bytes([255, 0, 127, 0, 255, 0]),
        "width": 2,
        "height": 1,
        "channels": 3,
    }
    bgr = recognition_tensor(crop, "bgr")
    # planes: B, G, R; pixel 0 = (R 255, G 0, B 127) → B first.
    assert bgr[0] == close_to((127 - 127.5) / 127.5, 6)
    assert bgr[2] == close_to(-1, 6)  # G of pixel 0
    assert bgr[4] == close_to(1, 6)  # R of pixel 0
    rgb = recognition_tensor(crop, "rgb")
    assert rgb[0] == close_to(1, 6)
    assert rgb[3] == close_to(1, 6)  # G of pixel 1


def test_l2_normalises_and_bands_the_cosine_similarity_like_the_reference():
    unit = l2_normalise(array("f", [3, 4]))
    assert unit[0] == close_to(0.6, 6)
    assert unit[1] == close_to(0.8, 6)
    assert list(l2_normalise(array("f", [0, 0]))) == [0, 0]
    assert ada_face_band(0.51) == "STRONG_MATCH"
    assert ada_face_band(0.3) == "LIKELY_MATCH"
    assert ada_face_band(0.25) == "AMBIGUOUS"
    assert ada_face_band(0.1) == "LIKELY_DIFFERENT"
    # Not in the TS suite: the band edges and the dot product.
    assert ada_face_band(0.5) == "STRONG_MATCH"
    assert ada_face_band(0.2) == "AMBIGUOUS"
    assert ada_face_band(float("nan")) == "LIKELY_DIFFERENT"
    assert cosine_similarity(unit, unit) == close_to(1, 6)
    assert cosine_similarity(array("f", [1, 0]), array("f", [0, 1])) == 0


def write_models(directory: Path, prefix: str = "") -> None:
    target = directory / prefix if prefix else directory
    target.mkdir(parents=True, exist_ok=True)
    for spec in FACE_MODELS.values():
        (target / spec["file"]).write_bytes(b"model")


def test_is_configured_by_the_bucket_and_names_the_model_objects_under_the_prefix(tmp_path):
    base = {"prefix": "buddy/models/face", "recognitionInput": "bgr"}
    assert is_face_verify_configured({**base, "bucket": ""}) is False
    assert is_face_verify_configured({**base, "bucket": "  "}) is False
    # LOCAL: the "bucket" is a directory, configured once it holds both model files.
    bucket = tmp_path / "vetting-engine-non-prod"
    config = {**base, "bucket": str(bucket)}
    assert is_face_verify_configured(config) is False  # no such directory
    bucket.mkdir()
    assert is_face_verify_configured(config) is False  # directory without the models
    write_models(bucket, "buddy/models/face")
    assert is_face_verify_configured(config) is True
    (bucket / "buddy/models/face" / FACE_MODELS["recognition"]["file"]).unlink()
    assert is_face_verify_configured(config) is False  # one of the two missing
    assert face_model_object_name(config, "detector") == "buddy/models/face/det_10g.onnx"
    assert (
        face_model_object_name({**config, "prefix": "/buddy/models/face/"}, "recognition")
        == "buddy/models/face/adaface_ir_101.onnx"
    )
    assert face_model_object_name({**config, "prefix": ""}, "recognition") == FACE_MODELS["recognition"]["file"]


def test_refuses_model_bytes_that_do_not_match_the_pinned_sha256():
    assert sha256_hex(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    data = b"not a model"
    with pytest.raises(FaceModelIntegrityError):
        assert_face_model_hash("detector", data)
    with pytest.raises(FaceModelIntegrityError, match=FACE_MODELS["recognition"]["sha256"]):
        assert_face_model_hash("recognition", data)


def test_the_pins_are_the_upstream_ones():
    assert FACE_MODELS == {
        "detector": {
            "file": "det_10g.onnx",
            "sha256": "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91",
        },
        "recognition": {
            "file": "adaface_ir_101.onnx",
            "sha256": "f2eb07d03de0af560a82e1214df799fec5e09375d43521e2868f9dc387e5a43e",
        },
    }


# ── local model store + settings (no TS twin) ────────────────────────────────


def test_local_directory_store_reads_files_and_refuses_paths_outside_the_directory(tmp_path):
    models = tmp_path / "models"
    write_models(models)
    (tmp_path / "secret.txt").write_text("nope")
    store = LocalDirectoryFaceModelStore(models)
    assert store.fetch("det_10g.onnx") == b"model"
    with pytest.raises(FileNotFoundError):
        store.fetch("missing.onnx")
    with pytest.raises(ValueError):
        store.fetch("../secret.txt")
    config = {"bucket": f"  {models}  ", "prefix": "", "recognitionInput": "bgr"}
    assert is_face_verify_configured(config) is True
    assert local_face_model_store(config).fetch("adaface_ir_101.onnx") == b"model"


def test_settings_default_to_the_data_directory_and_follow_the_environment(tmp_path, monkeypatch):
    from buddy.config import Properties

    for name in (
        "BUDDY_FACE_MODELS_DIR",
        "BUDDY_FACE_RECOGNITION_INPUT",
        "BUDDY_REALITY_DEFENDER_API_KEY",
        "BUDDY_REALITY_DEFENDER_ENABLED",
        "BUDDY_REALITY_DEFENDER_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BUDDY_DATA_DIR", str(tmp_path))
    props = Properties()
    assert props.face_verify.models_dir == tmp_path / "models" / "face"
    assert props.face_verify.as_dict() == {
        "bucket": str(tmp_path / "models" / "face"),
        "prefix": "",
        "recognitionInput": "bgr",
    }
    # Asking for the settings never creates the directory: absent = not configured.
    assert not (tmp_path / "models").exists()
    assert is_face_verify_configured(props.face_verify.as_dict()) is False
    assert props.reality_defender.as_dict() == {
        "apiKey": None,
        "enabled": True,
        "baseUrl": "https://api.prd.realitydefender.xyz",
    }

    monkeypatch.setenv("BUDDY_FACE_MODELS_DIR", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("BUDDY_FACE_RECOGNITION_INPUT", "rgb")
    monkeypatch.setenv("BUDDY_REALITY_DEFENDER_API_KEY", "rd-test-key")
    monkeypatch.setenv("BUDDY_REALITY_DEFENDER_ENABLED", "false")
    monkeypatch.setenv("BUDDY_REALITY_DEFENDER_BASE_URL", "https://rd.example.test")
    props = Properties()
    write_models(tmp_path / "elsewhere")
    assert props.face_verify.as_dict() == {
        "bucket": str(tmp_path / "elsewhere"),
        "prefix": "",
        "recognitionInput": "rgb",
    }
    assert is_face_verify_configured(props.face_verify.as_dict()) is True
    assert props.reality_defender.as_dict() == {
        "apiKey": "rd-test-key",
        "enabled": False,
        "baseUrl": "https://rd.example.test",
    }
    # As upstream: anything but `rgb` is bgr, anything but the literal `false` is enabled.
    monkeypatch.setenv("BUDDY_FACE_RECOGNITION_INPUT", "RGB")
    monkeypatch.setenv("BUDDY_REALITY_DEFENDER_ENABLED", "0")
    props = Properties()
    assert props.face_verify.recognition_input == "bgr"
    assert props.reality_defender.enabled is True


# ── numpy accelerator ≡ pure-Python port ─────────────────────────────────────


def random_image(rng: random.Random, width: int, height: int, channels: int = 3) -> dict[str, Any]:
    return {
        "data": bytes(rng.randrange(256) for _ in range(width * height * channels)),
        "width": width,
        "height": height,
        "channels": channels,
    }


def test_numpy_and_pure_python_pixel_loops_are_byte_identical(monkeypatch):
    pytest.importorskip("numpy")
    rng = random.Random(20261127)

    def both(fn: Any) -> tuple[Any, Any]:
        monkeypatch.setattr(geometry_module, "USE_NUMPY", True)
        fast = fn()
        monkeypatch.setattr(geometry_module, "USE_NUMPY", False)
        return fast, fn()

    for _ in range(25):
        img = random_image(rng, rng.randint(1, 40), rng.randint(1, 40), rng.choice([1, 3, 4]))
        out_w, out_h = rng.randint(1, 48), rng.randint(1, 48)
        fast, pure = both(lambda: resize_bilinear(img, out_w, out_h))
        assert fast == pure
        angle = rng.uniform(-3.2, 3.2)
        scale = rng.uniform(0.2, 3)
        m = [
            [scale * math.cos(angle), -scale * math.sin(angle), rng.uniform(-30, 30)],
            [scale * math.sin(angle), scale * math.cos(angle), rng.uniform(-30, 30)],
        ]
        fast, pure = both(lambda: warp_affine(img, m, out_w, out_h))
        assert fast == pure
    for width, height in [(97, 61), (33, 80), (64, 64), (1, 50), (50, 1), (700, 3)]:
        img = random_image(rng, width, height)
        fast, pure = both(lambda: prepare_detector_input(img, 64))
        assert fast["scale"] == pure["scale"]
        assert fast["data"].tobytes() == pure["data"].tobytes()
    # Non-finite sample positions read the black border in both bodies.
    img = random_image(rng, 5, 4)
    fast, pure = both(lambda: warp_affine(img, [[1e-5, 0, 1e305], [0, 1e-5, 0]], 3, 3))  # sx = −Infinity
    assert fast == pure
    assert fast["data"] == bytes(27)
    # A degenerate letterbox (zero-width resize) is all padding, as in JS.
    fast, pure = both(lambda: resize_bilinear(img, 0, 7))
    assert fast == pure == {"data": b"", "width": 0, "height": 7, "channels": 3}


# ── Pillow decode (no TS twin: upstream uses sharp) ──────────────────────────


def png_bytes(image: Any, **save_args: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=save_args.pop("format", "PNG"), **save_args)
    return buffer.getvalue()


def test_decode_to_rgb_applies_exif_orientation_drops_alpha_and_expands_grey():
    pil = pytest.importorskip("PIL.Image")

    rgb = pil.new("RGB", (3, 2))
    rgb.putdata([(10, 20, 30), (40, 50, 60), (70, 80, 90), (1, 2, 3), (4, 5, 6), (7, 8, 9)])
    decoded = decode_to_rgb(png_bytes(rgb))
    assert (decoded["width"], decoded["height"], decoded["channels"]) == (3, 2, 3)
    assert list(decoded["data"][0:6]) == [10, 20, 30, 40, 50, 60]

    # Alpha is dropped, not composited.
    rgba = pil.new("RGBA", (1, 1), (200, 100, 50, 0))
    assert list(decode_to_rgb(png_bytes(rgba))["data"]) == [200, 100, 50]

    # Grey expands to three equal channels.
    grey = pil.new("L", (2, 1))
    grey.putdata([7, 250])
    assert list(decode_to_rgb(png_bytes(grey))["data"]) == [7, 7, 7, 250, 250, 250]

    # EXIF orientation 6 ("rotate 90° clockwise to display"): 3×2 stored → 2×3 shown.
    exif = pil.Exif()
    exif[0x0112] = 6
    rotated = decode_to_rgb(png_bytes(rgb, exif=exif))
    assert (rotated["width"], rotated["height"]) == (2, 3)
    assert list(rotated["data"][0:6]) == [1, 2, 3, 10, 20, 30]

    with pytest.raises(Exception):  # noqa: B017, PT011 — Pillow's UnidentifiedImageError
        decode_to_rgb(b"not an image")


def test_decode_to_rgb_converts_an_embedded_icc_profile_and_ignores_an_unusable_one():
    pil = pytest.importorskip("PIL.Image")
    image_cms = pytest.importorskip("PIL.ImageCms")

    rng = random.Random(11)
    image = pil.new("RGB", (8, 8))
    image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(64)])
    untagged = decode_to_rgb(png_bytes(image))["data"]
    # sRGB → sRGB is the identity; the point is that the transform runs and keeps the pixels.
    srgb = image_cms.ImageCmsProfile(image_cms.createProfile("sRGB")).tobytes()
    assert decode_to_rgb(png_bytes(image, icc_profile=srgb))["data"] == untagged
    assert decode_to_rgb(png_bytes(image.convert("RGBA"), icc_profile=srgb))["data"] == untagged
    # As sharp only warns on a profile it cannot use, the decode carries on without it.
    assert decode_to_rgb(png_bytes(image, icc_profile=b"not a profile"))["data"] == untagged


def test_decode_to_rgb_reads_a_truncated_file_as_far_as_it_goes():
    pil = pytest.importorskip("PIL.Image")
    from PIL import ImageFile

    rng = random.Random(7)
    image = pil.new("RGB", (64, 64))
    image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(64 * 64)])
    data = png_bytes(image, format="JPEG", quality=95)
    decoded = decode_to_rgb(data[: len(data) * 2 // 3])
    assert (decoded["width"], decoded["height"]) == (64, 64)
    assert len(decoded["data"]) == 64 * 64 * 3
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False  # the process-wide switch is restored


# ── OnnxFaceVerifier with fakes (model store + onnxruntime sessions) ─────────

DETECTOR_BYTES = b"fake detector model"
RECOGNITION_BYTES = b"fake recognition model"


class FakeStore:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects
        self.fetched: list[str] = []

    def fetch(self, object_name: str) -> bytes:
        self.fetched.append(object_name)
        if object_name not in self.objects:
            raise FileNotFoundError(object_name)
        return self.objects[object_name]


class _Named:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeSession:
    """Stands in for `onnxruntime.InferenceSession`. The detector "finds" one
    face per bright image (none in a dark one); the recognition model's
    embedding is a fixed projection of its input tensor."""

    def __init__(self, model: bytes, sess_options: Any = None, providers: Any = None) -> None:
        self.model = bytes(model)
        self.sess_options = sess_options
        self.providers = providers
        self.runs = 0
        self.faces: Optional[list[dict[str, Any]]] = None  # overrides the brightness rule

    def get_inputs(self) -> list[_Named]:
        return [_Named("input.1")]

    def get_outputs(self) -> list[_Named]:
        if self.model == RECOGNITION_BYTES:
            return [_Named("embedding")]
        return [_Named(f"out{i}") for i in range(9)]

    def run(self, output_names: list[str], feeds: dict[str, Any]) -> list[Any]:
        import numpy as np

        self.runs += 1
        assert list(feeds) == ["input.1"]
        tensor = feeds["input.1"]
        assert tensor.dtype == np.float32
        if self.model == RECOGNITION_BYTES:
            assert output_names == ["embedding"]
            assert tensor.shape == (1, 3, FACE_CROP_SIZE, FACE_CROP_SIZE)
            # Mean of each 16-row band of each channel: 21 numbers that follow the crop.
            return [tensor.reshape(3, 7, 16 * FACE_CROP_SIZE).mean(axis=2).reshape(1, -1).astype(np.float32)]
        assert output_names == [f"out{i}" for i in range(9)]
        assert tensor.shape == (1, 3, SCRFD_INPUT_SIZE, SCRFD_INPUT_SIZE)
        counts = [(SCRFD_INPUT_SIZE // s) ** 2 * SCRFD_NUM_ANCHORS for s in SCRFD_STRIDES]
        outputs = [np.zeros((count, width), dtype=np.float32) for width in (1, 4, 10) for count in counts]
        faces = self.faces
        if faces is None:
            # A face in the middle of any image that is not (nearly) black.
            faces = [{"anchor": (20 * 40 + 20) * 2, "score": 0.9, "size": 6}] if float(tensor[0, :, :64, :64].mean()) > -0.9 else []
        for face in faces:
            anchor, size = face["anchor"], face["size"]
            outputs[1][anchor, 0] = face["score"]
            outputs[4][anchor] = [size, size, size, size]
            # Eyes above, nose in the middle, mouth corners below — in stride units.
            half = size / 2
            outputs[7][anchor] = [-half, -half, half, -half, 0, 0, -half, half, half, half]
        return outputs


class FakeOrt:
    class SessionOptions:
        log_severity_level = 0

    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []

    def InferenceSession(self, model: bytes, sess_options: Any = None, providers: Any = None) -> FakeSession:  # noqa: N802
        session = FakeSession(model, sess_options, providers)
        self.sessions.append(session)
        return session


CONFIG = {"bucket": "/models", "prefix": "buddy/models/face", "recognitionInput": "bgr"}
OBJECTS = {
    "buddy/models/face/det_10g.onnx": DETECTOR_BYTES,
    "buddy/models/face/adaface_ir_101.onnx": RECOGNITION_BYTES,
}


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    pytest.importorskip("numpy")
    pytest.importorskip("PIL.Image")
    monkeypatch.setitem(
        FACE_MODELS, "detector", {"file": "det_10g.onnx", "sha256": hashlib.sha256(DETECTOR_BYTES).hexdigest()}
    )
    monkeypatch.setitem(
        FACE_MODELS,
        "recognition",
        {"file": "adaface_ir_101.onnx", "sha256": hashlib.sha256(RECOGNITION_BYTES).hexdigest()},
    )
    ort = FakeOrt()
    monkeypatch.setattr(verifier_module, "_load_onnx_runtime", lambda: ort)
    store = FakeStore(dict(OBJECTS))
    logger = logging.getLogger("test.tier4.face")
    return {"ort": ort, "store": store, "verifier": OnnxFaceVerifier(CONFIG, store, logger), "logger": logger}


def photo(seed: Optional[int], size: tuple[int, int] = (320, 240)) -> dict[str, Any]:
    """A PNG "photo": random texture for a seed, black (no face) for None."""
    from PIL import Image

    image = Image.new("RGB", size)
    if seed is not None:
        rng = random.Random(seed)
        # A coarse random texture, so the bilinear resize / warp keep it distinctive.
        small = Image.new("RGB", (8, 6))
        small.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(48)])
        image = small.resize(size, Image.NEAREST)
    return {"bytes": png_bytes(image), "mediaType": "image/png"}


def test_compare_loads_the_models_once_and_bands_the_cosine_similarity(fakes, caplog):
    verifier, store, ort = fakes["verifier"], fakes["store"], fakes["ort"]
    assert store.fetched == []  # nothing is read until the first comparison
    with caplog.at_level(logging.INFO, logger="test.tier4.face"):
        same = verifier.compare(photo(1), photo(1), {"sessionId": "s-1"})
    assert same == {"similarity": 1.0, "verdict": "STRONG_MATCH"}
    assert "[tier4/face] models loaded" in caplog.text
    assert store.fetched == ["buddy/models/face/det_10g.onnx", "buddy/models/face/adaface_ir_101.onnx"]
    assert [s.model for s in ort.sessions] == [DETECTOR_BYTES, RECOGNITION_BYTES]
    assert [s.providers for s in ort.sessions] == [["CPUExecutionProvider"]] * 2
    assert ort.sessions[0].sess_options.log_severity_level == 3

    other = verifier.compare(photo(1), photo(2))
    assert other["similarity"] is not None and -1 <= other["similarity"] < 1
    assert other["similarity"] == round(other["similarity"], 3)
    assert other["verdict"] == ada_face_band(other["similarity"])
    # Still one load: two fetches, two sessions, for the life of the process.
    assert len(store.fetched) == 2
    assert len(ort.sessions) == 2
    assert [s.runs for s in ort.sessions] == [4, 4]


def test_compare_reports_a_missing_face_in_the_references_vocabulary(fakes):
    verifier = fakes["verifier"]
    assert verifier.compare(photo(None), photo(1)) == {"similarity": None, "verdict": "NO_FACE_IN_REFERENCE"}
    assert verifier.compare(photo(1), photo(None)) == {"similarity": None, "verdict": "NO_FACE_IN_TARGET"}
    assert verifier.compare(photo(None), photo(None)) == {"similarity": None, "verdict": "NO_FACE_IN_BOTH"}


def test_the_largest_face_wins_and_the_first_wins_a_tie(fakes):
    verifier = fakes["verifier"]
    verifier.compare(photo(1), photo(1))
    detector = fakes["ort"].sessions[0]
    rgb = decode_to_rgb(photo(1)["bytes"])
    small = {"anchor": (8 * 40 + 8) * 2, "score": 0.99, "size": 2}
    big = {"anchor": (28 * 40 + 28) * 2, "score": 0.6, "size": 5}
    detector.faces = [small, big]
    face = verifier_module._detect_largest_face(detector, rgb)
    # 640 → 320 px image: anchor (448, 448) ± 5·16, mapped back through scale 2.
    assert face["bbox"] == [(448 - 80) / 2, (448 - 80) / 2, (448 + 80) / 2, (448 + 80) / 2]
    assert face["score"] == close_to(0.6, 6)
    twin = {"anchor": (8 * 40 + 28) * 2, "score": 0.5, "size": 5}
    detector.faces = [twin, big]
    assert verifier_module._detect_largest_face(detector, rgb)["score"] == close_to(0.6, 6)
    detector.faces = []
    assert verifier_module._detect_largest_face(detector, rgb) is None


def test_the_recognition_input_order_reaches_the_model(fakes):
    bgr = fakes["verifier"].embed(photo(3))
    rgb_verifier = OnnxFaceVerifier({**CONFIG, "recognitionInput": "rgb"}, fakes["store"], fakes["logger"])
    rgb = rgb_verifier.embed(photo(3))
    # The fake embedding is per-channel band means: swapping the order swaps the R and B thirds.
    assert list(bgr[0:7]) == pytest.approx(list(rgb[14:21]))
    assert list(bgr[7:14]) == pytest.approx(list(rgb[7:14]))
    assert list(bgr) != pytest.approx(list(rgb))
    assert sum(x * x for x in bgr) == pytest.approx(1, abs=1e-5)  # L2-normalised


def test_a_model_that_fails_its_pin_is_rejected_and_the_load_is_retried(fakes, caplog):
    verifier, store, ort = fakes["verifier"], fakes["store"], fakes["ort"]
    store.objects["buddy/models/face/adaface_ir_101.onnx"] = b"tampered"
    with caplog.at_level(logging.WARNING, logger="test.tier4.face"):
        result = verifier.compare(photo(1), photo(1), {"sessionId": "s-2"})
    assert result == {"similarity": None, "verdict": "ERROR:FaceModelIntegrityError"}
    assert "[tier4/face] model rejected: bytes do not match the pinned sha256" in caplog.text
    assert "s-2" in caplog.text
    assert ort.sessions == []  # nothing unverified reaches the runtime
    assert verifier.models is None

    # The right bytes arrive after boot: the next comparison loads them, no restart.
    store.objects["buddy/models/face/adaface_ir_101.onnx"] = RECOGNITION_BYTES
    assert verifier.compare(photo(1), photo(1))["verdict"] == "STRONG_MATCH"
    assert len(store.fetched) == 4


def test_missing_model_objects_fall_back_per_comparison_and_are_retried(fakes, caplog):
    verifier, store = fakes["verifier"], fakes["store"]
    del store.objects["buddy/models/face/det_10g.onnx"]
    with caplog.at_level(logging.WARNING, logger="test.tier4.face"):
        result = verifier.compare(photo(1), photo(1), {"sessionId": "s-3"})
    assert result == {"similarity": None, "verdict": "ERROR:FileNotFoundError"}
    assert "[tier4/face] models unavailable; this comparison falls back to GPT-only" in caplog.text
    assert store.fetched == ["buddy/models/face/det_10g.onnx"]
    assert verifier.compare(photo(1), photo(1))["verdict"] == "ERROR:FileNotFoundError"
    assert len(store.fetched) == 2  # asked again
    store.objects["buddy/models/face/det_10g.onnx"] = DETECTOR_BYTES
    assert verifier.compare(photo(1), photo(1))["verdict"] == "STRONG_MATCH"


def test_without_the_optional_packages_the_comparison_is_a_verifier_failure(fakes, monkeypatch, caplog):
    def missing() -> Any:
        raise ModuleNotFoundError("No module named 'onnxruntime'")

    monkeypatch.setattr(verifier_module, "_load_onnx_runtime", missing)
    with caplog.at_level(logging.WARNING, logger="test.tier4.face"):
        result = fakes["verifier"].compare(photo(1), photo(1))
    assert result == {"similarity": None, "verdict": "ERROR:ModuleNotFoundError"}
    assert "[tier4/face] models unavailable" in caplog.text
    assert fakes["store"].fetched == []


def test_an_undecodable_image_is_a_comparison_failure_not_a_model_failure(fakes, caplog):
    verifier = fakes["verifier"]
    verifier.compare(photo(1), photo(1))
    with caplog.at_level(logging.WARNING, logger="test.tier4.face"):
        result = verifier.compare({"bytes": b"not an image", "mediaType": "image/jpeg"}, photo(1), {"sessionId": "s-4"})
    assert result == {"similarity": None, "verdict": "ERROR:UnidentifiedImageError"}
    assert "[tier4/face] comparison failed" in caplog.text
    assert "models unavailable" not in caplog.text
    assert verifier.models is not None


def test_compare_accepts_an_image_object_with_a_bytes_attribute(fakes):
    class Downloaded:
        def __init__(self, image: dict[str, Any]) -> None:
            self.bytes = image["bytes"]
            self.mediaType = image["mediaType"]

    assert fakes["verifier"].compare(Downloaded(photo(5)), Downloaded(photo(5)))["similarity"] == 1.0


def test_the_face_modules_import_and_degrade_without_the_optional_packages():
    """`onnxruntime`, `numpy` and `Pillow` blocked: everything still imports, the
    pure helpers still run, and a comparison is `ERROR:<name>` — not a crash."""
    script = """
import sys
for name in ("onnxruntime", "numpy", "PIL"):
    sys.modules[name] = None
import logging
import buddy.config
from buddy.services.buddy.brain.tier4 import audio_pipeline, reality_defender_client
from buddy.services.buddy.brain.tier4.face import embedding, face_verifier, face_verify_config, geometry, scrfd
from buddy.services.buddy.brain.tier4.face.onnx_face_verifier import OnnxFaceVerifier

image = {"data": bytes(range(48)), "width": 4, "height": 4, "channels": 3}
assert geometry.resize_bilinear(image, 2, 2)["data"] == bytes([8, 9, 10, 14, 15, 16, 32, 33, 34, 38, 39, 40])
assert len(scrfd.prepare_detector_input(image, 8)["data"]) == 3 * 8 * 8


class Store:
    def fetch(self, name):
        raise AssertionError("the runtime is imported before any model is fetched")


verifier = OnnxFaceVerifier({"bucket": "b", "prefix": "", "recognitionInput": "bgr"}, Store(), logging.getLogger("x"))
print(verifier.compare({"bytes": b"a"}, {"bytes": b"b"}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script], cwd=BACKEND_ROOT, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "{'similarity': None, 'verdict': 'ERROR:ModuleNotFoundError'}"


# ── a REAL onnxruntime session through the verifier ──────────────────────────


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _message(field: int, payload: bytes) -> bytes:
    return _varint((field << 3) | 2) + _varint(len(payload)) + payload


def _integer(field: int, value: int) -> bytes:
    return _varint(field << 3) + _varint(value)


def identity_onnx_model(dims: list[int]) -> bytes:
    """A one-node ONNX model (`y = Identity(x)`, float32, fixed shape), encoded by
    hand so the test needs no `onnx` package: ModelProto{ir_version, opset 13,
    graph{node, input x, output y}}."""

    def value_info(name: str) -> bytes:
        shape = b"".join(_message(1, _integer(1, d)) for d in dims)
        tensor_type = _integer(1, 1) + _message(2, shape)  # elem_type FLOAT
        return _message(1, name.encode()) + _message(2, _message(1, tensor_type))

    node = _message(1, b"x") + _message(2, b"y") + _message(4, b"Identity")
    graph = _message(1, node) + _message(2, b"g") + _message(11, value_info("x")) + _message(12, value_info("y"))
    return _integer(1, 8) + _message(8, _integer(2, 13)) + _message(7, graph)


def test_the_verifier_drives_a_real_onnxruntime_session(monkeypatch):
    """The fakes above cannot tell whether the onnxruntime API is used
    correctly (model from bytes, session options, providers, input / output
    names, a float32 array built over the `array('f')` tensor). Here the
    recognition model is a real session — an Identity model, so the embedding
    is the L2-normalised input tensor — and only the detector stays fake."""
    real_ort = pytest.importorskip("onnxruntime")
    pytest.importorskip("PIL.Image")
    recognition_model = identity_onnx_model([1, 3, FACE_CROP_SIZE, FACE_CROP_SIZE])
    monkeypatch.setitem(
        FACE_MODELS, "detector", {"file": "det_10g.onnx", "sha256": hashlib.sha256(DETECTOR_BYTES).hexdigest()}
    )
    monkeypatch.setitem(
        FACE_MODELS,
        "recognition",
        {"file": "adaface_ir_101.onnx", "sha256": hashlib.sha256(recognition_model).hexdigest()},
    )

    class MixedOrt:
        SessionOptions = real_ort.SessionOptions

        @staticmethod
        def InferenceSession(model: bytes, sess_options: Any = None, providers: Any = None) -> Any:  # noqa: N802
            if model == DETECTOR_BYTES:
                return FakeSession(model, sess_options, providers)
            return real_ort.InferenceSession(model, sess_options=sess_options, providers=providers)

    monkeypatch.setattr(verifier_module, "_load_onnx_runtime", lambda: MixedOrt)
    store = FakeStore(
        {"buddy/models/face/det_10g.onnx": DETECTOR_BYTES, "buddy/models/face/adaface_ir_101.onnx": recognition_model}
    )
    verifier = OnnxFaceVerifier(CONFIG, store, logging.getLogger("test.tier4.face"))
    assert verifier.compare(photo(1), photo(1)) == {"similarity": 1.0, "verdict": "STRONG_MATCH"}
    assert type(verifier.models["recognition"]).__module__.startswith("onnxruntime")

    # The embedding is exactly the pipeline's own tensor, normalised.
    rgb = decode_to_rgb(photo(1)["bytes"])
    face = verifier_module._detect_largest_face(verifier.models["detector"], rgb)
    crop = warp_affine(rgb, estimate_similarity_transform(face["kps"], ARCFACE_TEMPLATE), FACE_CROP_SIZE, FACE_CROP_SIZE)
    assert verifier.embed(photo(1)) == l2_normalise(recognition_tensor(crop, "bgr"))
    different = verifier.compare(photo(1), photo(2))
    assert different["verdict"] == ada_face_band(different["similarity"])
    assert different["similarity"] < 1
