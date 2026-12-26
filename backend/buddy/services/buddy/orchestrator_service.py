"""Port of `server/services/alan/OrchestratorService.ts`.

T018 — Interview orchestrator state machine.

Runs the interview turn loop:
  prepare_recording   → start the (local) recording + wait until capturing
                        (called from the READY screen so Start is warm)
  start_interview     → ensure recording active, transition in_progress,
                        generate first prompt. Idempotent: a second /start on
                        an in_progress session resumes at the latest question
                        (or repairs a missing turn #1) instead of re-creating
                        it — see start_interview_mode.py
  submit_utterance    → candidate finished speaking. The browser posts its
                        finalised transcript (`clientTranscript`) plus the
                        audio blob; when local server STT (faster-whisper) is
                        enabled the audio is transcribed here and preferred.
                        We advance the turn, return the next interviewer
                        turn, and fire-and-forget the audio blob to the media
                        store for reviewer playback.
  submit_turn         → manual fallback (no audio, just text + timing)
  complete_interview  → stop recording, transition to processing, enqueue
                        post-session pipeline (T034)

Heavy downstream work (meeting creation, TTS, media upload) is delegated to
dedicated services and called defensively so the state machine still
advances even if they throw.

Local replacements: Dyte meeting/recording → `DyteService` (local ids, the
browser records with MediaRecorder); `InitiateVideoRecordingService` /
`StartRecordingUsecase` (shared vetting-engine video pipeline, not ported) →
`DyteService.create_meeting/issue_participant_token/start_recording`; GCS →
`MediaService` (local disk); Cartesia STT → client transcript or
`SpeechToTextService` (faster-whisper); TTS → `TextToSpeechService`
(browser / say).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, NotRequired, Optional, TypedDict, TypeVar

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError

from buddy.container import Container
from buddy.db import db_session
from buddy.errors import BadRequestError, ServiceUnavailableError, UnprocessableEntityError
from buddy.metrics import record_interviewer_unavailable, record_media_failure, record_turn
from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession
from buddy.models.buddy.buddy_interview_state import BuddyInterviewState
from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn
from buddy.models.buddy.buddy_turn_evaluation import BuddyTurnEvaluation
from buddy.models.buddy.buddy_turn_state_snapshot import BuddyTurnStateSnapshot
from buddy.services.buddy.answer_continuation import (
    merge_continuation_transcript,
    plan_answer_supersede,
    restorable_state_columns,
    snapshot_interview_state,
    state_attr_name,
)
from buddy.services.buddy.brain.scoring.m5_aggregator import js_round, js_trim
from buddy.services.buddy.brain.brain_errors import BrainUnavailableError, is_interviewer_unavailable_error
from buddy.services.buddy.mock_interview import (
    MOCK_INTERVIEW_TYPE, MockBrain, deadline, earlier_turns, enqueue_feedback, remaining_ms,
)
from buddy.services.buddy.speech_to_text_service import speech_for_session
from buddy.services.buddy.speech_vocabulary import vocabulary_for_session
from buddy.services.buddy import reconnect
from buddy.services.buddy.early_transcript import early_transcript_enabled, early_transcripts
from buddy.services.buddy.start_interview_mode import resolve_start_interview_mode, started_at_for_mode
from buddy.services.buddy.types.enums import PlanGenerationStatus, SessionStatus, TurnRole

logger = logging.getLogger("buddy.orchestrator_service")

T = TypeVar("T")

# Safety auto-stop for the cloud recording (seconds). Kept comfortably above
# the interview's own 25-min hard timeout so it never truncates a real
# interview; it only bounds a runaway recording if complete_interview never
# fires. Recording is warmed via prepare_recording() (READY step) and ensured
# again in start_interview(). (Locally the browser owns the recording, so this
# is informational.)
BUDDY_MAX_RECORDING_SECONDS = 60 * 60  # 1h

# How long we wait for the recorder to report RECORDING after start.
BUDDY_RECORDING_READY_TIMEOUT_MS = 10_000

VIDEO_RECORDING_TYPE_BUDDY_INTERVIEW = "ALAN_INTERVIEW"

# Re-export a small helper so callers can validate transitions without
# pulling the full enum surface.
OrchestratorError = BadRequestError


class PrepareRecordingResult(TypedDict):
    sessionId: str
    # True when the recorder reports an actively capturing recording.
    recordingReady: bool


class InterviewTurnView(TypedDict):
    turnId: str
    sequenceNum: int
    role: str
    promptId: Optional[str]
    contentText: Optional[str]
    ttsAudioUrl: Optional[str]
    ttsAudioStream: Optional[bool]
    ttsGeneratedMs: Optional[int]
    awaiting: Literal["candidate_response", "interview_complete"]
    # Set when the live evaluator flagged the candidate's previous turn as an
    # explicit pause request ("give me a few minutes", "someone's at the
    # door"). The frontend may extend its silence timeout while Buddy waits.
    # Defaults to False on every normal turn.
    isWait: bool


class StartInterviewResult(TypedDict):
    sessionId: str
    status: str
    recordingStarted: bool
    # Local recording token for the candidate — the browser uses it as the
    # signal to start its MediaRecorder. None if meeting creation failed, or
    # the token could not be re-issued at /start (graceful degrade).
    dyteAuthToken: Optional[str]
    turn: InterviewTurnView
    remainingMs: NotRequired[int | None]
    earlierTurns: NotRequired[list[dict[str, str]]]


def _now_ms() -> int:
    return int(time.time() * 1000)


_EPOCH = datetime(1970, 1, 1)


def _ms(dt: datetime) -> int:
    """`Date.prototype.getTime()` — exact integer epoch ms for a naive-UTC (or
    aware) datetime (integer arithmetic: float `timestamp() * 1000` can land a
    hair under the true value and truncate to the previous millisecond)."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return (dt - _EPOCH) // timedelta(milliseconds=1)


def _js_now() -> datetime:
    """`new Date()` as naive UTC — millisecond precision, like a JS Date."""
    now = utc_now()
    return now.replace(microsecond=(now.microsecond // 1000) * 1000)


def _parse_client_date(value: Any) -> Optional[datetime]:
    """`new Date(value)` for the ISO strings / epoch-ms numbers the client sends,
    normalised to naive UTC like every DB datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    else:
        text = str(value).strip()
        if text.endswith("Z") or text.endswith("z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            try:
                dt = datetime.fromtimestamp(float(text) / 1000, tz=timezone.utc)
            except ValueError:
                return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    # A JS Date holds whole milliseconds; sub-ms digits are dropped.
    return dt.replace(microsecond=(dt.microsecond // 1000) * 1000)


def _buddy_event(name: str) -> str:
    from buddy.services.buddy.buddy_mixpanel_service import BUDDY_EVENTS

    if isinstance(BUDDY_EVENTS, dict):
        return BUDDY_EVENTS[name]
    return getattr(BUDDY_EVENTS, name)


def _status_value(status: Any) -> Any:
    return status.value if hasattr(status, "value") else status


def _log(level: int, msg: str, fields: Optional[dict] = None) -> None:
    if fields:
        logger.log(level, "%s %s", msg, fields)
    else:
        logger.log(level, "%s", msg)


class OrchestratorService:
    """Collaborators are resolved lazily through the container (TypeDI
    constructor injection) to avoid circular imports between Buddy services."""

    # ── collaborators ────────────────────────────────────────────────────────

    @property
    def prompts(self):
        from buddy.services.buddy.prompt_selector_service import PromptSelectorService

        return Container.get(PromptSelectorService)

    @property
    def session(self):
        from buddy.services.buddy.session_service import SessionService

        return Container.get(SessionService)

    @property
    def audit_log(self):
        from buddy.services.buddy.audit_log_service import AuditLogService

        return Container.get(AuditLogService)

    @property
    def media(self):
        from buddy.services.buddy.media_service import MediaService

        return Container.get(MediaService)

    @property
    def dyte(self):
        from buddy.services.buddy.dyte_service import DyteService

        return Container.get(DyteService)

    @property
    def post_session(self):
        from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService

        return Container.get(PostSessionPipelineService)

    @property
    def brain(self):
        from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator

        return Container.get(BrainOrchestrator)

    def _brain_for(self, session: BuddyInterviewSession):
        """The brain that runs this session's track. The track was stamped on
        the session at creation, so a technical interview always runs on
        TechBrain and every other session on BrainOrchestrator (which handles
        the general and domain tracks itself). Both expose start / preload /
        advance with the same contract."""
        from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

        if session.interview_type == MOCK_INTERVIEW_TYPE:
            return Container.get(MockBrain)
        if session.interview_type == BUDDY_TECH_INTERVIEW_TYPE:
            from buddy.tech.brain import TechBrain

            return Container.get(TechBrain)
        return self.brain

    def speculate_judge(self, session: BuddyInterviewSession, text: Optional[str]) -> None:
        """The answer so far, from an early transcript: let the session's brain
        start judging it now when it can (BUDDY_LLM_SPECULATIVE_JUDGE). Only the
        general and domain brain and a blueprint interview do.
        Never raises."""
        try:
            from buddy.config import get_properties

            # A blueprint interview always thinks ahead; the other brains only when it is switched on.
            if not text or not (session.interview_type == MOCK_INTERVIEW_TYPE or get_properties().llm.speculative_judge):
                return
            start = getattr(self._brain_for(session), "speculate_judge", None)
            if callable(start):
                start(session, text)
        except Exception as err:  # noqa: BLE001 - the turn judges as usual
            _log(logging.WARNING, "[speculative-judge] not started", {"error": type(err).__name__})

    @property
    def mp(self):
        from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService

        return Container.get(BuddyMixpanelService)

    @property
    def stt(self):
        from buddy.services.buddy.speech_to_text_service import SpeechToTextService

        return Container.get(SpeechToTextService)

    @property
    def tts(self):
        from buddy.services.buddy.tts.text_to_speech_service import TextToSpeechService

        return Container.get(TextToSpeechService)

    # ── small DB helpers (TypeORM repository calls) ─────────────────────────

    @staticmethod
    def _update_session(session_id: str, values: dict) -> None:
        with db_session() as s:
            s.query(BuddyInterviewSession).filter(BuddyInterviewSession.id == session_id).update(
                values, synchronize_session=False
            )

    @staticmethod
    def _find_recent_turns(session_id: str, take: int) -> list[BuddyInterviewTurn]:
        with db_session() as s:
            return list(
                s.execute(
                    select(BuddyInterviewTurn)
                    .where(BuddyInterviewTurn.session_id == session_id)
                    .order_by(desc(BuddyInterviewTurn.sequence_num))
                    .limit(take)
                )
                .scalars()
                .all()
            )

    # ── local replacement for InitiateVideoRecordingService.run ─────────────

    def _initiate_video_recording(self, session: BuddyInterviewSession, user_id: int) -> dict:
        """Local stand-in for the shared vetting-engine video pipeline
        (`InitiateVideoRecordingService.run(ALAN_INTERVIEW, trackChallengeId,
        userId)`): reuses the session's meeting when one exists, otherwise
        creates one, and issues a participant token. Returns
        `{meetingId, token}`. (The hosted pipeline also writes a
        `vetting_video_recording` row — there is no such table locally.)"""
        meeting_id = session.dyte_meeting_id
        if not meeting_id:
            meeting_id = self.dyte.create_meeting(session.id)["meetingId"]
        token = self.dyte.issue_participant_token(meeting_id, {"userId": user_id})
        return {"meetingId": meeting_id, "token": token["authToken"]}

    # ── API ──────────────────────────────────────────────────────────────────

    def prepare_dyte_meeting(self, session_id: str, user_id: int) -> str:
        """Creates (or reuses) the recording meeting for a session, issues a
        participant token for the candidate, and saves `dyte_meeting_id` +
        `dyte_room_name` onto the session.

        Called at device-check time so the meeting exists before the interview
        starts. Throws on any failure — callers must treat this as mandatory.

        Returns the candidate's recording `authToken`."""
        session = self.session.load_for_candidate(session_id, user_id)

        # Hosted: delegate to the shared video-recording pipeline used by
        # ACC/APT/MCQ — meeting creation, vetting_video_recording row,
        # participant bookkeeping, and token issuance under one code path.
        recording = self._initiate_video_recording(session, user_id)

        # Mirror the meetingId onto the buddy session so start_interview /
        # complete_interview / PostSession can resolve it without re-querying.
        if session.dyte_meeting_id != recording["meetingId"]:
            self._update_session(
                session.id,
                {"dyte_meeting_id": recording["meetingId"], "dyte_room_name": f"buddy-{session.id}"},
            )
            session.dyte_meeting_id = recording["meetingId"]
            session.dyte_room_name = f"buddy-{session.id}"

        return recording["token"]

    def prepare_recording(self, session_id: str, user_id: int) -> PrepareRecordingResult:
        """Warms the recorder while the candidate is on the READY screen.
        `start_recording` only means the job was accepted — we poll until the
        recorder reports an actively capturing recording so the first TTS after
        Start is not lost to the recorder-join lag.

        Idempotent: safe to call multiple times / from Start if the warm-up was
        skipped. Allowed only for `ready` sessions (meeting must already exist
        from device-check)."""
        session = self.session.load_for_candidate(session_id, user_id)

        if session.status != SessionStatus.READY.value:
            raise UnprocessableEntityError(
                f"Cannot prepare recording while session is '{session.status}' (expected ready)."
            )
        if not session.dyte_meeting_id:
            raise Exception("Dyte meeting not initialized — device check must complete first")

        recording_ready = self._ensure_recording_active(session)
        self.mp.track(
            _buddy_event("RECORDING_PREPARED"),
            session.id,
            {"user_id": user_id, "recording_ready": recording_ready, "dyte_meeting_id": session.dyte_meeting_id},
        )
        self.audit_log.append(
            session.id,
            "candidate",
            user_id,
            "session.recording_prepared",
            {"recordingReady": recording_ready, "dyteMeetingId": session.dyte_meeting_id},
        )

        return {"sessionId": session.id, "recordingReady": recording_ready}

    def _ensure_recording_active(self, session: BuddyInterviewSession) -> bool:
        """Starts (or resumes) recording and waits until the recorder reports
        it as actively capturing. Returns False on timeout / hard failure so
        callers can still proceed best-effort."""
        if not session.dyte_meeting_id:
            return False

        # Already capturing (e.g. READY warm-up finished) — skip the start call.
        if self.dyte.is_recording_active(session.dyte_meeting_id):
            return True

        # Hosted: StartRecordingUsecase.run(ALAN_INTERVIEW, trackChallengeId,
        # BUDDY_MAX_RECORDING_SECONDS).
        started = self._with_retry(lambda: self.dyte.start_recording(session.dyte_meeting_id), "dyte-recording")
        if not started:
            record_media_failure(component="recording", stage="start", provider="dyte")
            return False

        ready = self.dyte.wait_until_recording_active(session.dyte_meeting_id, BUDDY_RECORDING_READY_TIMEOUT_MS)
        if not ready:
            record_media_failure(component="recording", stage="activate", provider="dyte")
            _log(
                logging.WARNING,
                "[Buddy] Dyte recording did not become active before timeout",
                {
                    "sessionId": session.id,
                    "meetingId": session.dyte_meeting_id,
                    "timeoutMs": BUDDY_RECORDING_READY_TIMEOUT_MS,
                },
            )
        return ready

    def start_interview(self, session_id: str, user_id: int) -> StartInterviewResult:
        session = self.session.load_for_candidate(session_id, user_id)
        if session.interview_type == MOCK_INTERVIEW_TYPE:
            from buddy.locks import held

            with held(f"session-advance:{session_id}", wait_s=120, lease_s=300):
                session = self.session.load_for_candidate(session_id, user_id)
                result = self._start_interview(session, user_id)
                result["remainingMs"] = remaining_ms(session)
                result["earlierTurns"] = earlier_turns(session_id, result["turn"]["sequenceNum"])
                return result
        return self._start_interview(session, user_id)

    def _start_interview(self, session: BuddyInterviewSession, user_id: int) -> StartInterviewResult:
        from buddy.services.buddy.brain.domain_interview import BUDDY_DOMAIN_INTERVIEW_TYPE
        from buddy.services.buddy.constants import (
            BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE,
            BUDDY_INTERVIEWER_UNAVAILABLE_REASON,
        )

        session_id = session.id
        is_mock = session.interview_type == MOCK_INTERVIEW_TYPE
        self.session.assert_transition(session.status, SessionStatus.IN_PROGRESS)

        # ── Plan-readiness gate ──────────────────────────────────────────────
        # Block Start while plan-gen is still *in flight* (QUEUED / RUNNING),
        # and refuse it outright when it FAILED. Once the worker terminates:
        #   READY  → real LLM plan, proceed.
        #   FAILED → M1 failed on the configured model AND its cross-provider
        #            fallback. There is no scaffold any more — the candidate
        #            gets the generic "technical issue" 503 (the UI already
        #            shows it off `planFailed` in the status poll; this is the
        #            server-side belt-and-braces).
        #   None   → legacy sessions (no telemetry); let them through.
        plan_in_flight = session.plan_generation_status in (
            PlanGenerationStatus.QUEUED.value,
            PlanGenerationStatus.RUNNING.value,
        )
        if plan_in_flight:
            raise UnprocessableEntityError(
                f"Interview plan is still being prepared (status={session.plan_generation_status}). "
                "Please wait a few seconds and try again."
            )
        if session.plan_generation_status == PlanGenerationStatus.FAILED.value:
            _log(
                logging.WARNING,
                "[Buddy] start refused: plan generation failed on the configured model and its fallback",
                {"sessionId": session.id, "planGenerationError": session.plan_generation_error},
            )
            record_interviewer_unavailable(
                phase="plan",
                callType="m1_domain" if session.interview_type == BUDDY_DOMAIN_INTERVIEW_TYPE else "m1_plan",
            )
            raise ServiceUnavailableError(
                BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE,
                {"reason": BUDDY_INTERVIEWER_UNAVAILABLE_REASON, "phase": "plan"},
            )

        # Local addition (assessment V2-lite): a first start needs the models up and
        # a free interview slot; a candidate coming back is never refused.
        from buddy.assessment.readiness import check_admission
        from buddy.services.buddy.blueprint.sessions import require_open

        require_open(session)
        check_admission(session)

        # ── Re-entry: /start on a session that is already in_progress ────────
        # `assert_transition` treats same-state as a no-op, so a candidate who
        # comes back through the launcher (closed tab, crash, reopened link)
        # reaches this point with status in_progress: BeforeYouBegin re-runs
        # consent and device-check and the Ready screen calls /start again.
        # The first turn already exists for that session, and re-creating it
        # used to fail on `uq_turns_session_seq` AFTER `started_at` had been
        # overwritten — the candidate saw the generic 500 and could never get
        # back in. Resolve the mode once, from the status and the latest
        # interviewer turn, and never re-create what exists (see
        # start_interview_mode.py).
        latest_interviewer_turn = (
            self._find_latest_interviewer_turn(session.id)
            if session.status == SessionStatus.IN_PROGRESS.value
            else None
        )
        mode = resolve_start_interview_mode(session.status, latest_interviewer_turn)

        from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE, CODE_SECTIONS
        from buddy.tech.plan import load_tech_plan
        from buddy.tech.sandbox import Sandbox

        if mode != "resume" and session.interview_type == BUDDY_TECH_INTERVIEW_TYPE:
            plan = load_tech_plan(session_id)
            if any(section["type"] in CODE_SECTIONS for section in plan["sections"]):
                runner = Sandbox()
                languages = runner.readiness()["languages"].values()
                ready = all(languages) if runner.cfg.sandbox == "docker" else any(languages)
                if not ready:
                    raise ServiceUnavailableError(
                        "The coding environment is temporarily unavailable. Please try again.",
                        {"reason": "code_runner_unavailable", "phase": "preflight"},
                    )

        # Local: prime the live evaluator's prompt on the LLM server so the first
        # answer (and the first one after a resume) is not evaluated cold.
        from buddy.services.buddy.brain.evaluator_warm_up import warm_up_evaluator

        if not is_mock:
            warm_up_evaluator(session.interview_type, session.track_challenge_id)
        else:
            from buddy.services.buddy.blueprint import live as blueprint_live

            blueprint_live.stay_awake(session.id)

        # ── First question, BEFORE any side effect ───────────────────────────
        # Resolve the opening turn from the persisted M1 plan before the
        # recording token, the recording warm-up and the status flip, so a
        # session whose plan cannot be loaded is refused cleanly (nothing
        # started, status unchanged, candidate can retry later) rather than
        # left `in_progress` with no first turn. No legacy
        # PromptSelectorService fallback any more.
        # Skipped on a resume: the question on record is what the room must play.
        first_prompt: Optional[dict] = None
        if mode != "resume":
            try:
                start = self._brain_for(session).start(session.id)
                first_prompt = {
                    "promptId": f"brain_{start['stageId']}_primary",
                    "claimId": None,
                    "claimCategory": None,
                    "stage": start["stageId"],
                    "text": start["firstQuestion"],
                    "expectedSignalTypes": [],
                    "followups": [],
                }
            except Exception as err:  # noqa: BLE001
                raise self._to_candidate_facing_error(err, session.id, "start")

        # ── Recording: meeting was created at device-check time. Re-issue token.
        dyte_auth_token = None
        recording_ready = False
        if not is_mock:
            if not session.dyte_meeting_id:
                raise Exception("Dyte meeting not initialized — device check must complete first")
            dyte_auth_token = self._reissue_candidate_dyte_token(session, user_id)
            # Prefer the READY-screen warm-up so the recorder captures the first TTS.
            recording_ready = self._ensure_recording_active(session)
        recording_started = recording_ready or dyte_auth_token is not None

        if mode == "resume" and latest_interviewer_turn is not None:
            _log(
                logging.INFO,
                "[Buddy] /start on an in_progress session — resuming at the latest interviewer turn (nothing re-created)",
                {
                    "sessionId": session.id,
                    "latestTurnId": latest_interviewer_turn.id,
                    "sequenceNum": latest_interviewer_turn.sequence_num,
                    "startedAt": session.started_at,
                },
            )
            self.audit_log.append(
                session.id,
                "candidate",
                user_id,
                "session.interview_resumed",
                {
                    "latestTurnId": latest_interviewer_turn.id,
                    "sequenceNum": latest_interviewer_turn.sequence_num,
                    "recordingReady": recording_ready,
                },
            )
            self.mp.track(
                _buddy_event("INTERVIEW_RESUMED"),
                session.id,
                {
                    "user_id": user_id,
                    "latest_turn_id": latest_interviewer_turn.id,
                    "sequence_num": latest_interviewer_turn.sequence_num,
                    "recording_started": recording_started,
                    "recording_ready": recording_ready,
                    "dyte_meeting_id": session.dyte_meeting_id,
                },
            )
            return {
                "sessionId": session.id,
                "status": session.status,
                "recordingStarted": recording_started,
                "dyteAuthToken": dyte_auth_token,
                "turn": self._to_turn_view(latest_interviewer_turn, is_mock and self._mock_closed(latest_interviewer_turn)),
            }

        if mode == "repair":
            _log(
                logging.WARNING,
                "[Buddy] /start on an in_progress session with no interviewer turn — creating turn #1 without resetting started_at",
                {"sessionId": session.id, "startedAt": session.started_at},
            )

        # A fresh start stamps now; a repair keeps the timestamp the failed
        # attempt already stamped (duration / chapter offsets / sweeper read it).
        started_at = started_at_for_mode(mode, session.started_at, _js_now())
        self._update_session(session.id, {"status": SessionStatus.IN_PROGRESS.value, "started_at": started_at})
        session.status = SessionStatus.IN_PROGRESS.value
        session.started_at = started_at
        # Local addition: record what this interview runs with (kept from the first start).
        from buddy.assessment.manifest import record_start

        if not is_mock:
            record_start(session.id)

        # The opening stage's form-(b) question is the single first turn
        # (greeting + location ask in one); no separate opening_message
        # greeting is seeded.
        turn = self._create_interviewer_turn(session, 1, first_prompt)

        self.audit_log.append(
            session.id,
            "candidate",
            user_id,
            "session.interview_started",
            {"firstPromptId": (first_prompt or {}).get("promptId"), "mode": mode},
        )
        self.mp.track(
            _buddy_event("INTERVIEW_STARTED"),
            session.id,
            {
                "user_id": user_id,
                "recording_started": recording_started,
                "recording_ready": recording_ready,
                "dyte_meeting_id": session.dyte_meeting_id,
                "mode": mode,
            },
        )

        return {
            "sessionId": session.id,
            "status": session.status,
            "recordingStarted": recording_started,
            "dyteAuthToken": dyte_auth_token,
            "turn": self._to_turn_view(turn, False),
        }

    @staticmethod
    def _find_latest_interviewer_turn(session_id: str) -> Optional[BuddyInterviewTurn]:
        """Latest interviewer turn on record, or None before the first one."""
        with db_session() as s:
            return (
                s.execute(
                    select(BuddyInterviewTurn)
                    .where(
                        BuddyInterviewTurn.session_id == session_id,
                        BuddyInterviewTurn.role == TurnRole.INTERVIEWER.value,
                    )
                    .order_by(desc(BuddyInterviewTurn.sequence_num))
                    .limit(1)
                )
                .scalars()
                .first()
            )

    def _reissue_candidate_dyte_token(self, session: BuddyInterviewSession, user_id: int) -> Optional[str]:
        """Re-issues the candidate's recording participant token through the
        shared pipeline (tokens are short-lived; the user is already a
        participant, so this is a pure rejoin). Best-effort: the browser joined
        the meeting with the device-check token and never reads this one (it is
        only stashed in sessionStorage by the Ready screen), and the recording
        is driven by `_ensure_recording_active`, not by this token — so a
        provider hiccup here must not turn into the candidate's generic 500.
        The failure is logged and counted (`media_failure_count{component=
        "recording", stage="token"}`) and the response carries
        `dyteAuthToken: None`, which the DTO has always allowed."""
        try:
            recording = self._initiate_video_recording(session, user_id)
            # `recording.token ?? null`
            return recording.get("token")
        except Exception as err:  # noqa: BLE001
            record_media_failure(component="recording", stage="token", provider="dyte")
            logger.error(
                "[Buddy] could not re-issue the Dyte participant token at /start; continuing without it %s",
                {
                    "sessionId": session.id,
                    "meetingId": session.dyte_meeting_id,
                    "message": str(err),
                },
                exc_info=err,
            )
            return None

    def get_latest_interviewer_turn(self, session_id: str, user_id: int) -> Optional[InterviewTurnView]:
        """Returns the latest interviewer turn for the session — used on
        `/room` mount as the single source of truth for "what question is the
        candidate currently on". Lets the UI recover the correct prompt on
        refresh / cross-tab resume instead of relying on stale sessionStorage.
        Returns None when no interviewer turn has been recorded yet."""
        session = self.session.load_for_candidate(session_id, user_id)
        turn = self._find_latest_interviewer_turn(session.id)
        if turn is None:
            return None
        complete = session.status == SessionStatus.COMPLETED.value or (
            session.interview_type == MOCK_INTERVIEW_TYPE and self._mock_closed(turn)
        )
        return self._to_turn_view(turn, complete)

    @staticmethod
    def _mock_closed(turn: BuddyInterviewTurn) -> bool:
        return turn.prompt_id == "brain_closing_primary"

    def submit_utterance(
        self,
        session_id: str,
        user_id: int,
        audio: dict,
        timing: dict,
        utterance_start: datetime,
        client_transcript: Optional[str] = None,
        continuation: Optional[dict] = None,
    ) -> dict:
        """Candidate-driven utterance submit.

        `audio` = `{"buffer": bytes, "mimeType": str}`; `timing` = the
        TurnTimingPayload dict (`sequenceNum`, `startedAt`, `endedAt`,
        `ttsPlaybackStartedAt`, `ttsPlaybackEndedAt`,
        `candidateResponseStartedAt` — ISO strings); `continuation` =
        `{"supersedesAnswerToTurnId": str}`.

        Hosted: the browser obtains its live transcript directly from
        Cartesia's Auto-STT WebSocket and posts the final text as
        `clientTranscript`. Locally the server transcribes the attached audio
        with faster-whisper when enabled (preferred), else trusts the client
        transcript (browser SpeechRecognition). Audio bytes are stored
        fire-and-forget after the response — never on the hot path.

        Returns `{transcript, nextTurn, supersededPreviousAnswer}` — the
        transcript that drove brain.advance and the next interviewer turn so
        the UI can render the sidebar."""
        t_start = _now_ms()
        t_prev = [t_start]

        def mark(step: str, extra: Optional[dict] = None) -> None:
            now = _now_ms()
            _log(
                logging.INFO,
                f"[utterance-perf] {step}",
                {"step": step, "ms": now - t_prev[0], "sinceStart": now - t_start, "sessionId": session_id, **(extra or {})},
            )
            t_prev[0] = now

        buffer: bytes = audio.get("buffer") or b""
        mime_type: str = audio.get("mimeType") or ""

        session = self.session.load_for_candidate(session_id, user_id)
        mark(
            "submitUtterance.loadSession",
            {
                "audioBytes": len(buffer),
                "mimeType": mime_type,
                "hasClientTranscript": bool(js_trim(client_transcript or "")),
            },
        )
        if session.status != SessionStatus.IN_PROGRESS.value:
            raise UnprocessableEntityError(f"Cannot submit a turn while session is {session.status}")
        if len(buffer) == 0:
            raise BadRequestError("Audio payload is empty")
        reconnect.resume(session)  # an answer means they are here (a second tab closed, say)
        if session.interview_type == MOCK_INTERVIEW_TYPE:
            ends_at = deadline(session)
            if ends_at is not None and utterance_start >= ends_at:
                self.complete_interview(session_id, user_id)
                return {"transcript": "", "nextTurn": None, "supersededPreviousAnswer": False}

        # Hot path: the browser already has a finalised transcript (hosted:
        # the Cartesia turn.end event; locally: browser SpeechRecognition).
        # When server STT (faster-whisper) is enabled locally it is preferred;
        # when it is disabled/unavailable/failed we trust whatever the client
        # sent. Empty transcript still flows through so brain.advance can
        # classify silence.
        transcript = js_trim(client_transcript) if client_transcript is not None else ""
        transcript_source = "client"
        server_stt = None
        # Local: names this candidate is likely to say (from the plan), so a
        # small Whisper model spells them right. None unless
        # BUDDY_WHISPER_VOCABULARY is on; the call below is unchanged then.
        vocabulary = vocabulary_for_session(session.id)
        stt = speech_for_session(self.stt, session.id)
        try:
            # Local: usually already recognised while the candidate paused.
            if timing.get("captureId") and early_transcript_enabled(stt):
                server_stt = early_transcripts.finish(
                    stt, session.id, timing.get("captureId"), timing.get("earlySeq"), buffer, vocabulary
                )
            if server_stt is None:
                server_stt = (
                    stt.transcribe(buffer, mime_type, hotwords=vocabulary)
                    if vocabulary
                    else stt.transcribe(buffer, mime_type)
                )
        except Exception as err:  # noqa: BLE001 - STT must never fail the turn
            _log(logging.WARNING, "[BuddyStt] server transcription raised; using the client transcript", {"error": str(err)})
        if server_stt is not None:
            server_text = (server_stt.get("text") or "").strip()
            # An empty server transcript only wins when the client heard
            # nothing either — otherwise a decode hiccup would erase an answer.
            if server_text or not transcript:
                transcript = server_text
                transcript_source = server_stt.get("provider") or "whisper"
        mark(
            "submitUtterance.transcriptReceived",
            {
                "transcriptLen": len(transcript),
                "transcriptSource": transcript_source,
                "sttLatencyMs": (server_stt or {}).get("latencyMs"),
                "vocabularyHint": bool(vocabulary),
                "continuation": bool(continuation),
            },
        )

        # Answer continuation: the candidate resumed after the recogniser ended
        # the turn, so this payload is the SECOND half of an answer we already
        # advanced on. Roll that advance back and fold the first half in, so
        # the brain evaluates the whole answer once — never the two halves as
        # two turns. Falls through to a normal submit when a rollback is not
        # possible (nothing to roll back, the interview moved on, no snapshot).
        candidate_started_at_from_previous: Optional[datetime] = None
        superseded_previous_answer = False
        supersedes_turn_id = (continuation or {}).get("supersedesAnswerToTurnId")
        is_mock = session.interview_type == MOCK_INTERVIEW_TYPE
        if supersedes_turn_id and not is_mock:
            rolled_back = self._supersede_previous_answer(session, user_id, supersedes_turn_id)
            if rolled_back:
                transcript = merge_continuation_transcript(rolled_back["previousTranscript"], transcript)
                candidate_started_at_from_previous = rolled_back["previousCandidateStartedAt"]
                superseded_previous_answer = True
            mark(
                "submitUtterance.continuation",
                {"supersededPreviousAnswer": superseded_previous_answer, "mergedTranscriptLen": len(transcript)},
            )

        candidate_started_at = candidate_started_at_from_previous
        if candidate_started_at is None:
            # The answer started when the candidate first spoke — on a
            # continuation, the timestamp the rolled-back half-answer carried.
            if timing.get("candidateResponseStartedAt"):
                candidate_started_at = _parse_client_date(timing.get("candidateResponseStartedAt"))
            elif timing.get("startedAt"):
                candidate_started_at = _parse_client_date(timing.get("startedAt"))

        result = self._advance_turn(
            session,
            {
                "transcriptText": transcript,
                "utteranceStart": utterance_start,
                "candidateStartedAt": candidate_started_at,
                "candidateEndedAt": _parse_client_date(timing.get("endedAt")) or _js_now(),
                "ttsPlaybackStartedAt": _parse_client_date(timing.get("ttsPlaybackStartedAt")),
                "ttsPlaybackEndedAt": _parse_client_date(timing.get("ttsPlaybackEndedAt")),
                "answersTurnId": timing.get("answersTurnId"),
                "clientAcknowledged": bool(timing.get("clientAcknowledged")),
                "heardText": timing.get("heardText"),
                "continuation": superseded_previous_answer,
                **({"mockSupersedesTurnId": supersedes_turn_id} if is_mock and supersedes_turn_id else {}),
            },
        )
        transcript = result.get("transcript", transcript)
        superseded_previous_answer = result.get("supersededPreviousAnswer", superseded_previous_answer)
        mark("submitUtterance.advanceTurnTotal", {"nextTurnPresent": result["nextTurn"] is not None})
        if result.get("duplicate"):
            # A resubmitted answer: nothing was recorded, so no audio or timing either.
            return {"transcript": transcript, "nextTurn": result["nextTurn"], "supersededPreviousAnswer": False,
                    "duplicate": True}

        # Fire-and-forget: store the raw audio blob in the background and patch
        # the candidate turn's `audio_gcs_path` so reviewers can replay the
        # original recording. We never block the candidate response on it.
        candidate_turn_id = result["candidateTurnId"]

        def _upload_audio() -> None:
            audio_path = f"{session.id}/utterances/{_now_ms()}-{uuid.uuid4()}.{extension_for_mime(mime_type)}"
            self.media.upload_buffer(audio_path, buffer, mime_type)
            # Patch the turn THIS submission created, by id — never "the latest
            # candidate turn". An answer continuation can delete this turn and
            # insert the merged one before a slow upload lands; matching by id
            # means a superseded half-answer's recording can never attach to
            # the merged turn (the update simply touches zero rows), and the
            # merged submission attaches the full recording to its own turn.
            with db_session() as s:
                s.query(BuddyInterviewTurn).filter(
                    BuddyInterviewTurn.id == candidate_turn_id,
                    BuddyInterviewTurn.audio_gcs_path.is_(None),
                ).update({"audio_gcs_path": audio_path}, synchronize_session=False)

        threading.Thread(target=lambda: self._safe(_upload_audio), daemon=True).start()

        # Local-only: the server's share of the silence before this reply
        # (speech recognition + model), for the per-reply audio timing view.
        next_turn_id = (result.get("nextTurn") or {}).get("turnId")
        if next_turn_id:
            server_total_ms = int((utc_now() - utterance_start).total_seconds() * 1000)

            def _record_timing() -> None:
                from buddy.services.buddy.local_turn_timing_service import record_server_timing

                record_server_timing(
                    session.id,
                    next_turn_id,
                    candidate_turn_id=candidate_turn_id,
                    transcript_source=transcript_source,
                    answer_audio_seconds=(server_stt or {}).get("audioSeconds"),
                    stt_latency_ms=(server_stt or {}).get("latencyMs"),
                    server_total_ms=server_total_ms,
                )

            threading.Thread(target=lambda: self._safe(_record_timing), daemon=True).start()

        mark("submitUtterance.done")
        return {
            "transcript": transcript,
            "nextTurn": result["nextTurn"],
            "supersededPreviousAnswer": superseded_previous_answer,
        }

    def _supersede_previous_answer(
        self, session: BuddyInterviewSession, user_id: int, interviewer_turn_id: str
    ) -> Optional[dict]:
        """Rolls back the advance that consumed the previous answer to
        `interviewer_turn_id`, so the merged answer can be advanced in its
        place: deletes the half-answer candidate turn (and its evaluation),
        deletes the question the brain generated from it — the candidate never
        heard it — and puts the brain state back to the snapshot taken before
        that advance.

        Returns `{previousTranscript, previousCandidateStartedAt}`, or None when
        no rollback is possible. None is never an error for the candidate: the
        caller then submits normally, which is exactly the pre-continuation
        behaviour (no regression, just no improvement for that one turn), and
        the reason is in the log and the audit trail."""
        recent = self._find_recent_turns(session.id, 8)
        plan = plan_answer_supersede(recent, interviewer_turn_id)
        if plan["ok"] is False:
            _log(
                logging.WARNING,
                "[BuddyContinuation] cannot roll back the previous answer; submitting as a new turn",
                {"sessionId": session.id, "interviewerTurnId": interviewer_turn_id, "reason": plan["reason"]},
            )
            self.audit_log.append(
                session.id,
                "candidate",
                user_id,
                "turn.continuation_not_applied",
                {"interviewerTurnId": interviewer_turn_id, "reason": plan["reason"]},
            )
            return None
        candidate_turn = plan["candidateTurn"]
        generated_interviewer_turn = plan["generatedInterviewerTurn"]

        snapshot: Optional[BuddyTurnStateSnapshot] = None
        try:
            with db_session() as s:
                snapshot = (
                    s.execute(
                        select(BuddyTurnStateSnapshot).where(BuddyTurnStateSnapshot.candidate_turn_id == candidate_turn.id)
                    )
                    .scalars()
                    .first()
                )
        except Exception as err:  # noqa: BLE001
            # Most likely the table does not exist yet (migrations are applied
            # by hand) — same outcome as no snapshot, handled just below.
            _log(
                logging.WARNING,
                "[BuddyContinuation] could not read the pre-advance state snapshot",
                {"sessionId": session.id, "message": str(err)},
            )
        restore = restorable_state_columns(snapshot.state_json) if snapshot is not None else None
        if not restore:
            _log(
                logging.WARNING,
                "[BuddyContinuation] no pre-advance state snapshot for the previous answer; submitting as a new turn",
                {"sessionId": session.id, "candidateTurnId": candidate_turn.id},
            )
            self.audit_log.append(
                session.id,
                "candidate",
                user_id,
                "turn.continuation_not_applied",
                {"interviewerTurnId": interviewer_turn_id, "reason": "no_state_snapshot"},
            )
            return None

        with db_session() as s:
            # Explicit child deletes rather than trusting FK cascades, so the
            # rollback is complete even on a schema created without them.
            s.query(BuddyTurnEvaluation).filter(BuddyTurnEvaluation.turn_id == candidate_turn.id).delete(
                synchronize_session=False
            )
            s.query(BuddyTurnStateSnapshot).filter(
                BuddyTurnStateSnapshot.candidate_turn_id == candidate_turn.id
            ).delete(synchronize_session=False)
            if generated_interviewer_turn is not None:
                s.query(BuddyInterviewTurn).filter(BuddyInterviewTurn.id == generated_interviewer_turn.id).delete(
                    synchronize_session=False
                )
            s.query(BuddyInterviewTurn).filter(BuddyInterviewTurn.id == candidate_turn.id).delete(
                synchronize_session=False
            )
            # Load + save (not a bare UPDATE) so JSON columns go through the
            # entity metadata and `updated_at` moves.
            state_row = (
                s.execute(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session.id))
                .scalars()
                .first()
            )
            if state_row is None:
                raise Exception(f"brain state row missing for session {session.id}")
            for field, value in restore.items():
                setattr(state_row, state_attr_name(field), value)

        _log(
            logging.INFO,
            "[BuddyContinuation] rolled back the previous answer; re-advancing on the full answer",
            {
                "sessionId": session.id,
                "interviewerTurnId": interviewer_turn_id,
                "supersededCandidateTurnId": candidate_turn.id,
                "unaskedInterviewerTurnId": generated_interviewer_turn.id if generated_interviewer_turn else None,
                "previousTranscriptLen": len(candidate_turn.content_text or ""),
            },
        )
        self.audit_log.append(
            session.id,
            "candidate",
            user_id,
            "turn.answer_continued",
            {
                "interviewerTurnId": interviewer_turn_id,
                "supersededCandidateTurnId": candidate_turn.id,
                "previousTranscript": candidate_turn.content_text,
                "unaskedInterviewerTurnId": generated_interviewer_turn.id if generated_interviewer_turn else None,
                "unaskedQuestionText": generated_interviewer_turn.content_text if generated_interviewer_turn else None,
            },
        )

        return {
            "previousTranscript": candidate_turn.content_text,
            "previousCandidateStartedAt": candidate_turn.candidate_response_started_at or candidate_turn.started_at,
        }

    def _save_state_snapshot(self, session_id: str, candidate_turn_id: str, state_json: dict) -> None:
        """Best-effort by design: the snapshot only enables a later rollback,
        so a failure here must never fail the candidate's turn. The one
        expected failure is the table not existing yet (migrations are applied
        by hand); continuation then degrades to treating resumed speech as a
        new answer."""
        try:
            with db_session() as s:
                s.add(
                    BuddyTurnStateSnapshot(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        candidate_turn_id=candidate_turn_id,
                        state_json=state_json,
                    )
                )
        except Exception as err:  # noqa: BLE001
            _log(
                logging.WARNING,
                "[BuddyContinuation] could not save the pre-advance state snapshot; a continuation of this answer will not be able to roll back",
                {"sessionId": session_id, "candidateTurnId": candidate_turn_id, "message": str(err)},
            )

    def submit_turn(self, session_id: str, user_id: int, transcript_text: Optional[str], timing: dict) -> dict:
        """Manual fallback used when the candidate UI is in a degraded state (no
        audio, just text + timing). Same effect as `submit_utterance` minus the
        audio upload. Accepts:
         - `transcript_text` — caller-supplied transcript (may be empty)
         - TTS playback timing → written onto the **interviewer** turn
         - candidate response timing → written onto the **candidate** turn
        Returns `{nextTurn}` (the internal `candidateTurnId` is also present)."""
        session = self.session.load_for_candidate(session_id, user_id)
        if session.status != SessionStatus.IN_PROGRESS.value:
            raise UnprocessableEntityError(f"Cannot submit a turn while session is {session.status}")
        reconnect.resume(session)
        return self._advance_turn(
            session,
            {
                "transcriptText": transcript_text,
                "utteranceStart": _js_now(),
                "candidateStartedAt": _parse_client_date(timing.get("candidateResponseStartedAt")),
                "candidateEndedAt": _parse_client_date(timing.get("endedAt")) or _js_now(),
                "ttsPlaybackStartedAt": _parse_client_date(timing.get("ttsPlaybackStartedAt")),
                "ttsPlaybackEndedAt": _parse_client_date(timing.get("ttsPlaybackEndedAt")),
                "answersTurnId": timing.get("answersTurnId"),
                "clientAcknowledged": bool(timing.get("clientAcknowledged")),
                "heardText": timing.get("heardText"),
            },
        )

    def _advance_turn(self, session: BuddyInterviewSession, input: dict) -> dict:
        """Improved mode: one answer advances the interview once (offline_plan 1.5).

        Advances for a session run one at a time, and an answer that names the
        question it answers (`answersTurnId`) is only taken if that question is
        still the open one. A resubmit (reload, network retry, double click)
        gets the current question back instead of advancing a second time. The
        answer-continuation path ("kept talking") is left alone."""
        from buddy.locks import LockTimeout, held

        try:
            lock = held(f"session-advance:{session.id}", wait_s=120, lease_s=300)
            lock.__enter__()
        except LockTimeout as err:
            raise UnprocessableEntityError("Another answer for this session is still being processed") from err
        try:
            answers_turn_id = input.get("answersTurnId")
            recent_turns = None
            if session.interview_type == MOCK_INTERVIEW_TYPE:
                session = self.session.load_for_candidate(session.id, session.user_id)
                if session.status != SessionStatus.IN_PROGRESS.value:
                    raise UnprocessableEntityError(f"Cannot submit a turn while session is {session.status}")
                ends_at = deadline(session)
                if ends_at is not None and input["utteranceStart"] >= ends_at:
                    self._complete_interview(session, session.user_id)
                    return {"nextTurn": None, "candidateTurnId": None, "duplicate": True}
                # Finish and timeout use this same lock. Keep both the rollback
                # and the merged answer under it so feedback sees a complete turn.
                supersedes = input.get("mockSupersedesTurnId")
                if supersedes:
                    rolled_back = self._supersede_previous_answer(session, session.user_id, supersedes)
                    if rolled_back:
                        transcript = merge_continuation_transcript(
                            rolled_back["previousTranscript"], input["transcriptText"],
                        )
                        result = self._advance_turn_once(session, {
                            **input, "transcriptText": transcript,
                            "candidateStartedAt": rolled_back["previousCandidateStartedAt"] or input["candidateStartedAt"],
                            "continuation": True,
                        })
                        return {**result, "transcript": transcript, "supersededPreviousAnswer": True}
                recent_turns = self._find_recent_turns(session.id, 6)
                latest = next((turn for turn in recent_turns if turn.role == TurnRole.INTERVIEWER.value), None)
                if latest is not None and self._mock_closed(latest):
                    return {"nextTurn": self._to_turn_view(latest, True), "candidateTurnId": None, "duplicate": True}
            if answers_turn_id and not input.get("continuation"):
                if recent_turns is None:
                    latest = next((t for t in self._find_recent_turns(session.id, 4)
                                   if t.role == TurnRole.INTERVIEWER.value), None)
                if latest is not None and latest.id != answers_turn_id:
                    _log(logging.WARNING, "[BuddyOrchestrator] answer to a question already answered; not advancing",
                         {"sessionId": session.id, "answersTurnId": answers_turn_id, "openTurnId": latest.id})
                    return {"nextTurn": self._to_turn_view(latest, False), "candidateTurnId": None, "duplicate": True}
            if recent_turns is not None:
                return self._advance_turn_once(session, input, recent_turns)
            return self._advance_turn_once(session, input)
        finally:
            lock.__exit__(None, None, None)

    def _advance_turn_once(
        self, session: BuddyInterviewSession, input: dict, recent_turns: list[BuddyInterviewTurn] | None = None,
    ) -> dict:
        """Core turn-advancement. Writes TTS playback timing onto the preceding
        interviewer turn and response timing onto the new candidate turn — per
        the `alan_interview_turns` schema contract (design §4.4).

        Returns `{nextTurn, candidateTurnId}` — `candidateTurnId` is the
        candidate turn this advance inserted (the row its audio belongs to)."""
        t_start = _now_ms()
        t_prev = [t_start]

        def mark(step: str, extra: Optional[dict] = None) -> None:
            now = _now_ms()
            _log(
                logging.INFO,
                f"[utterance-perf] {step}",
                {"step": step, "ms": now - t_prev[0], "sinceStart": now - t_start, "sessionId": session.id, **(extra or {})},
            )
            t_prev[0] = now

        # Fetch recent turns (DESC, take 6 — covers the conversation tail used
        # by brain.build_compact_context AND surfaces the latest interviewer
        # turn for TTS-timing merge) + brain plan + brain state.
        try:
            brain = self._brain_for(session)
            recent_turns_desc = recent_turns if recent_turns is not None else self._find_recent_turns(session.id, 6)
            brain_preloaded = brain.preload(session.id)
        except Exception as err:  # noqa: BLE001
            # A session without a usable plan cannot take a turn; nothing has
            # been written for this utterance yet.
            record_turn(outcome="failure", durationMs=_now_ms() - t_start)
            raise self._to_candidate_facing_error(err, session.id, "turn")
        last_interviewer_turn = next(
            (t for t in recent_turns_desc if t.role == TurnRole.INTERVIEWER.value),
            None,
        )
        mark(
            "advanceTurn.loadRecentTurnsPlanStateParallel",
            {"recentTurnsFetched": len(recent_turns_desc), "lastInterviewerTurnPresent": last_interviewer_turn is not None},
        )
        # Taken BEFORE brain.advance(): the brain mutates this state object in
        # place and returns the same object as its persist payload. Written out
        # once the advance commits, so an answer continuation can roll it back.
        state_before = snapshot_interview_state(brain_preloaded["state"])

        tts_playback_started_at: Optional[datetime] = input.get("ttsPlaybackStartedAt")
        tts_playback_ended_at: Optional[datetime] = input.get("ttsPlaybackEndedAt")
        candidate_started_at: Optional[datetime] = input.get("candidateStartedAt")
        candidate_ended_at: datetime = input["candidateEndedAt"]

        # Merge TTS playback timing onto the interviewer turn (not the
        # candidate turn — the TTS audio belongs to the question, not the
        # answer). The mutation is in-memory only; the UPDATE fires inside the
        # consolidated persist transaction at the end of this method so it
        # shares one BEGIN/COMMIT with every other write on the hot path.
        merged_interviewer_turn = (
            last_interviewer_turn
            if last_interviewer_turn is not None and (tts_playback_started_at or tts_playback_ended_at)
            else None
        )
        if merged_interviewer_turn is not None:
            if tts_playback_started_at:
                merged_interviewer_turn.tts_playback_started_at = tts_playback_started_at
            if tts_playback_ended_at:
                merged_interviewer_turn.tts_playback_ended_at = tts_playback_ended_at
            if tts_playback_started_at and tts_playback_ended_at:
                merged_interviewer_turn.tts_delivery_ms = max(
                    0, _ms(tts_playback_ended_at) - _ms(tts_playback_started_at)
                )

        if self._number_from_max_sequence(session):
            # B5: number from the session's highest turn, not the last
            # interviewer turn. A silence hold (and every Buddy Tech silent reply
            # or policy turn) breaks the strict interviewer/candidate
            # alternation, so "last interviewer + 1" can reuse a number that a
            # candidate turn already holds and fail on uq_turns_session_seq.
            candidate_seq = self._max_sequence_num(session.id, recent_turns_desc) + 1
        else:
            candidate_seq = (last_interviewer_turn.sequence_num if last_interviewer_turn is not None else 0) + 1
        answer_duration_ms = (
            max(0, _ms(candidate_ended_at) - _ms(candidate_started_at)) if candidate_started_at else None
        )
        response_start_latency_ms = (
            max(0, _ms(candidate_started_at) - _ms(tts_playback_ended_at))
            if tts_playback_ended_at and candidate_started_at
            else None
        )
        # Candidate turn is built in memory with an explicit UUID. NOT saved
        # here — the consolidated persist transaction below inserts it.
        candidate_turn = BuddyInterviewTurn(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence_num=candidate_seq,
            role=TurnRole.CANDIDATE.value,
            content_text=input.get("transcriptText"),
            started_at=candidate_started_at,
            ended_at=candidate_ended_at,
            candidate_response_started_at=candidate_started_at,
            response_start_latency_ms=response_start_latency_ms,
            answer_duration_ms=answer_duration_ms,
        )

        brain_processing_start = _now_ms()

        # Brain hot-path: M4 evaluator + plan-driven next-question selection.
        # brain.advance() returns a `persist` payload (eval row, state,
        # candidate turn with classification mutated) WITHOUT writing to the
        # DB. The orchestrator runs one consolidated transaction that wraps:
        #   - UPDATE previous interviewer turn (TTS timing, if any)
        #   - INSERT candidate turn
        #   - INSERT eval row (if any)
        #   - UPDATE state
        #   - INSERT next interviewer turn (if any)
        next_prompt: Optional[dict] = None
        next_interviewer_turn: Optional[BuddyInterviewTurn] = None
        # Meta-gate pause flag + terminal-turn flag from brain.advance;
        # surfaced on the returned turn view.
        is_wait_flag = False
        interview_complete = False
        try:
            brain_result = brain.advance(
                {
                    "sessionId": session.id,
                    "session": session,
                    "candidateTurn": candidate_turn,
                    "lastInterviewerTurn": last_interviewer_turn,
                    "preloadedPlan": brain_preloaded["plan"],
                    "preloadedState": brain_preloaded["state"],
                    # Snapshot taken BEFORE candidate_turn was created; brain
                    # prepends candidate_turn itself when assembling the tail.
                    "preloadedRecentTurns": recent_turns_desc,
                    "clientAcknowledged": bool(input.get("clientAcknowledged")),
                    "heardText": input.get("heardText"),
                }
            )
            # Record before the persist txn so the INSERT includes the duration.
            candidate_turn.brain_processing_duration_ms = _now_ms() - brain_processing_start
            mark(
                "advanceTurn.brain.advance",
                {
                    "branchFired": brain_result.get("branchFired"),
                    "dynamic": brain_result.get("dynamic"),
                    "nextStageId": brain_result.get("nextStageId"),
                    "classification": _status_value(brain_result.get("classification")),
                },
            )
            is_wait_flag = bool(brain_result.get("isWait"))
            interview_complete = bool(brain_result.get("interviewComplete"))

            next_stage_id = brain_result.get("nextStageId")
            branch_fired = brain_result.get("branchFired")
            if brain_result.get("nextQuestion") and next_stage_id:
                if branch_fired == "dynamic":
                    prompt_id = f"brain_{next_stage_id}_dynamic"
                elif branch_fired:
                    prompt_id = f"brain_{next_stage_id}_{branch_fired}"
                else:
                    prompt_id = f"brain_{next_stage_id}_primary"
                next_prompt = {
                    "promptId": prompt_id,
                    "claimId": None,
                    "claimCategory": None,
                    "stage": next_stage_id,
                    "text": brain_result["nextQuestion"],
                    "expectedSignalTypes": [],
                    "followups": [],
                }
                next_interviewer_turn = self._build_interviewer_turn_entity(
                    session, candidate_seq + 1, next_prompt, input.get("utteranceStart")
                )

            persist = brain_result["persist"]
            eval_row = persist.get("evalRow")
            state = persist["state"]

            # ── Consolidated persist transaction ─────────────────────────────
            inserted_fresh = True
            try:
                with db_session() as s:
                    if merged_interviewer_turn is not None:
                        s.merge(merged_interviewer_turn)
                    s.add(candidate_turn)
                    s.flush()
                    if eval_row is not None:
                        s.add(eval_row)
                        s.flush()
                    s.merge(state)
                    if next_interviewer_turn is not None:
                        s.add(next_interviewer_turn)
                        s.flush()
            except IntegrityError as tx_err:
                # TS: `err.code === 'ER_DUP_ENTRY' && evalRow !== null` — a
                # unique-key violation only, not any integrity error.
                is_dup_eval_row = _is_duplicate_key_error(tx_err) and eval_row is not None
                if is_dup_eval_row:
                    # Replay/retry path: eval row for this turn already exists.
                    # The candidate turn and (if present) next interviewer turn
                    # also already exist (uq_turns_session_seq) — retry the txn
                    # omitting those + the eval row so only state + TTS-timing
                    # UPDATE land.
                    inserted_fresh = False
                    try:
                        with db_session() as s:
                            if merged_interviewer_turn is not None:
                                s.merge(merged_interviewer_turn)
                            s.merge(state)
                        _log(
                            logging.WARNING,
                            "[Buddy] duplicate eval row on retry; state+TTS persisted, INSERTs skipped",
                            {"sessionId": session.id, "turnId": candidate_turn.id},
                        )
                    except Exception as retry_err:
                        logger.error(
                            "[Buddy] consolidated persist retry failed after dup-eval %s",
                            {"sessionId": session.id, "turnId": candidate_turn.id},
                            exc_info=retry_err,
                        )
                        raise
                else:
                    raise tx_err
            mark(
                "advanceTurn.persistAllWritesTransaction",
                {
                    "branchFired": branch_fired,
                    "nextStageId": next_stage_id,
                    "dynamic": brain_result.get("dynamic"),
                    "evalRowPresent": eval_row is not None,
                    "mergedInterviewer": merged_interviewer_turn is not None,
                    "nextInterviewerTurnPresent": next_interviewer_turn is not None,
                },
            )
            # A replayed turn already has its snapshot from the first attempt.
            if inserted_fresh:
                self._save_state_snapshot(session.id, candidate_turn.id, state_before)
                mark("advanceTurn.saveStateSnapshot")
        except Exception as err:  # noqa: BLE001
            # No legacy classification + static prompt selector behind this any
            # more. A brain failure here means M4 (or the dynamic follow-up) was
            # unavailable on the configured model AND its cross-provider
            # fallback, or the plan could not be used. The hot path deferred
            # every write, so nothing is persisted for this utterance; the
            # candidate is told we have a technical issue (503) and the UI ends
            # the interview. Any other error (e.g. the persist transaction)
            # propagates unchanged.
            record_turn(outcome="failure", durationMs=_now_ms() - t_start)
            raise self._to_candidate_facing_error(err, session.id, "turn")

        self.mp.track(
            _buddy_event("TURN_COMPLETED"),
            session.id,
            {
                "turn_number": candidate_turn.sequence_num,
                "classification": candidate_turn.answer_classification,
                "answer_duration_ms": candidate_turn.answer_duration_ms,
            },
        )

        if next_prompt is None and brain_result.get("silent") and last_interviewer_turn is not None:
            # Buddy Tech: the candidate is narrating while they code and nothing
            # needs saying. The question in front of them is unchanged, so hand
            # the same interviewer turn back flagged `silent`; the UI keeps
            # listening without speaking. (`nextTurn: None` would end the room.)
            view = self._to_turn_view(last_interviewer_turn, False)
            view["silent"] = True
            mark("advanceTurn.silentDone")
            record_turn(outcome="success", durationMs=_now_ms() - t_start)
            return {"nextTurn": view, "candidateTurnId": candidate_turn.id}

        if next_prompt is None:
            mark("advanceTurn.noNextPromptDone")
            record_turn(outcome="success", durationMs=_now_ms() - t_start)
            out: dict[str, Any] = {"nextTurn": None, "candidateTurnId": candidate_turn.id}
            if is_wait_flag and not interview_complete:
                # Local addition. The brain is HOLDING: the candidate answered,
                # asked for a moment, and this turn was silence, so there is
                # deliberately nothing to say yet (the queued question is spoken
                # when they speak again). Without this flag the caller cannot
                # tell a hold from the end of the interview.
                out["isWait"] = True
            return out

        # The next interviewer turn was inserted inside the consolidated
        # transaction above, so `next_interviewer_turn` is the in-memory entity
        # we built; the saving path below is only a guard for a prompt that was
        # produced without a prebuilt entity.
        if next_interviewer_turn is not None:
            interviewer_turn = next_interviewer_turn
        else:
            interviewer_turn = self._create_interviewer_turn(
                session, candidate_seq + 1, next_prompt, input.get("utteranceStart")
            )
            mark("advanceTurn.createInterviewerTurn")
        view = self._to_turn_view(interviewer_turn, interview_complete)
        view["isWait"] = is_wait_flag
        mark(
            "advanceTurn.toTurnViewSigned",
            {
                "ttsAudioUrlPresent": view["ttsAudioUrl"] is not None,
                "isWait": is_wait_flag,
                "interviewComplete": interview_complete,
            },
        )
        record_turn(outcome="success", durationMs=_now_ms() - t_start)
        return {"nextTurn": view, "candidateTurnId": candidate_turn.id}

    def _to_candidate_facing_error(self, err: BaseException, session_id: str, phase: str) -> BaseException:
        """Map a brain-side "interviewer unavailable" failure (LLM down on the
        configured model AND its fallback, or no usable plan) to the one
        generic 503 the candidate UI knows how to render. The real cause stays
        in the server log and in `alan_llm_calls`; nothing technical crosses to
        the browser. Any other error is returned unchanged so it keeps its own
        status code / handling."""
        if not is_interviewer_unavailable_error(err):
            return err
        from buddy.services.buddy.constants import (
            BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE,
            BUDDY_INTERVIEWER_UNAVAILABLE_REASON,
        )

        is_brain_unavailable = isinstance(err, BrainUnavailableError)
        logger.error(
            "[Buddy] interviewer unavailable — refusing the candidate request with the generic 503 %s",
            {
                "sessionId": session_id,
                "phase": phase,
                **(
                    {"callType": err.call_type, "attempts": [vars(a) for a in err.attempts]}  # type: ignore[attr-defined]
                    if is_brain_unavailable
                    else {}
                ),
            },
            exc_info=err,
        )
        self.mp.track(
            _buddy_event("INTERVIEWER_UNAVAILABLE"),
            session_id,
            {
                "phase": phase,
                **(
                    {
                        "call_type": err.call_type,  # type: ignore[attr-defined]
                        "models_tried": [a.model for a in err.attempts],  # type: ignore[attr-defined]
                    }
                    if is_brain_unavailable
                    else {"reason": type(err).__name__}
                ),
            },
        )
        record_interviewer_unavailable(
            phase=phase,
            callType=err.call_type if is_brain_unavailable else type(err).__name__,  # type: ignore[attr-defined]
        )
        unavailable = ServiceUnavailableError(
            BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE,
            {"reason": BUDDY_INTERVIEWER_UNAVAILABLE_REASON, "phase": phase},
        )
        unavailable.__cause__ = err
        return unavailable

    def complete_interview(self, session_id: str, user_id: int) -> dict:
        """Returns `{sessionId, status}`."""
        session = self.session.load_for_candidate(session_id, user_id)
        if session.interview_type == MOCK_INTERVIEW_TYPE:
            from buddy.locks import held

            with held(f"session-advance:{session_id}", wait_s=120, lease_s=300):
                session = self.session.load_for_candidate(session_id, user_id)
                if session.status in (SessionStatus.PROCESSING.value, SessionStatus.COMPLETED.value):
                    return {"sessionId": session_id, "status": session.status}
                return self._complete_interview(session, user_id)
        return self._complete_interview(session, user_id)

    def _complete_interview(self, session: BuddyInterviewSession, user_id: int) -> dict:
        session_id = session.id
        self.session.assert_transition(session.status, SessionStatus.PROCESSING)

        def _stop() -> None:
            if session.dyte_meeting_id:
                self.dyte.stop_recording(session.dyte_meeting_id)

        self._safe(_stop)

        completed_at = _js_now()
        if session.started_at:
            effective_end = completed_at
            if session.interview_type == MOCK_INTERVIEW_TYPE:
                effective_end = min(completed_at, deadline(session) or completed_at)
            # Math.round semantics (half toward +inf), not Python's banker's rounding.
            duration_seconds: Optional[int] = max(
                0, js_round((_ms(effective_end) - _ms(session.started_at)) / 1000) - (session.paused_seconds or 0)
            )
        else:
            duration_seconds = session.duration_seconds

        values: dict[str, Any] = {"status": SessionStatus.PROCESSING.value, "completed_at": completed_at}
        if duration_seconds is not None:
            values["duration_seconds"] = duration_seconds
        is_mock = session.interview_type == MOCK_INTERVIEW_TYPE
        if is_mock:
            with db_session() as s:
                s.query(BuddyInterviewSession).filter_by(id=session_id).update(values)
                enqueue_feedback(s, session_id)
        else:
            self._update_session(session_id, values)
        session.status = SessionStatus.PROCESSING.value
        session.completed_at = completed_at
        if duration_seconds is not None:
            session.duration_seconds = duration_seconds
        self.prompts.invalidate(session.id)
        self.audit_log.append(session.id, "candidate", user_id, "session.interview_completed")
        self.mp.track(
            _buddy_event("INTERVIEW_COMPLETED"),
            session.id,
            {"user_id": user_id, "duration_seconds": session.duration_seconds},
        )
        # T034 — kick off the post-session pipeline. Non-blocking; locally the
        # in-process queue (`buddy.queues`) consumes `alan-post-session-job-queue`.
        if not is_mock:
            self.post_session.enqueue(session.id)
        return {"sessionId": session.id, "status": session.status}

    def leave_interview(self, session_id: str, user_id: int, reason: str = "candidate_left") -> dict:
        """Candidate-initiated mid-interview exit (VE-5042). Fired by the
        browser's tab-close / `pagehide` beacon when a developer leaves without
        finishing. Transitions an `in_progress` session to `abandoned` so it
        stops lingering in `in_progress` forever, and tears down the recording
        (mirroring the `complete` teardown so we don't leak a running one).

        Scope: only `in_progress` sessions are abandoned. Any other status is a
        safe no-op — the same beacon also fires during the normal completion
        navigation, so we must never clobber a session that has already moved
        to `processing`/`completed` (or any other state). Idempotent: a second
        call on an already-abandoned session no-ops too.

        Local addition: reason `disconnected` (the page was closed or reloaded,
        not the Leave button) pauses the interview instead; see `reconnect`.

        Returns `{sessionId, status, abandoned}`."""
        session = self.session.load_for_candidate(session_id, user_id)
        _log(
            logging.INFO,
            f"[VE-5042][leave] exit request session_id={session_id} user_id={user_id} status={session.status} reason={reason}",
        )

        if session.status != SessionStatus.IN_PROGRESS.value:
            _log(
                logging.INFO,
                f"[VE-5042][leave] no-op session_id={session_id} status={session.status} (not in_progress; nothing to abandon)",
            )
            return {"sessionId": session.id, "status": session.status, "abandoned": False}

        if self.reached_sign_off(session_id):
            # Local addition (improved mode): the candidate closed the tab during
            # or after Buddy's sign-off. The interview is finished, so it is
            # completed and scored, not thrown away (offline_plan row 1.9).
            _log(logging.INFO, f"[leave] session_id={session_id} left after the sign-off; completing it instead")
            done = self.complete_interview(session_id, user_id)
            return {"sessionId": done["sessionId"], "status": done["status"], "abandoned": False}

        def _stop() -> None:
            if session.dyte_meeting_id:
                _log(
                    logging.INFO,
                    f"[VE-5042][leave] stopping recording session_id={session_id} dyte_meeting_id={session.dyte_meeting_id}",
                )
                self.dyte.stop_recording(session.dyte_meeting_id)

        self._safe(_stop)

        if reason == reconnect.DISCONNECTED and reconnect.pause(session):
            return {"sessionId": session.id, "status": session.status, "abandoned": False, "paused": True}

        with db_session() as s:
            turn_count = int(
                s.execute(
                    select(func.count()).select_from(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == session_id)
                ).scalar_one()
            )
        _log(
            logging.INFO,
            f"[VE-5042][leave] abandoning session_id={session_id} user_id={user_id} turn_count={turn_count}",
        )
        saved = self.session.abandon_session(session_id, user_id, reason, turn_count)
        saved_status = _status_value(saved.status)
        abandoned = saved_status == SessionStatus.ABANDONED.value
        if abandoned:
            _log(
                logging.INFO,
                f"[VE-5042][leave] abandoned session_id={session_id} user_id={user_id} turn_count={turn_count}",
            )
        else:
            _log(
                logging.INFO,
                f"[VE-5042][leave] abandon skipped session_id={session_id} status={saved_status} (raced past in_progress before write)",
            )
        return {"sessionId": saved.id, "status": saved_status, "abandoned": abandoned}

    @staticmethod
    def reached_sign_off(session_id: str) -> bool:
        """Improved mode: whether Buddy's last line in this session was the
        sign-off (`brain_closing_*` on the general and domain tracks,
        `brain_close_*` on the technical track). Such a session is finished even
        if the browser never called `/complete`."""
        from buddy.config import get_properties

        if getattr(get_properties(), "fidelity_mode", "production") != "improved":
            return False
        with db_session() as s:
            prompt_id = s.execute(
                select(BuddyInterviewTurn.prompt_id)
                .where(BuddyInterviewTurn.session_id == session_id, BuddyInterviewTurn.role == TurnRole.INTERVIEWER.value)
                .order_by(BuddyInterviewTurn.sequence_num.desc())
                .limit(1)
            ).scalar_one_or_none()
        return bool(prompt_id) and str(prompt_id).startswith(("brain_closing", "brain_close_"))

    @staticmethod
    def _number_from_max_sequence(session: BuddyInterviewSession) -> bool:
        from buddy.config import get_properties
        from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

        if session.interview_type == BUDDY_TECH_INTERVIEW_TYPE:
            return True
        return getattr(get_properties(), "fidelity_mode", "production") == "improved"

    @staticmethod
    def _max_sequence_num(session_id: str, recent_turns_desc: list[BuddyInterviewTurn]) -> int:
        with db_session() as s:
            db_max = (
                s.query(func.max(BuddyInterviewTurn.sequence_num))
                .filter(BuddyInterviewTurn.session_id == session_id)
                .scalar()
            )
        local_max = max((t.sequence_num for t in recent_turns_desc), default=0)
        return max(int(db_max or 0), int(local_max or 0))

    def emit_interviewer_turn(
        self, session: BuddyInterviewSession, prompt_id: str, stage: str, text: str, complete: bool = False
    ) -> InterviewTurnView:
        """Insert an interviewer turn that no candidate answer triggered (Buddy
        Tech policy turns: hints, time checks, idle check-ins) and return its
        candidate-facing view. Numbered after the session's highest turn."""
        seq = self._max_sequence_num(session.id, []) + 1
        prompt = {"promptId": prompt_id, "stage": stage, "text": text}
        turn = self._create_interviewer_turn(session, seq, prompt, _js_now())
        return self._to_turn_view(turn, complete)

    def _build_interviewer_turn_entity(
        self,
        session: BuddyInterviewSession,
        sequence_num: int,
        prompt: Optional[dict],
        utterance_start: Optional[datetime] = None,
    ) -> BuddyInterviewTurn:
        """Builds an interviewer-turn entity in memory (with an explicit UUID,
        no DB write). The hot path inserts this row inside the consolidated
        persist transaction so we don't pay a separate round trip. The
        first-turn / fallback paths call `_create_interviewer_turn` which wraps
        this builder with a save."""
        now = _js_now()
        text = _checked_spoken_text(session.id, (prompt or {}).get("text"))
        episode_label = f"Q{sequence_num}: {' '.join(re.split(r'\s+', text)[:6])}" if text else None
        # Approximate offset from interview start. ReviewerService.get_transcript
        # recomputes against session.started_at (same origin) so chapter
        # markers land on interview content even when the READY warm-up padded
        # the file.
        recording_origin = session.started_at
        episode_video_offset_ms = (
            max(0, _ms(now) - _ms(recording_origin)) if recording_origin is not None else None
        )

        return BuddyInterviewTurn(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence_num=sequence_num,
            role=TurnRole.INTERVIEWER.value,
            prompt_id=(prompt or {}).get("promptId"),
            content_text=text,
            tts_audio_gcs_path=None,
            tts_generated_ms=None,
            started_at=now,
            utterance_start=utterance_start,
            episode_label=episode_label,
            episode_video_offset_ms=episode_video_offset_ms,
        )

    def _create_interviewer_turn(
        self,
        session: BuddyInterviewSession,
        sequence_num: int,
        prompt: Optional[dict],
        utterance_start: Optional[datetime] = None,
    ) -> BuddyInterviewTurn:
        """Creates and saves the interviewer turn row without TTS audio. Used by
        the first-turn path (start_interview) and the fallback in
        _advance_turn. The hot path does NOT call this — it inserts the row
        inside the consolidated persist transaction directly."""
        turn = self._build_interviewer_turn_entity(session, sequence_num, prompt, utterance_start)
        with db_session() as s:
            s.add(turn)
        return turn

    def _local_tts_audio_url(self, turn: BuddyInterviewTurn) -> Optional[str]:
        """Local TTS for one interviewer turn.

        * provider "browser" → None: the client speaks `contentText` with
          speechSynthesis.
        * provider "say" → synthesize (cached) to
          `media_dir/<sessionId>/tts/<turnId>.wav`, patch the turn's TTS
          columns (what the hosted streaming /tts route patches after its GCS
          tee) and return `/api/buddy/media/<sessionId>/tts/<turnId>.wav`.
          On failure None — the client falls back to speechSynthesis.
        * hosted providers (cartesia / openai) → the TS streaming endpoint
          `/api/buddy/sessions/<sessionId>/turns/<turnId>/tts`.
        """
        try:
            tts = self.tts
        except Exception as err:  # noqa: BLE001
            _log(logging.WARNING, "[BuddyTts] could not resolve the TTS provider", {"error": str(err)})
            return None
        if not tts.generates_audio:
            return None
        if tts.provider != "say":
            from buddy.security import sign_api_path

            # Signed (both modes): the client adds no login token to the URL.
            return sign_api_path(f"/api/buddy/sessions/{turn.session_id}/turns/{turn.id}/tts")
        t_start = _now_ms()
        try:
            audio = tts.synthesize_turn_audio(turn.session_id, turn.id, turn.content_text or "")
        except Exception as err:  # noqa: BLE001
            record_media_failure(component="tts", stage="primary", provider=tts.provider)
            _log(
                logging.WARNING,
                "[BuddyTts] local synthesis failed; the client will speak the text",
                {"sessionId": turn.session_id, "turnId": turn.id, "error": str(err)},
            )
            return None
        if audio is None:
            return None
        if not audio.get("cached"):
            generated_ms = _now_ms() - t_start
            values = {
                "tts_audio_gcs_path": audio["gcsPath"],
                "tts_provider": audio["provider"],
                "tts_model": audio["model"],
                "tts_duration_ms": audio["ttsDurationMs"],
                "gcs_upload_duration_ms": 0,
                "tts_generated_ms": generated_ms,
                "total_utterance_latency_ms": (
                    int(_now_ms() - _ms(turn.utterance_start)) if turn.utterance_start else None
                ),
            }
            for key, value in values.items():
                setattr(turn, key, value)
            self._safe(lambda: self._patch_turn(turn.id, values))
        from buddy.security import sign_media_url

        return sign_media_url(audio["url"])  # media links need a signature when auth is on

    @staticmethod
    def _patch_turn(turn_id: str, values: dict) -> None:
        with db_session() as s:
            s.query(BuddyInterviewTurn).filter(BuddyInterviewTurn.id == turn_id).update(
                values, synchronize_session=False
            )

    def _to_turn_view(self, turn: BuddyInterviewTurn, complete: bool) -> InterviewTurnView:
        """Hydrate the persisted turn into the candidate-facing view.

        Hosted: always returns the streaming TTS endpoint URL — the
        candidate's <audio> element opens it and the server streams
        provider-generated MP3 bytes as they arrive. Locally the URL depends on
        the TTS provider (see `_local_tts_audio_url`); with the default
        "browser" provider it is None and the client speaks `contentText`.

        The URL omits the auth token; the client appends `?secret_token=<jwt>`
        because <audio src=""> cannot set Authorization headers."""
        tts_audio_url: Optional[str] = None
        if turn.content_text and turn.role == TurnRole.INTERVIEWER.value:
            tts_audio_url = self._local_tts_audio_url(turn)
        return {
            "turnId": turn.id,
            "sequenceNum": turn.sequence_num,
            "role": turn.role,
            "promptId": turn.prompt_id,
            "contentText": turn.content_text,
            "ttsAudioUrl": tts_audio_url,
            # Local addition: the cloned voice is streamed; the room plays it as it arrives.
            "ttsAudioStream": bool(tts_audio_url) and bool(self._safe(lambda: getattr(self.tts, "streams_audio", False))),
            "ttsGeneratedMs": turn.tts_generated_ms,
            "awaiting": "interview_complete" if complete else "candidate_response",
            "isWait": False,
        }

    def _with_retry(self, fn: Callable[[], T], label: str, attempts: int = 3) -> Optional[T]:
        """Retries an operation up to `attempts` times with exponential backoff
        (1 s, 2 s, 4 s). Returns None after all attempts are exhausted rather
        than throwing, so callers can degrade gracefully. The coarser `_safe()`
        wrapper is kept for best-effort blocks; `_with_retry` is used for the
        specific external calls (TTS, recording)."""
        for i in range(attempts):
            try:
                return fn()
            except Exception as err:  # noqa: BLE001
                delay = 1000 * (2**i)  # 1s, 2s, 4s
                _log(
                    logging.WARNING,
                    f"[Buddy] {label} failed, retry in {delay}ms",
                    {"label": label, "attempt": i + 1, "err": str(err)},
                )
                if i < attempts - 1:
                    time.sleep(delay / 1000)
        _log(logging.WARNING, f"[Buddy] {label} failed after {attempts} attempts", {"label": label})
        return None

    @staticmethod
    def _safe(fn: Callable[[], T], fallback: Optional[T] = None) -> Optional[T]:
        """Runs a block, catching and logging any error so the orchestrator can
        continue. Non-critical integrations (recording, TTS, media) wrap their
        calls in this to avoid cascading failures."""
        try:
            return fn()
        except Exception as err:  # noqa: BLE001
            # `err` is normally logged via the individual service; orchestrator swallows.
            logger.debug("[Buddy] safe() swallowed %s", err)
            return fallback


def _checked_spoken_text(session_id: str, text: Optional[str]) -> Optional[str]:
    """Last check on every line Buddy speaks, on every track (improved fidelity
    mode only). Rewrites third-person wording and placeholder employer names;
    a line made of plan or prompt internals is replaced by a neutral re-ask
    rather than read aloud. The brain orchestrators already fall back to a
    planned question before this point, so the neutral line is a last resort."""
    from buddy.config import get_properties

    if not text or not get_properties().improved:
        return text
    from buddy.services.buddy.brain.conversation_guard import clean_spoken_line

    cleaned, fixes = clean_spoken_line(text)
    if not fixes:
        return text
    if not cleaned:
        cleaned = "Could you tell me a bit more about that?"
    logger.warning(
        "[BuddyOrchestrator] spoken line corrected before speaking %s",
        {"sessionId": session_id, "fixes": fixes, "before": text[:300], "after": cleaned[:300]},
    )
    return cleaned


def _is_duplicate_key_error(err: BaseException) -> bool:
    """MySQL `ER_DUP_ENTRY` (1062) / SQLite / Postgres unique-violation."""
    orig = getattr(err, "orig", None)
    args = getattr(orig, "args", ()) or ()
    if args and args[0] == 1062:
        return True
    if getattr(orig, "pgcode", None) == "23505":
        return True
    text = str(orig if orig is not None else err)
    return "UNIQUE constraint failed" in text or "Duplicate entry" in text


def extension_for_mime(mime_type: str) -> str:
    lower = (mime_type or "").lower()
    if lower.startswith("audio/webm") or lower.startswith("video/webm"):
        return "webm"
    if lower.startswith("audio/mp4") or "m4a" in lower:
        return "m4a"
    if lower.startswith("audio/mpeg") or lower.startswith("audio/mp3"):
        return "mp3"
    if lower.startswith("audio/wav") or lower.startswith("audio/wave") or lower.startswith("audio/x-wav"):
        return "wav"
    if lower.startswith("audio/ogg"):
        return "ogg"
    return "webm"
