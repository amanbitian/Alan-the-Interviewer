"""Port of server/services/alan/brain/tier4/face/OnnxFaceVerifier.ts.

The brain's AdaFace face comparison (`pipelines/identity/run.py`:
`_align`, `_embed`, `_adaface_compare`) run in this process through
onnxruntime, on the same two models their Python stack loads:

  1. InsightFace SCRFD-10G (`det_10g.onnx`, the `buffalo_l` detector) —
     the face and its five landmarks; the largest face wins, as in the
     reference (`scrfd.py`);
  2. ArcFace alignment — similarity transform of the landmarks onto the
     112×112 template, bilinear warp (`geometry.py`, `embedding.py`);
  3. AdaFace IR-101 WebFace12M (`adaface_ir_101.onnx`) — the 512-d
     embedding, L2-normalised; cosine similarity = dot product.

The models are read from the store (`FaceModelStore` — locally a directory)
straight into memory on the first comparison a process makes, verified
against their pinned sha256 (`face_verify_config.py`) and handed to the
runtime as bytes. One load per process (`Tier4Runner` is a singleton),
~0.85 GB resident once loaded (~1.1 GB peak during the first load), ~0.3 s
per image on CPU. `compare` never throws for a per-image or per-load
problem: it answers in the reference's own vocabulary (`NO_FACE_IN_*`,
`ERROR:<Type>`) and `identity_pipeline` lets GPT decide.

Local port: upstream's `onnxruntime-node` + `sharp` are `onnxruntime` +
`numpy` + `Pillow` here (the optional `face` extra in pyproject.toml). They
are imported on first use, so a process that never verifies a face — or an
install without the extra — never loads them; without them every comparison
takes the "verifier failed" path (`ERROR:ModuleNotFoundError`, no similarity)
and is retried on the next one.
"""
from __future__ import annotations

import io
import threading
import time
from collections.abc import Mapping
from typing import Any, Optional

from buddy.services.buddy.brain.scoring.m5_aggregator import js_round
from buddy.services.buddy.brain.tier4.face.embedding import (
    ARCFACE_TEMPLATE,
    FACE_CROP_SIZE,
    cosine_similarity,
    float32_array,
    l2_normalise,
    recognition_tensor,
)
from buddy.services.buddy.brain.tier4.face.face_verifier import (
    AdaFaceComparison,
    FaceCompareContext,
    ada_face_band,
)
from buddy.services.buddy.brain.tier4.face.face_verify_config import (
    FaceModelIntegrityError,
    FaceModelStore,
    FaceVerifyConfig,
    assert_face_model_hash,
    face_model_object_name,
)
from buddy.services.buddy.brain.tier4.face.geometry import RawImage, estimate_similarity_transform, warp_affine
from buddy.services.buddy.brain.tier4.face.scrfd import (
    SCRFD_INPUT_SIZE,
    DetectedFace,
    decode_scrfd,
    face_area,
    prepare_detector_input,
    select_faces,
)

# `onnxruntime`, `numpy` and `Pillow` are heavy optional packages, imported on
# first use so a process that never verifies a face (or the test-suite on an
# install without the `face` extra) never loads them.


def _load_onnx_runtime() -> Any:
    import onnxruntime  # noqa: PLC0415

    return onnxruntime


def _load_numpy() -> Any:
    import numpy  # noqa: PLC0415

    return numpy


def _now_ms() -> int:
    return int(time.time() * 1000)


def _image_bytes(image: Any) -> bytes:
    """`image.bytes` of a `DownloadedImage` (a `{"bytes", "mediaType"}` dict; an object with `.bytes` works too)."""
    return image["bytes"] if isinstance(image, Mapping) else image.bytes


class OnnxFaceVerifier:
    """`config`: a `FaceVerifyConfig` dict (`bucket`, `prefix`, `recognitionInput`);
    `store`: a `FaceModelStore`; `logger`: a `logging.Logger`-like (`info`,
    `warning`, `error`)."""

    def __init__(self, config: FaceVerifyConfig, store: FaceModelStore, logger: Any) -> None:
        self.config = config
        self.store = store
        self.logger = logger
        # `{"ort", "detector", "recognition"}` once loaded.
        self.models: Optional[dict[str, Any]] = None
        # The TS memoises the load promise so concurrent first comparisons
        # share one load; a lock gives the same once-per-process guarantee.
        self._load_lock = threading.Lock()

    def _load(self) -> dict[str, Any]:
        """Loads everything once per process; a failed load is retried on the next call."""
        with self._load_lock:
            if self.models is None:
                self.models = self._load_models()
            return self.models

    def _load_models(self) -> dict[str, Any]:
        started_at = _now_ms()
        ort = _load_onnx_runtime()
        detector_bytes = self._fetch_model("detector")
        recognition_bytes = self._fetch_model("recognition")
        fetched_at = _now_ms()
        # `{executionProviders: ['cpu'], logSeverityLevel: 3}`
        options = ort.SessionOptions()
        options.log_severity_level = 3
        providers = ["CPUExecutionProvider"]
        detector = ort.InferenceSession(detector_bytes, sess_options=options, providers=providers)
        recognition = ort.InferenceSession(recognition_bytes, sess_options=options, providers=providers)
        self.logger.info(
            "[tier4/face] models loaded %s",
            {
                "bucket": self.config.get("bucket"),
                "prefix": self.config.get("prefix"),
                "recognitionInput": self.config.get("recognitionInput"),
                "bytes": len(detector_bytes) + len(recognition_bytes),
                "fetchMs": fetched_at - started_at,
                "loadMs": _now_ms() - fetched_at,
            },
        )
        return {"ort": ort, "detector": detector, "recognition": recognition}

    def _fetch_model(self, kind: str) -> bytes:
        """One model object, verified against its pinned sha256 before the runtime parses it."""
        data = self.store.fetch(face_model_object_name(self.config, kind))
        assert_face_model_hash(kind, data)
        return data

    def compare(
        self,
        reference: Any,
        target: Any,
        context: Optional[FaceCompareContext] = None,
    ) -> AdaFaceComparison:
        """`_adaface_compare`."""
        context = context or {}
        try:
            embedding_reference = self.embed(reference)
            embedding_target = self.embed(target)
        except Exception as error:  # noqa: BLE001
            # A failed load leaves `models` None (see `_load`), so after the
            # except None means the models themselves are the problem, not
            # these images.
            models_loaded = self.models is not None
            where = {
                "sessionId": context.get("sessionId"),
                "bucket": self.config.get("bucket"),
                "prefix": self.config.get("prefix"),
            }
            if isinstance(error, FaceModelIntegrityError):
                self.logger.error(
                    "[tier4/face] model rejected: bytes do not match the pinned sha256 %s",
                    where,
                    exc_info=error,
                )
            elif not models_loaded:
                self.logger.warning(
                    "[tier4/face] models unavailable; this comparison falls back to GPT-only %s",
                    {**where, "error": repr(error)},
                )
            else:
                self.logger.warning(
                    "[tier4/face] comparison failed %s",
                    {"sessionId": context.get("sessionId"), "error": repr(error)},
                )
            return {
                "similarity": None,
                # The reference's own vocabulary: `ERROR:<type(e).__name__>`.
                "verdict": f"ERROR:{type(error).__name__ or 'Error'}",
            }
        if embedding_reference is None and embedding_target is None:
            return {"similarity": None, "verdict": "NO_FACE_IN_BOTH"}
        if embedding_reference is None:
            return {"similarity": None, "verdict": "NO_FACE_IN_REFERENCE"}
        if embedding_target is None:
            return {"similarity": None, "verdict": "NO_FACE_IN_TARGET"}
        similarity = cosine_similarity(embedding_reference, embedding_target)
        return {
            # `Math.round(similarity * 1000) / 1000`
            "similarity": js_round(similarity * 1000) / 1000,
            "verdict": ada_face_band(similarity),
        }

    def embed(self, image: Any) -> Optional[Any]:
        """`_embed`: None when no face is found (the reference's `_align` → None).
        Returns the L2-normalised embedding as an `array('f')`."""
        models = self._load()
        recognition = models["recognition"]
        rgb = decode_to_rgb(_image_bytes(image))
        face = _detect_largest_face(models["detector"], rgb)
        if face is None:
            return None
        transform = estimate_similarity_transform(face["kps"], ARCFACE_TEMPLATE)
        crop = warp_affine(rgb, transform, FACE_CROP_SIZE, FACE_CROP_SIZE) if transform is not None else None
        if crop is None:
            return None
        np = _load_numpy()
        tensor = np.frombuffer(
            recognition_tensor(crop, self.config.get("recognitionInput")), dtype=np.float32
        ).reshape(1, 3, FACE_CROP_SIZE, FACE_CROP_SIZE)
        output_name = recognition.get_outputs()[0].name
        output = recognition.run([output_name], {recognition.get_inputs()[0].name: tensor})
        return l2_normalise(float32_array(output[0]))


def _detect_largest_face(detector: Any, rgb: RawImage) -> Optional[DetectedFace]:
    np = _load_numpy()
    prepared = prepare_detector_input(rgb)
    tensor = np.frombuffer(prepared["data"], dtype=np.float32).reshape(1, 3, SCRFD_INPUT_SIZE, SCRFD_INPUT_SIZE)
    # The session's outputs in model order (`detector.outputNames.map(...)`).
    output_names = [output.name for output in detector.get_outputs()]
    outputs = detector.run(output_names, {detector.get_inputs()[0].name: tensor})
    faces = select_faces(
        decode_scrfd(outputs, SCRFD_INPUT_SIZE, SCRFD_INPUT_SIZE),
        prepared["scale"],
    )
    if len(faces) == 0:
        return None
    best = faces[0]
    for face in faces[1:]:
        if face_area(face) > face_area(best):
            best = face
    return best


_TRUNCATED_LOAD_LOCK = threading.Lock()


def decode_to_rgb(data: bytes) -> RawImage:
    """The image as interleaved 8-bit RGB, EXIF orientation applied (as
    `cv2.imread` does), alpha dropped.

    Pillow stands in for upstream's
    `sharp(bytes, {failOn: 'none'}).rotate().removeAlpha().toColourspace('srgb').raw()`:
    EXIF transpose = `.rotate()`; an embedded ICC profile is converted to
    sRGB with the perceptual intent, as sharp's pipeline does for any input
    that carries one (best effort — an unusable profile is ignored, as sharp
    only warns); `convert("RGB")` drops alpha without compositing and expands
    grey / palette images; a truncated file is decoded as far as it goes
    (`failOn: 'none'`)."""
    from PIL import Image, ImageFile, ImageOps  # noqa: PLC0415

    image = Image.open(io.BytesIO(data))
    try:
        image.load()
    except OSError:
        # `failOn: 'none'`. Pillow only offers this as a process-wide switch,
        # so it is flipped under a lock for just this decode.
        with _TRUNCATED_LOAD_LOCK:
            previous = ImageFile.LOAD_TRUNCATED_IMAGES
            ImageFile.LOAD_TRUNCATED_IMAGES = True
            try:
                image = Image.open(io.BytesIO(data))
                image.load()
            finally:
                ImageFile.LOAD_TRUNCATED_IMAGES = previous
    icc_profile = image.info.get("icc_profile")
    image = ImageOps.exif_transpose(image)
    if icc_profile:
        image = _to_srgb(image, icc_profile)
    if image.mode != "RGB":
        image = image.convert("RGB")
    channels = len(image.getbands())
    if channels != 3:
        raise ValueError(f"expected a 3-channel RGB decode, got {channels}")
    return {
        "data": image.tobytes(),
        "width": image.width,
        "height": image.height,
        "channels": 3,
    }


def _to_srgb(image: Any, icc_profile: bytes) -> Any:
    """Embedded profile → sRGB (perceptual intent). Returns the image unchanged
    when the profile cannot be used."""
    try:
        from PIL import ImageCms  # noqa: PLC0415

        source = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
        mode = {"RGB": "RGB", "GRAY": "L", "CMYK": "CMYK"}.get(source.profile.xcolor_space.strip())
        if mode is None:
            return image
        if image.mode != mode:
            image = image.convert(mode)
        converted = ImageCms.profileToProfile(
            image,
            source,
            ImageCms.createProfile("sRGB"),
            renderingIntent=ImageCms.Intent.PERCEPTUAL,
            outputMode="RGB",
        )
        return converted if converted is not None else image
    except Exception:  # noqa: BLE001
        return image
