"""Interview plan cache (improved mode, `BUDDY_PLAN_CACHE`, on by default).

A plan is a pure function of its inputs: the candidate's claims and timeline
issues, the job description, the domain configuration, the planner prompts and
the model that writes it (with repeatable decoding, the same inputs give the
same plan). So the plan is cached under a hash of exactly those inputs, and a
session whose inputs match an earlier one gets the plan at once instead of a
37-second planner call: a candidate re-entering, retaking, or a second session
for the same candidate and job.

Invalidation is by construction: a changed résumé, job description, domain
configuration, planner prompt (version or text) or loaded model gives a
different key, so a stale plan can never be served. Entries also expire after
`BUDDY_PLAN_CACHE_TTL_HOURS` (default 168) and can be cleared by deleting
`<BUDDY_DATA_DIR>/plan-cache/`. Never raises: any cache problem means a normal
planner call.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("buddy.plan_cache")
CACHE_FORMAT = "plan-cache-1"


def enabled() -> bool:
    from buddy.config import get_properties

    if not get_properties().improved:
        return False
    return (os.environ.get("BUDDY_PLAN_CACHE", "true") or "true").strip().lower() in ("1", "true", "yes", "on")


def _dir() -> Path:
    from buddy.config import get_properties

    return Path(get_properties().data_dir) / "plan-cache"


def _ttl_seconds() -> float:
    try:
        return float(os.environ.get("BUDDY_PLAN_CACHE_TTL_HOURS", "168")) * 3600
    except ValueError:
        return 168 * 3600


def model_identity() -> Optional[list]:
    """What writes the plan. In AMD mode, the models actually loaded on each
    lane (read from the gateway); elsewhere the configured model names. None
    when it cannot be known, which disables the cache for that call."""
    from buddy.config import get_properties

    cfg = get_properties().llm
    if cfg.runtime != "amd_dual_gpu":
        return [cfg.runtime, cfg.base_url, cfg.default_model, cfg.fast_model]
    try:
        import httpx

        with httpx.Client(timeout=2.0, trust_env=False) as client:
            status = client.get(cfg.amd_gateway_url + "/api/status").raise_for_status().json()
        servers = sorted((s.get("target"), s.get("model")) for s in status.get("servers") or [])
        return [cfg.runtime, servers] if servers else None
    except Exception:  # noqa: BLE001
        return None


def cache_key(inputs: dict[str, Any], prompts: dict[str, Optional[str]]) -> Optional[str]:
    """`inputs`: everything the planner reads. `prompts`: the planner prompts'
    texts (hashed). None when the model identity is unknown."""
    from buddy.config import get_properties

    models = model_identity()
    if models is None:
        return None
    material = {
        "format": CACHE_FORMAT,
        "inputs": inputs,
        "prompts": {k: hashlib.sha256((v or "").encode("utf-8")).hexdigest() for k, v in sorted(prompts.items())},
        "models": models,
        "repeatable": get_properties().llm.repeatable,
        "seed": get_properties().llm.seed,
    }
    blob = json.dumps(material, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def get(key: Optional[str]) -> Optional[dict]:
    if not key:
        return None
    path = _dir() / f"{key}.json"
    try:
        if not path.exists() or time.time() - path.stat().st_mtime > _ttl_seconds():
            return None
        entry = json.loads(path.read_text(encoding="utf-8"))
        return entry if isinstance(entry, dict) and isinstance(entry.get("plan"), dict) else None
    except Exception as err:  # noqa: BLE001
        logger.warning("[plan_cache] unreadable entry ignored %s", {"key": key[:12], "error": repr(err)})
        return None


def put(key: Optional[str], result: dict) -> None:
    if not key or not isinstance(result.get("plan"), dict):
        return
    try:
        _dir().mkdir(parents=True, exist_ok=True)
        tmp = _dir() / f"{key}.tmp"
        tmp.write_text(json.dumps({"plan": result["plan"], "repaired": bool(result.get("repaired")),
                                   "inputTokens": result.get("inputTokens"), "outputTokens": result.get("outputTokens"),
                                   "latencyMs": result.get("latencyMs"), "cachedAt": time.time()},
                                  ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(_dir() / f"{key}.json")
        _prune()
    except Exception as err:  # noqa: BLE001
        logger.warning("[plan_cache] could not store plan %s", {"key": key[:12], "error": repr(err)})


def _prune() -> None:
    """Local fix: keep at most `BUDDY_PLAN_CACHE_MAX_ENTRIES` (default 500) cached
    plans, dropping the oldest, and drop expired ones. Plans hold candidate data,
    so the cache must not grow without bound. Never raises."""
    try:
        limit = int(os.environ.get("BUDDY_PLAN_CACHE_MAX_ENTRIES", "500"))
        files = sorted(_dir().glob("*.json"), key=lambda f: f.stat().st_mtime)
        cutoff = time.time() - _ttl_seconds()
        stale = [f for f in files if f.stat().st_mtime < cutoff]
        keep = [f for f in files if f not in stale]
        excess = keep[: max(0, len(keep) - limit)]
        for f in stale + excess:
            f.unlink(missing_ok=True)
    except Exception as err:  # noqa: BLE001
        logger.warning("[plan_cache] prune skipped %s", {"error": repr(err)})
