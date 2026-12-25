"""Is everything an interview needs running? Read only: it never loads or unloads a model.

Buddy borrows the models of the GPU gateway. When another project takes the main one away, a running
interview goes on with the small model and the prepared follow-ups; this page says so before a start.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

from pydantic import BaseModel

from buddy.container import Container

logger = logging.getLogger(__name__)
SLOW_S = 6.0


class _Ok(BaseModel):
    ok: bool


def _model(call_type: str) -> str:
    from buddy.services.buddy.design_interview import _call

    started = time.monotonic()
    _call(f"preflight-{call_type}", call_type, _Ok, "This is a connection test.", "Reply with ok true.", 20)
    took = time.monotonic() - started
    if took > SLOW_S:
        raise RuntimeError(f"It answers slowly ({took:.0f} seconds). Something else may be using the GPU.")
    return f"Answered in {took:.1f} seconds."


def _models_loaded() -> str:
    from buddy.assessment.readiness import models_ready

    state = models_ready(max_age_s=0)
    if not state["ready"]:
        logger.info("Preflight: %s", state["error"])
        raise RuntimeError("The right models are not loaded on the GPUs. Load Qwen 4 35B on the r9700 and Qwen3 8B on the 9070xt, "
                           "both in Coding agent mode.")
    return "Both models are loaded."


def _speech() -> str:
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    stt = Container.get(SpeechToTextService)
    if not stt.is_enabled():
        return "The browser writes down the answers."
    if stt.larger() is None:
        raise RuntimeError("The better speech model is not on this computer. Buddy uses the smaller one and mishears more.")
    return "The better speech model is ready."


def _code_runner() -> str:
    from buddy.tech.sandbox import Sandbox

    if not Sandbox().readiness()["languages"].get("python"):
        raise RuntimeError("Code can't run right now. Start Docker Desktop, or leave out the coding section.")
    return "Code can run."


CHECKS: tuple[tuple[str, bool, Callable[[], str]], ...] = (
    # name, needed for every interview, check
    ("Models", True, _models_loaded),
    ("Main model", True, lambda: _model("m4_blueprint")),
    ("Backup model", False, lambda: _model("m4_blueprint_backup")),
    ("Speech", False, _speech),
    ("Code runner", False, _code_runner),
)


def run() -> dict[str, Any]:
    checks, ready = [], True
    for name, needed, check in CHECKS:
        try:
            checks.append({"name": name, "ok": True, "message": check()})
        except Exception as err:  # noqa: BLE001 - a failed check is the answer
            if "BrainQueueTimeoutError" in repr(err):
                # Buddy's own work has it, such as the questions of this interview. That work goes first, so the model runs.
                checks.append({"name": name, "ok": True, "message": "It is working on something for Buddy right now."})
                continue
            logger.info("Preflight %s failed: %r", name, err)
            text = str(err) if isinstance(err, RuntimeError) and str(err) else "It did not answer."
            checks.append({"name": name, "ok": False, "message": text})
            ready = ready and not needed
    return {"ready": ready, "checks": checks}
