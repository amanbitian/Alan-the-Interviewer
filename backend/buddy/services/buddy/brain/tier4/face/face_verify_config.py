"""Port of server/services/alan/brain/tier4/face/FaceVerifyConfig.ts.

Where the Tier 4 face check gets its two ONNX models and how it knows they
are the right ones. Kept free of the optional native packages (`onnxruntime`,
`numpy`, `Pillow`) so the runner's configuration check and the unit tests
never load them.

Hosted build: the models are plain objects in a GCS bucket (the media bucket
unless overridden) under one prefix, uploaded once by hand. Local build: the
"bucket" is a DIRECTORY on disk (`<BUDDY_DATA_DIR>/models/face/` unless
`BUDDY_FACE_MODELS_DIR` overrides it — `buddy.config.FaceVerifySettings`), the
two files are dropped there once by hand under the same names, and the
`FaceVerifyConfig` dict keeps the TS keys: `bucket` holds the directory path
and `prefix` an optional sub-directory (empty locally). The worker reads them
into memory on first use and verifies each against the sha256 pinned here,
so a changed or tampered file is rejected instead of loaded. Both files were
confirmed by the brain team (Nov 18 2026) as the ones their Python pipeline
uses:

  det_10g.onnx        InsightFace SCRFD-10G detector, from the buffalo_l
                      pack of the insightface v0.7 GitHub release
                      (`FaceAnalysis(name='buffalo_l')` downloads the same).
  adaface_ir_101.onnx ONNX export of the official AdaFace IR-101 WebFace12M
                      weights (github.com/yakhyo/adaface-onnx, release
                      `weights`), the weights their pipeline loads from
                      huggingface.co/minchul/cvlface_adaface_ir101_webface12m.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Dict, Literal, Protocol, TypedDict, Union

from buddy.services.buddy.brain._js_compat import js_trim

FaceModelKind = Literal["detector", "recognition"]


class FaceModelSpec(TypedDict):
    # Object (file) name under the prefix.
    file: str
    # Hex sha256 of the exact bytes; a mismatch is never loaded.
    sha256: str


FACE_MODELS: Dict[str, FaceModelSpec] = {
    "detector": {
        "file": "det_10g.onnx",
        "sha256": "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91",
    },
    "recognition": {
        "file": "adaface_ir_101.onnx",
        "sha256": "f2eb07d03de0af560a82e1214df799fec5e09375d43521e2868f9dc387e5a43e",
    },
}

# Channel order the recognition export expects: the public ONNX export of
# the official AdaFace weights takes BGR (as the original repo's
# `to_input`); a CVLface export takes RGB.
RecognitionInputOrder = Literal["bgr", "rgb"]


class FaceVerifyConfig(TypedDict):
    # Hosted: bucket holding both model objects. Local: the directory holding
    # both model files. Empty = the face check runs GPT-only.
    bucket: str
    # Object prefix inside the bucket, e.g. `buddy/models/face` (local: an
    # optional sub-directory of the models directory; empty by default).
    prefix: str
    recognitionInput: str


class FaceModelStore(Protocol):
    """Reads one model object; the local-directory one is `LocalDirectoryFaceModelStore`."""

    def fetch(self, object_name: str) -> bytes: ...


class LocalDirectoryFaceModelStore:
    """LOCAL replacement for the GCS-backed store `Tier4Runner` wires up
    upstream (`MediaStorageService.downloadObject(bucket, objectName)`): the
    "bucket" is a directory and an object name a path relative to it. A missing
    file raises `FileNotFoundError`, which the verifier reports per comparison
    (`ERROR:FileNotFoundError`) and retries on the next one — as upstream does
    for a missing object — so dropping the files in after boot needs no restart
    of a verifier that was built."""

    def __init__(self, directory: Union[str, "os.PathLike[str]"]) -> None:
        self.directory = Path(directory)

    def fetch(self, object_name: str) -> bytes:
        root = self.directory.resolve()
        target = (root / object_name).resolve()
        if root not in target.parents:
            raise ValueError(f"face model object escapes the models directory: {object_name}")
        return target.read_bytes()


def local_face_model_store(config: FaceVerifyConfig) -> LocalDirectoryFaceModelStore:
    """The store for a local `FaceVerifyConfig` (`bucket` = the models directory)."""
    return LocalDirectoryFaceModelStore(js_trim(config.get("bucket") or ""))


class FaceModelIntegrityError(Exception):
    """Thrown when a model object's bytes are not the pinned ones."""


def is_face_verify_configured(config: FaceVerifyConfig) -> bool:
    """`Boolean((config.bucket ?? '').trim())` — plus, LOCAL deviation: the
    "bucket" is a directory that always has a default path, so "configured"
    also requires the directory to hold both model files. Absent directory or
    files → False → `Tier4Runner` builds no verifier and the face check runs
    GPT-only (`adaface: NOT_AVAILABLE`), exactly upstream's no-bucket path,
    instead of failing every comparison with `ERROR:FileNotFoundError`."""
    bucket = js_trim(config.get("bucket") or "")
    if not bucket:
        return False
    return all(os.path.isfile(os.path.join(bucket, face_model_object_name(config, kind))) for kind in FACE_MODELS)


def face_model_object_name(config: FaceVerifyConfig, kind: str) -> str:
    """`<prefix>/<file>`, tolerant of stray slashes around the prefix."""
    # `.replace(/^\/+|\/+$/g, '')`
    prefix = js_trim(config.get("prefix") or "").strip("/")
    file = FACE_MODELS[kind]["file"]
    return f"{prefix}/{file}" if prefix else file


def sha256_hex(data: Any) -> str:
    return hashlib.sha256(data).hexdigest()


def assert_face_model_hash(kind: str, data: Any) -> None:
    """Rejects any bytes that are not the pinned model — nothing unverified reaches the runtime."""
    spec = FACE_MODELS[kind]
    file, sha256 = spec["file"], spec["sha256"]
    actual = sha256_hex(data)
    if actual != sha256:
        raise FaceModelIntegrityError(f"{file}: sha256 mismatch (expected {sha256}, got {actual})")
