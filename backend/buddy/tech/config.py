"""BUDDY_TECH_* settings (read once; restart to change)."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from functools import lru_cache

# Importing buddy.config loads the project .env first.
import buddy.config  # noqa: F401


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    return _env(name, "true" if default else "false").lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class TechConfig:
    # local = subprocess (+ macOS sandbox-exec: no network, writes only in its
    # temp dir) with CPU/file/output limits; docker = throwaway container with
    # --network none, memory/pids limits and a read-only root.
    # The local runner's isolation (sandbox-exec) exists only on macOS, so the
    # default elsewhere is Docker: candidate code never runs unjailed by default
    # on Linux or Windows (offline_plan row 5.2). BUDDY_TECH_SANDBOX=local still
    # selects it explicitly.
    sandbox: str = field(default_factory=lambda: (
        _env("BUDDY_AMD_SANDBOX", "docker") if _env("BUDDY_LLM_RUNTIME", "default") == "amd_dual_gpu"
        else _env("BUDDY_TECH_SANDBOX", "local" if sys.platform == "darwin" else "docker")
    ))
    python_bin: str = field(default_factory=lambda: _env("BUDDY_TECH_PYTHON", "python3"))
    node_bin: str = field(default_factory=lambda: _env("BUDDY_TECH_NODE", "node"))
    docker_python_image: str = field(default_factory=lambda: _env("BUDDY_TECH_DOCKER_PYTHON", "python:3.12-alpine"))
    docker_node_image: str = field(default_factory=lambda: _env("BUDDY_TECH_DOCKER_NODE", "node:20-alpine"))
    visible_timeout_s: float = field(default_factory=lambda: _float("BUDDY_TECH_RUN_TIMEOUT_S", 6.0))
    hidden_timeout_s: float = field(default_factory=lambda: _float("BUDDY_TECH_HIDDEN_TIMEOUT_S", 12.0))
    max_output_bytes: int = field(default_factory=lambda: int(_float("BUDDY_TECH_MAX_OUTPUT_BYTES", 16 * 1024 * 1024)))
    max_code_bytes: int = field(default_factory=lambda: int(_float("BUDDY_TECH_MAX_CODE_BYTES", 60000)))
    # Polish problem intros / probes with m1_tech in the background. Off by
    # default: deterministic intros + key-point probes cover it, and a polish
    # still running when the interview starts competes with live turns.
    m1_llm: bool = field(default_factory=lambda: _bool("BUDDY_TECH_M1_LLM", False))
    # Background code observer (LLM) — debounced, yields to live calls.
    observer_llm: bool = field(default_factory=lambda: _bool("BUDDY_TECH_OBSERVER_LLM", True))
    observer_every_n_snapshots: int = field(default_factory=lambda: int(_float("BUDDY_TECH_OBSERVER_EVERY", 3)))
    # Let tech_hint reword ladder hints to fit the code (validator-checked). Off
    # = speak the human-written ladder text verbatim (fastest, zero risk).
    hint_llm: bool = field(default_factory=lambda: _bool("BUDDY_TECH_HINT_LLM", False))
    # A short neutral filler ("Okay.") when Buddy's reply takes longer than
    # ~0.9 s, so the candidate isn't left in silence (client-side).
    filler_ack: bool = field(default_factory=lambda: _bool("BUDDY_TECH_FILLER_ACK", True))
    # Write candidate feedback in the report (m5_tech_feedback).
    feedback_llm: bool = field(default_factory=lambda: _bool("BUDDY_TECH_FEEDBACK_LLM", True))


@lru_cache(maxsize=1)
def tech_config() -> TechConfig:
    return TechConfig()
