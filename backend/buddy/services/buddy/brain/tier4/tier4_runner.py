"""Port of server/services/alan/brain/tier4/Tier4Runner.ts.

Runs the four Tier 4 pipelines in parallel over one shared media fetch and
combines them with the Nov-10 binary rule (`run.py:run_tier4`): FRAUD if
any pipeline flags, SUSPICIOUS if any errored, else REAL. Each pipeline
degrades on its own: missing or unreadable media, a decoder failure or a
provider error (locally also: a model without vision support) is that
pipeline's INSUFFICIENT_DATA, never another's. A pipeline that throws
(rather than returning its own error result) is recorded as an error
pipeline, exactly as the reference's executor loop does. Every pipeline
leaves one log line per session saying whether it ran, and if not why
(`tier4_log`).

Per-challenge Tier 4 switches (`Tier4Gates`, a `{identity, curtain, video}`
dict of `SystemPromptConfig | None`): each vision pipeline runs exactly when
its prompt row is active for the session's challenge — the same
per-challenge, no-deploy, no-env-var rollout mechanism every other Buddy
prompt uses, and the per-pipeline kill switch the brain's OBSERVABILITY.md
asks for (`BUDDY_DISABLE_PIPELINES`), without a second mechanism. The voice
check has no prompt; it is switched by its API key +
`BUDDY_REALITY_DEFENDER_ENABLED`.
"""
from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Optional, TypedDict

from buddy.config import get_properties
from buddy.container import Container
from buddy.metrics import record_tier4_pipeline
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.tier4.curtain_pipeline import TIER4_CURTAIN_PROMPT_KEY, run_curtain_pipeline
from buddy.services.buddy.brain.tier4.identity_pipeline import TIER4_IDENTITY_PROMPT_KEY, run_identity_pipeline
from buddy.services.buddy.brain.tier4.media_source import Tier4MediaSource
from buddy.services.buddy.brain.tier4.tier4_compact import combine_tier4
from buddy.services.buddy.brain.tier4.tier4_log import tier4_pipeline_log_entry
from buddy.services.buddy.brain.tier4.video_pipeline import TIER4_VIDEO_PROMPT_KEY, run_video_pipeline
from buddy.services.buddy.brain.types.fraud_stack import TIER4_FRAUD_VERDICTS, TIER4_PIPELINES

logger = logging.getLogger("buddy.tier4")

REALITY_DEFENDER_DEFAULT_BASE_URL = "https://api.prd.realitydefender.xyz"


class Tier4Gates(TypedDict):
    identity: Optional[Any]  # SystemPromptConfig | None
    curtain: Optional[Any]
    video: Optional[Any]


TIER4_PROMPT_KEYS: Dict[str, str] = {
    "identity": TIER4_IDENTITY_PROMPT_KEY,
    "curtain": TIER4_CURTAIN_PROMPT_KEY,
    "video": TIER4_VIDEO_PROMPT_KEY,
}


def any_tier4_gate(gates: dict) -> bool:
    return bool(gates.get("identity") or gates.get("curtain") or gates.get("video"))


def _now_ms() -> int:
    return int(time.time() * 1000)


def _setting(source: Any, *names: str) -> Any:
    """First present attribute / key among `names` on a settings object or dict."""
    if source is None:
        return None
    for name in names:
        value = source.get(name) if isinstance(source, dict) else getattr(source, name, None)
        if value is not None:
            return value
    return None


def reality_defender_config(properties: Any = None) -> dict:
    """`properties.externalServicesConfig.buddy.realityDefender` →
    `{apiKey, enabled, baseUrl}` (`buddy.config.RealityDefenderConfig.as_dict()`;
    read straight from the environment, with upstream's variable names and
    defaults, for a properties object that does not carry the block)."""
    settings = getattr(properties, "reality_defender", None)
    if callable(getattr(settings, "as_dict", None)):
        return dict(settings.as_dict())
    api_key = _setting(settings, "apiKey", "api_key")
    enabled = _setting(settings, "enabled")
    base_url = _setting(settings, "baseUrl", "base_url")
    return {
        "apiKey": api_key if api_key is not None else os.environ.get("BUDDY_REALITY_DEFENDER_API_KEY"),
        # Kill switch independent of the key (the brain's BUDDY_RD_ENABLED).
        "enabled": bool(enabled) if enabled is not None else os.environ.get("BUDDY_REALITY_DEFENDER_ENABLED") != "false",
        "baseUrl": base_url or os.environ.get("BUDDY_REALITY_DEFENDER_BASE_URL") or REALITY_DEFENDER_DEFAULT_BASE_URL,
    }


def face_verify_config(properties: Any = None) -> dict:
    """`properties.externalServicesConfig.buddy.faceVerify` → `{bucket, prefix,
    recognitionInput}`. Hosted: a GCS bucket + prefix holding det_10g.onnx and
    adaface_ir_101.onnx. Local (`buddy.config.FaceVerifySettings.as_dict()`):
    `bucket` is the DIRECTORY holding the two files (`BUDDY_FACE_MODELS_DIR`,
    default `<BUDDY_DATA_DIR>/models/face`) and `prefix` an optional
    sub-directory, empty by default — see `face/face_verify_config.py`."""
    settings = getattr(properties, "face_verify", None)
    if callable(getattr(settings, "as_dict", None)):
        return dict(settings.as_dict())
    bucket = _setting(settings, "bucket", "models_dir", "directory")
    prefix = _setting(settings, "prefix")
    recognition_input = _setting(settings, "recognitionInput", "recognition_input")
    if bucket is None:
        data_dir = getattr(properties, "data_dir", None)
        default_dir = str(Path(data_dir) / "models" / "face") if data_dir is not None else ""
        bucket = os.environ.get("BUDDY_FACE_MODELS_DIR") or default_dir
    if prefix is None:
        prefix = ""
    if recognition_input is None:
        recognition_input = "rgb" if os.environ.get("BUDDY_FACE_RECOGNITION_INPUT") == "rgb" else "bgr"
    return {"bucket": str(bucket), "prefix": str(prefix), "recognitionInput": recognition_input}


def _load_run_audio_pipeline() -> Callable[[dict], dict]:
    """Imported on first use so this module (and the three vision pipelines)
    stays importable without the audio stack's dependencies."""
    from buddy.services.buddy.brain.tier4.audio_pipeline import run_audio_pipeline

    return run_audio_pipeline


class Tier4Runner:
    def __init__(self, brain: Optional[BrainLlmClient] = None, prompt_store: Optional[PromptStore] = None) -> None:
        self.logger = logger
        self.properties = get_properties()
        self.brain = brain if brain is not None else Container.get(BrainLlmClient)
        self.prompt_store = prompt_store if prompt_store is not None else Container.get(PromptStore)
        self.face_verify = self._build_face_verifier()

    def _build_face_verifier(self) -> Optional[Any]:
        """The in-process AdaFace verifier, reading its two models from the
        configured store on first use (once per process — this service is a
        singleton) and verifying each against its pinned sha256. With no
        models configured it is None and the face check runs GPT-only; a
        missing or rejected file is reported per comparison (`ERROR:<name>`)
        and retried on the next one.

        Local: the store is a directory on disk (no GCS). The face stack and
        its native dependencies (onnxruntime, numpy, Pillow) are optional —
        when they cannot be loaded the verifier is None as well, and the face
        check degrades to the GPT-only leg instead of failing."""
        try:
            from buddy.services.buddy.brain.tier4.face import face_verify_config as fvc

            config = face_verify_config(self.properties)
            if not fvc.is_face_verify_configured(config):
                self.logger.warning(
                    "[tier4] no face models configured (BUDDY_FACE_MODELS_DIR, default <BUDDY_DATA_DIR>/models/face); "
                    "face verification runs GPT-only"
                )
                return None
            from buddy.services.buddy.brain.tier4.face.onnx_face_verifier import OnnxFaceVerifier

            store = fvc.local_face_model_store(config)
            return OnnxFaceVerifier(config, store, self.logger)
        except Exception as err:  # noqa: BLE001
            self.logger.warning(
                "[tier4] face verifier unavailable (%s: %s); face verification runs GPT-only",
                type(err).__name__,
                err,
            )
            return None

    def resolve_gates(self, track_challenge_id: Optional[int]) -> dict:
        """→ `Tier4Gates`: `{identity, curtain, video}`, each the pipeline's
        active prompt row (`SystemPromptConfig`) or None."""
        identity = self.prompt_store.try_get_system_prompt_with_model(TIER4_IDENTITY_PROMPT_KEY, track_challenge_id)
        curtain = self.prompt_store.try_get_system_prompt_with_model(TIER4_CURTAIN_PROMPT_KEY, track_challenge_id)
        video = self.prompt_store.try_get_system_prompt_with_model(TIER4_VIDEO_PROMPT_KEY, track_challenge_id)
        return {"identity": identity, "curtain": curtain, "video": video}

    def audio_enabled(self) -> bool:
        """True when the voice check will actually run (key present and not switched off)."""
        cfg = reality_defender_config(self.properties)
        return bool(cfg["enabled"]) and bool((cfg["apiKey"] or "").strip())

    def run(self, args: dict) -> dict:
        """`args`: `{sessionId: str, gates: Tier4Gates}` → `Tier4Outcome`
        (`{overallVerdict, overallReason, pipelines: {identity, curtain, video,
        audio}, latencyMs}`)."""
        started_at = _now_ms()
        session_id = args["sessionId"]
        gates = args["gates"]
        media = Tier4MediaSource(session_id)

        def context(prompt: Any) -> dict:
            return {
                "sessionId": session_id,
                "media": media,
                "prompt": prompt,
                "brain": self.brain,
                "logger": self.logger,
                "faceVerify": self.face_verify,
            }

        rd = reality_defender_config(self.properties)

        def run_audio() -> dict:
            return _load_run_audio_pipeline()(
                {
                    "sessionId": session_id,
                    "media": media,
                    "logger": self.logger,
                    "config": {"apiKey": rd["apiKey"], "enabled": rd["enabled"], "baseUrl": rd["baseUrl"]},
                }
            )

        runners: Dict[str, Callable[[], dict]] = {
            "identity": lambda: (
                run_identity_pipeline(context(gates["identity"]))
                if gates.get("identity")
                else _disabled("identity", TIER4_IDENTITY_PROMPT_KEY)
            ),
            "curtain": lambda: (
                run_curtain_pipeline(context(gates["curtain"]))
                if gates.get("curtain")
                else _disabled("curtain", TIER4_CURTAIN_PROMPT_KEY)
            ),
            "video": lambda: (
                run_video_pipeline(context(gates["video"]))
                if gates.get("video")
                else _disabled("video", TIER4_VIDEO_PROMPT_KEY)
            ),
            "audio": run_audio,
        }

        def settle(name: str) -> dict:
            pipeline_started_at = _now_ms()
            try:
                return runners[name]()
            except Exception as err:  # noqa: BLE001
                self.logger.error(
                    "[tier4] pipeline threw %s",
                    {"sessionId": session_id, "pipeline": name},
                    exc_info=err,
                )
                return {
                    "pipeline": name,
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": f"{type(err).__name__ or 'Error'}: {err}"[:200],
                    "latencyMs": _now_ms() - pipeline_started_at,
                }

        # `Promise.all` over the four pipelines — they wait on vision calls and
        # (audio) on a remote poll, so they run side by side.
        with ThreadPoolExecutor(max_workers=len(TIER4_PIPELINES), thread_name_prefix="buddy-tier4-pipeline") as pool:
            futures = [(name, pool.submit(settle, name)) for name in TIER4_PIPELINES]
            settled = [(name, future.result()) for name, future in futures]

        pipelines: Dict[str, dict] = {}
        for name, result in settled:
            pipelines[name] = result
            record_tier4_pipeline(pipeline=name, outcome=_outcome_of(result))
            entry = tier4_pipeline_log_entry(result)
            fields = {"sessionId": session_id, **entry["fields"]}
            if entry["level"] == "warn":
                self.logger.warning("%s %s", entry["msg"], fields)
            else:
                self.logger.info("%s %s", entry["msg"], fields)
        combined = combine_tier4(pipelines)
        outcome = {**combined, "pipelines": pipelines, "latencyMs": _now_ms() - started_at}
        self.logger.info(
            "[tier4] deep media checks complete %s",
            {
                "sessionId": session_id,
                "overallVerdict": outcome["overallVerdict"],
                "overallReason": outcome["overallReason"],
                "pipelines": {
                    name: {
                        "status": pipelines[name].get("status"),
                        "verdict": pipelines[name].get("finalVerdict"),
                        "latencyMs": pipelines[name].get("latencyMs"),
                    }
                    for name in TIER4_PIPELINES
                },
                "latencyMs": outcome["latencyMs"],
            },
        )
        return outcome


def _disabled(name: str, prompt_key: str) -> dict:
    return {
        "pipeline": name,
        "status": "disabled",
        "finalVerdict": "NOT_CHECKED",
        "reason": f"no active {prompt_key} prompt for this challenge",
        "latencyMs": 0,
    }


def _outcome_of(result: dict) -> str:
    if result.get("status") == "disabled":
        return "skipped"
    if result.get("finalVerdict") in TIER4_FRAUD_VERDICTS:
        return "fraud"
    if result.get("status") == "error":
        return "insufficient_data" if result.get("finalVerdict") == "INSUFFICIENT_DATA" else "error"
    return "ok"
