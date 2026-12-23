"""Port of scripts/buddy-face-smoke.ts.

Local smoke test for the Tier 4 face check: reads the two ONNX models from
the configured models directory exactly as the worker does (same config, same
store, same sha256 pins, same verifier) and compares two photos.

Usage (from `backend/`):

    ../.venv/bin/python -m scripts.buddy_face_smoke photoA.jpg photoB.jpg

Needs the optional `face` packages (`uv pip install -e ".[face]"`:
onnxruntime, numpy, pillow) and `det_10g.onnx` + `adaface_ir_101.onnx` in
`<BUDDY_DATA_DIR>/models/face/` (or `BUDDY_FACE_MODELS_DIR`). Expect the
`[tier4/face] models loaded` line, then `{"similarity", "verdict"}`: the same
person twice should land at or above 0.5 (STRONG_MATCH), two different
people below 0.2 (LIKELY_DIFFERENT). A missing or altered file shows up as
"no models" below / `ERROR:FaceModelIntegrityError` with the reason logged.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy.config import get_properties  # noqa: E402
from buddy.services.buddy.brain.tier4.face.face_verify_config import (  # noqa: E402
    FACE_MODELS,
    is_face_verify_configured,
    local_face_model_store,
)
from buddy.services.buddy.brain.tier4.face.onnx_face_verifier import OnnxFaceVerifier  # noqa: E402


def _image_media_type_from_path(path: str) -> Optional[str]:
    """`imageMediaTypeFromPath` (brain/BrainLlmContent.ts)."""
    try:
        from buddy.services.buddy.brain.brain_llm_content import image_media_type_from_path  # noqa: PLC0415

        return image_media_type_from_path(path)
    except ImportError:
        clean = path.split("?")[0].split("#")[0].lower()
        if clean.endswith(".png"):
            return "image/png"
        if clean.endswith(".webp"):
            return "image/webp"
        if clean.endswith((".jpg", ".jpeg")):
            return "image/jpeg"
        return None


def load_image(file: str) -> dict[str, Any]:
    """A `DownloadedImage` dict (`{"bytes", "mediaType"}`) from a CLI argument."""
    return {
        "bytes": Path(file).read_bytes(),
        "mediaType": _image_media_type_from_path(file) or "image/jpeg",
    }


def main(argv: Optional[list[str]] = None) -> int:
    args = (sys.argv[1:] if argv is None else argv)[:2]
    if len(args) < 2 or not args[0] or not args[1]:
        print("usage: ../.venv/bin/python -m scripts.buddy_face_smoke <photoA> <photoB>", file=sys.stderr)
        return 2
    reference, target = args
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    config = get_properties().face_verify.as_dict()
    if not is_face_verify_configured(config):
        print(
            f"no models: put {FACE_MODELS['detector']['file']} and {FACE_MODELS['recognition']['file']} in "
            f"{config['bucket']} (or point BUDDY_FACE_MODELS_DIR at the directory that holds them)",
            file=sys.stderr,
        )
        return 2
    verifier = OnnxFaceVerifier(config, local_face_model_store(config), logging.getLogger("buddy.face_smoke"))
    print(
        f"bucket={config['bucket']} prefix={config['prefix']} "
        f"reference={reference} ({os.path.splitext(reference)[1]}) target={target}"
    )
    started_at = int(time.time() * 1000)
    result = verifier.compare(load_image(reference), load_image(target), {"sessionId": "local-smoke"})
    print(json.dumps({**result, "ms": int(time.time() * 1000) - started_at}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as err:  # noqa: BLE001
        print(repr(err), file=sys.stderr)
        sys.exit(1)
