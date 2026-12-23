"""Lazy service lookup for the route modules.

Routes resolve services at call time (`service("buddy.services.buddy.session_service",
"SessionService")`) rather than at import time, mirroring TypeDI's lazy
`Container.get` and keeping `buddy.main` importable while individual services
are still being ported. `SERVICE_REFS` lists every service the API layer calls,
so `check_services()` can report which ones are missing.
"""
from __future__ import annotations

import importlib
from typing import Any

from buddy.container import Container

SERVICE_REFS: dict[str, tuple[str, str]] = {
    "SessionService": ("buddy.services.buddy.session_service", "SessionService"),
    "ClaimExtractionService": ("buddy.services.buddy.claim_extraction_service", "ClaimExtractionService"),
    "OrchestratorService": ("buddy.services.buddy.orchestrator_service", "OrchestratorService"),
    "FaceSnapshotService": ("buddy.services.buddy.face_snapshot_service", "FaceSnapshotService"),
    "LivenessService": ("buddy.services.buddy.liveness_service", "LivenessService"),
    "NetworkTelemetryService": ("buddy.services.buddy.network_telemetry_service", "NetworkTelemetryService"),
    "RealtimeTokenService": ("buddy.services.buddy.realtime_token_service", "RealtimeTokenService"),
    "ReviewerService": ("buddy.services.buddy.reviewer_service", "ReviewerService"),
    "PostSessionPipelineService": ("buddy.services.buddy.post_session_pipeline_service", "PostSessionPipelineService"),
    "MediaService": ("buddy.services.buddy.media_service", "MediaService"),
    "TextToSpeechService": ("buddy.services.buddy.tts.text_to_speech_service", "TextToSpeechService"),
    "LlmService": ("buddy.services.buddy.llm_service", "LlmService"),
    "AbandonStaleSessionsService": ("buddy.services.buddy.abandon_stale_sessions_service", "AbandonStaleSessionsService"),
    "BuddyMonitoringService": ("buddy.services.admin.buddy_monitoring_service", "BuddyMonitoringService"),
    "BuddyAiPromptService": ("buddy.services.admin.buddy_ai_prompt_service", "BuddyAiPromptService"),
    "BuddyPolicyService": ("buddy.services.admin.buddy_policy_service", "BuddyPolicyService"),
    "BuddyPromptLibraryService": ("buddy.services.admin.buddy_prompt_library_service", "BuddyPromptLibraryService"),
    "BuddyInterviewLoadProblemUseCase": ("buddy.services.buddy_interview.load_problem_usecase", "BuddyInterviewLoadProblemUseCase"),
    "BuddyInterviewSubmitProblemUseCase": ("buddy.services.buddy_interview.submit_problem_use_case", "BuddyInterviewSubmitProblemUseCase"),
    "BuddyInterviewGetTestStatusUseCase": ("buddy.services.buddy_interview.get_test_status_use_case", "BuddyInterviewGetTestStatusUseCase"),
    "FetchAllActiveBuddyInterviewChallengesForAdminUserUsecase": (
        "buddy.services.buddy_interview.fetch_all_active_buddy_interview_challenges_for_admin_user_usecase",
        "FetchAllActiveBuddyInterviewChallengesForAdminUserUsecase",
    ),
    "FetchUserBuddyInterviewStatusUseCase": (
        "buddy.services.buddy_interview.fetch_user_buddy_interview_status_use_case",
        "FetchUserBuddyInterviewStatusUseCase",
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
