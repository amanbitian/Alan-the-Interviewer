"""Lazy service lookup for the route modules.

Routes resolve services at call time (`service("alan.services.alan.session_service",
"SessionService")`) rather than at import time, mirroring TypeDI's lazy
`Container.get` and keeping `alan.main` importable while individual services
are still being ported. `SERVICE_REFS` lists every service the API layer calls,
so `check_services()` can report which ones are missing.
"""
from __future__ import annotations

import importlib
from typing import Any

from alan.container import Container

SERVICE_REFS: dict[str, tuple[str, str]] = {
    "SessionService": ("alan.services.alan.session_service", "SessionService"),
    "ClaimExtractionService": ("alan.services.alan.claim_extraction_service", "ClaimExtractionService"),
    "OrchestratorService": ("alan.services.alan.orchestrator_service", "OrchestratorService"),
    "FaceSnapshotService": ("alan.services.alan.face_snapshot_service", "FaceSnapshotService"),
    "LivenessService": ("alan.services.alan.liveness_service", "LivenessService"),
    "NetworkTelemetryService": ("alan.services.alan.network_telemetry_service", "NetworkTelemetryService"),
    "RealtimeTokenService": ("alan.services.alan.realtime_token_service", "RealtimeTokenService"),
    "ReviewerService": ("alan.services.alan.reviewer_service", "ReviewerService"),
    "PostSessionPipelineService": ("alan.services.alan.post_session_pipeline_service", "PostSessionPipelineService"),
    "MediaService": ("alan.services.alan.media_service", "MediaService"),
    "TextToSpeechService": ("alan.services.alan.tts.text_to_speech_service", "TextToSpeechService"),
    "LlmService": ("alan.services.alan.llm_service", "LlmService"),
    "AbandonStaleSessionsService": ("alan.services.alan.abandon_stale_sessions_service", "AbandonStaleSessionsService"),
    "AlanMonitoringService": ("alan.services.admin.alan_monitoring_service", "AlanMonitoringService"),
    "AlanAiPromptService": ("alan.services.admin.alan_ai_prompt_service", "AlanAiPromptService"),
    "AlanPolicyService": ("alan.services.admin.alan_policy_service", "AlanPolicyService"),
    "AlanPromptLibraryService": ("alan.services.admin.alan_prompt_library_service", "AlanPromptLibraryService"),
    "AlanInterviewLoadProblemUseCase": ("alan.services.alan_interview.load_problem_usecase", "AlanInterviewLoadProblemUseCase"),
    "AlanInterviewSubmitProblemUseCase": ("alan.services.alan_interview.submit_problem_use_case", "AlanInterviewSubmitProblemUseCase"),
    "AlanInterviewGetTestStatusUseCase": ("alan.services.alan_interview.get_test_status_use_case", "AlanInterviewGetTestStatusUseCase"),
    "FetchAllActiveAlanInterviewChallengesForAdminUserUsecase": (
        "alan.services.alan_interview.fetch_all_active_alan_interview_challenges_for_admin_user_usecase",
        "FetchAllActiveAlanInterviewChallengesForAdminUserUsecase",
    ),
    "FetchUserAlanInterviewStatusUseCase": (
        "alan.services.alan_interview.fetch_user_alan_interview_status_use_case",
        "FetchUserAlanInterviewStatusUseCase",
    ),
}


def service_class(name: str) -> Any:
    module, attr = SERVICE_REFS[name]
    return getattr(importlib.import_module(module), attr)


def service(name: str) -> Any:
    """`Container.get(<Service>)` by TS class name."""
    return Container.get(service_class(name))


def tts_service() -> Any:
    """`Container.get(TextToSpeechService)` — the TS class is an abstract facade
    built by a factory (`resolveTextToSpeechService`), so prefer the ported
    factory when it exists."""
    module = importlib.import_module(SERVICE_REFS["TextToSpeechService"][0])
    factory = getattr(module, "resolve_text_to_speech_service", None)
    if callable(factory):
        return factory()
    return Container.get(module.TextToSpeechService)


def check_services() -> dict[str, str | None]:
    """name → None when importable, else the import error text."""
    out: dict[str, str | None] = {}
    for name in SERVICE_REFS:
        try:
            service_class(name)
            out[name] = None
        except Exception as err:  # noqa: BLE001 - diagnostics only
            out[name] = f"{type(err).__name__}: {err}"
    return out
