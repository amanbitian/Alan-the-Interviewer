"""What an interview ran with, so a report can always be read in its original
context (PRD §12 "session manifest" / "evaluation run").

`record_start(session_id)` runs when the interview starts; `record_evaluation`
when it is scored. Both write `alan_interview_sessions.assessment_manifest`:

    {"start": {...},        # written once; never overwritten
     "evaluation": {...}}   # rewritten by every (re)scoring run

Everything here is best effort: a manifest that cannot be written must never
stop an interview or its scoring.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any, Optional

from sqlalchemy import func, select

from buddy.db import db_session
from buddy.timeutil import utc_now

logger = logging.getLogger("buddy.assessment.manifest")

MANIFEST_VERSION = 1


def digest(value: Any) -> str:
    """Short stable hash of a JSON-able value (to tell versions apart)."""
    raw = json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def _iso(dt: Any) -> Optional[str]:
    return dt.isoformat() + "Z" if dt is not None else None


# ── pieces ───────────────────────────────────────────────────────────────────
def _runtime() -> dict[str, Any]:
    from buddy.config import get_properties

    props = get_properties()
    speech = props.speech
    return {
        "llmRuntime": props.llm.runtime,
        "gateway": os.environ.get("BUDDY_AMD_GATEWAY_URL") if props.llm.runtime == "amd_dual_gpu" else None,
        "fidelityMode": getattr(props, "fidelity_mode", None),
        "strictOffline": os.environ.get("BUDDY_OFFLINE_STRICT", "").strip().lower() in ("1", "true", "yes", "on"),
        "speechToText": {"provider": getattr(speech, "provider", None), "whisperModel": speech.whisper_model,
                         "whisperDevice": speech.whisper_device},
        "textToSpeech": {"provider": speech.tts_provider},
    }


def _voice() -> Optional[dict[str, Any]]:
    try:
        from buddy.services.buddy import voice_clone

        active = voice_clone.active_profile()
        if not active:
            return None
        return {"profileId": active["id"], "tone": voice_clone.profile_tone(active["id"])}
    except Exception:  # noqa: BLE001
        return None


def _challenge(session: Any) -> dict[str, Any]:
    config: dict[str, Any] = {}
    try:
        from buddy.container import Container
        from buddy.services.buddy.brain.prompt_store import PromptStore

        config = Container.get(PromptStore).get_challenge_buddy_configuration(session.track_challenge_id) or {}
    except Exception:  # noqa: BLE001
        pass
    return {"trackChallengeId": session.track_challenge_id, "configDigest": digest(config) if config else None,
            "config": config or None}


def _plan(session_id: str) -> Optional[dict[str, Any]]:
    from buddy.models.buddy import BuddyInterviewPlan

    with db_session() as s:
        row = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)).first()
        if row is None:
            return None
        plan = row.plan_json if isinstance(row.plan_json, dict) else {}
        out: dict[str, Any] = {"promptVersion": row.prompt_version, "generatedAt": _iso(row.generated_at),
                               "digest": digest(plan)}
    if isinstance(plan.get("stages"), list):
        out["stages"] = [{"stageId": st.get("stageId"), "stageType": st.get("stageType", "substantive")}
                         for st in plan["stages"] if isinstance(st, dict)]
    if isinstance(plan.get("sections"), list):
        out["sections"] = [
            {"sectionId": sec.get("sectionId"), "type": sec.get("type"), "problemId": sec.get("problemId"),
             "testsVersion": (sec.get("pinnedProblem") or {}).get("testsVersion")}
            for sec in plan["sections"] if isinstance(sec, dict)
        ]
        out["targetLevel"] = plan.get("targetLevel")
        out["interviewLevel"] = plan.get("interviewLevel")
    return out


def scoring_policy(interview_type: str) -> dict[str, Any]:
    """The deterministic scoring constants in force (their digest changes when any rule changes)."""
    from buddy.assessment.outcome import POLICY_VERSION

    try:
        from buddy.tech import constants as tc

        tech = {"barTable": tc.BAR_TABLE, "dimensionWeights": tc.DIMENSION_WEIGHTS, "coreDimensions": tc.CORE_DIMENSIONS,
                "hiddenTestCaps": tc.HIDDEN_TEST_CAPS, "sectionWeights": tc.SECTION_WEIGHT_MULTIPLIER}
    except Exception:  # noqa: BLE001
        tech = {}
    return {"assessmentPolicy": POLICY_VERSION, "techRulesDigest": digest(tech) if tech else None,
            "interviewType": interview_type}


def _models_and_prompts(session_id: str) -> dict[str, Any]:
    from buddy.models.buddy import BuddyLlmCall

    with db_session() as s:
        rows = s.execute(
            select(BuddyLlmCall.call_type, BuddyLlmCall.model, BuddyLlmCall.prompt_id, func.count(), func.sum(BuddyLlmCall.is_error))
            .where(BuddyLlmCall.session_id == session_id)
            .group_by(BuddyLlmCall.call_type, BuddyLlmCall.model, BuddyLlmCall.prompt_id)
        ).all()
    calls = [{"callType": ct, "model": m, "promptId": p, "calls": int(n or 0), "errors": int(e or 0)} for ct, m, p, n, e in rows]
    return {"models": sorted({c["model"] for c in calls if c["model"]}), "calls": calls}


def _input_modes(session_id: str) -> dict[str, int]:
    from buddy.models.buddy import BuddyInterviewTurn

    with db_session() as s:
        rows = s.execute(
            select(BuddyInterviewTurn.input_mode, func.count())
            .where(BuddyInterviewTurn.session_id == session_id, BuddyInterviewTurn.role == "candidate")
            .group_by(BuddyInterviewTurn.input_mode)
        ).all()
    out = {"voice": 0, "typed": 0}
    for mode, n in rows:
        out["typed" if mode == "typed" else "voice"] += int(n or 0)
    return out


# ── writers ──────────────────────────────────────────────────────────────────
def _store(session_id: str, key: str, value: dict[str, Any], *, keep_existing: bool) -> Optional[dict[str, Any]]:
    from buddy.models.buddy import BuddyInterviewSession

    with db_session() as s:
        row = s.get(BuddyInterviewSession, session_id)
        if row is None:
            return None
        manifest = dict(row.assessment_manifest or {})
        if keep_existing and manifest.get(key):
            return manifest
        manifest[key] = value
        manifest["version"] = MANIFEST_VERSION
        row.assessment_manifest = manifest
        return manifest


def build_start(session: Any) -> dict[str, Any]:
    return {
        "recordedAt": _iso(utc_now()),
        "interviewType": session.interview_type,
        "roleApplied": session.role_applied,
        "challenge": _challenge(session),
        "plan": _plan(session.id),
        "runtime": _runtime(),
        "voice": _voice(),
        "scoringPolicy": scoring_policy(session.interview_type),
        "versions": {"prompt": session.prompt_version, "scorerPrompt": session.scorer_prompt_version,
                     "model": session.model_version, "orchestrator": session.orchestrator_version,
                     "policyRuleset": session.policy_ruleset_id},
    }


def record_start(session_id: str) -> None:
    """At interview start (first start only: a re-entry keeps the original)."""
    from buddy.models.buddy import BuddyInterviewSession

    try:
        with db_session() as s:
            session = s.get(BuddyInterviewSession, session_id)
            if session is None:
                return
            start = build_start(session)
        _store(session_id, "start", start, keep_existing=True)
    except Exception:  # noqa: BLE001
        logger.warning("[Manifest] start record failed %s", {"sessionId": session_id}, exc_info=True)


def record_evaluation(session_id: str, extra: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    """At scoring. Returns the whole manifest (start + evaluation)."""
    from buddy.models.buddy import BuddyInterviewSession

    try:
        with db_session() as s:
            session = s.get(BuddyInterviewSession, session_id)
            if session is None:
                return None
            needs_start = not (session.assessment_manifest or {}).get("start")
            start = build_start(session) if needs_start else None
            interview_type = session.interview_type
        if start is not None:   # sessions started before manifests existed
            start["reconstructedAtScoring"] = True
            _store(session_id, "start", start, keep_existing=True)
        evaluation = {
            "recordedAt": _iso(utc_now()),
            **_models_and_prompts(session_id),
            "inputModes": _input_modes(session_id),
            "runtime": _runtime(),
            "scoringPolicy": scoring_policy(interview_type),
            **(extra or {}),
        }
        return _store(session_id, "evaluation", evaluation, keep_existing=False)
    except Exception:  # noqa: BLE001
        logger.warning("[Manifest] evaluation record failed %s", {"sessionId": session_id}, exc_info=True)
        return None
