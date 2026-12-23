"""Port of `server/services/alan/SessionService.ts`.

T008: Session lifecycle service.

Owns the candidate-facing session state machine (`created` → `consent_pending`
→ `device_check` → `ready` → `in_progress` → `completed`). Responsible for
snapshotting the profile and writing audit entries on every transition.

Expensive downstream work (claim extraction in T010, Dyte/TTS/transcription
in T019) is triggered by callers — this service only manages persistence and
state.

Local notes:
* Payloads (`CreateSessionPayload`, `ConsentPayload`, ...) are plain dicts with
  the TS camelCase keys. Return values that were TS object literals are dicts.
* The platform profile (`developer_detail` + `user_list_v4`) is read directly
  from the local platform tables. Locally `DeveloperDetail.resume` holds the
  resume TEXT (the hosted build stores a URL there); the TS field mapping
  (`resume` → `rawProfile.resumeUrl`) is kept as-is.
* GeoIpService (geoip-lite in the hosted build) has no local database, so the
  consent IP location resolves to None (the TS service also returns null when
  the geoip module is unavailable).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import hashlib
import ipaddress
import json
import logging
from datetime import datetime
from typing import Any, Optional, Union

from sqlalchemy import func, select, update

from buddy.container import Container
from buddy.db import db_session
from buddy.config import get_properties
from buddy.errors import BadRequestError, ForbiddenError, NotFoundError, UnprocessableEntityError
from buddy.metrics import record_stt_outage
from buddy.models.buddy import (
    BuddyInterviewSession,
    BuddyInterviewSessionFeedback,
    BuddyProfileSnapshot,
)
from buddy.models.platform import DeveloperDetail, Dv2ChallengeSubmit, Dv2TrackChallenge, UserListV4
from buddy.services.buddy.buddy_mixpanel_service import BUDDY_EVENTS, BuddyMixpanelService
from buddy.services.buddy.audit_log_service import AuditLogService
from buddy.services.buddy.brain.domain_interview import BUDDY_DOMAIN_INTERVIEW_TYPE
from buddy.services.buddy.brain.scoring.m5_aggregator import js_json_dumps
from buddy.services.buddy.brain.prompts.version import PROMPT_VERSION, SCORER_PROMPT_VERSION
from buddy.services.buddy.constants import BUDDY_CURRENT_INTERVIEW_TYPE
from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE
from buddy.services.buddy.stt_outage import (
    normalize_stt_outage_reason,
    normalize_stt_outage_stage,
    stt_outage_lifecycle,
)
from buddy.services.buddy.types.enums import PlanGenerationStatus, SessionStatus

logger = logging.getLogger("buddy.session_service")

# Canonical consent document version for Buddy interviews.
# The frontend should always send this version when recording consent.
# Expose via GET /api/buddy/config when T076 (policy config) lands.
BUDDY_CONSENT_VERSION = "v1.0"

# Allowed forward transitions for the session state machine (candidate side).
# Terminal states (`completed`, `failed`, `abandoned`) intentionally have no
# outgoing edges.
FORWARD_TRANSITIONS: dict[SessionStatus, list[SessionStatus]] = {
    SessionStatus.CREATED: [
        SessionStatus.PREPARING,
        SessionStatus.CONSENT_PENDING,
        SessionStatus.ABANDONED,
        SessionStatus.FAILED,
    ],
    # Brain pre-interview pipeline running (M0 claims + chronology + M1 plan).
    # Transitions to consent_pending once the plan is ready (or scaffold-fallback).
    # Frontend gates "Start Interview" on status !== PREPARING.
    SessionStatus.PREPARING: [
        SessionStatus.CONSENT_PENDING,
        SessionStatus.ABANDONED,
        SessionStatus.FAILED,
    ],
    SessionStatus.CONSENT_PENDING: [
        SessionStatus.DEVICE_CHECK,
        SessionStatus.ABANDONED,
        SessionStatus.FAILED,
    ],
    SessionStatus.DEVICE_CHECK: [
        SessionStatus.READY,
        SessionStatus.ABANDONED,
        SessionStatus.FAILED,
    ],
    SessionStatus.READY: [
        SessionStatus.IN_PROGRESS,
        SessionStatus.ABANDONED,
        SessionStatus.FAILED,
    ],
    SessionStatus.IN_PROGRESS: [
        SessionStatus.PROCESSING,
        SessionStatus.COMPLETED,
        SessionStatus.ABANDONED,
        SessionStatus.FAILED,
    ],
    SessionStatus.PROCESSING: [SessionStatus.COMPLETED, SessionStatus.FAILED],
    SessionStatus.COMPLETED: [],
    SessionStatus.FAILED: [],
    SessionStatus.ABANDONED: [],
}

# BuddyProctoringCounterField (TS camelCase) → DB column attribute.
_PROCTORING_COUNTER_COLUMNS = {
    "tabSwitchCount": "tab_switch_count",
    "fullscreenExitCount": "fullscreen_exit_count",
    "externalScreenCount": "external_screen_count",
}


def _status_value(status: Union[SessionStatus, str, None]) -> Optional[str]:
    if isinstance(status, SessionStatus):
        return status.value
    return status


def _iso(dt: datetime) -> str:
    """JS `Date.prototype.toISOString()` for a naive-UTC datetime."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _js_key_order(value: Any) -> Any:
    """Re-order dict keys the way a JS object enumerates them (`Object.keys`:
    array-index keys ascending first, then insertion order), recursively, and
    turn datetimes into their `toISOString()` form — what JSON.stringify sees."""
    if isinstance(value, dict):
        def is_index(k: Any) -> bool:
            return (
                isinstance(k, str)
                and k.isascii()
                and k.isdigit()
                and (k == "0" or not k.startswith("0"))
                and int(k) < 2**32 - 1
            )

        keys = list(value.keys())
        ordered = sorted((k for k in keys if is_index(k)), key=int) + [k for k in keys if not is_index(k)]
        return {k: _js_key_order(value[k]) for k in ordered}
    if isinstance(value, (list, tuple)):
        return [_js_key_order(v) for v in value]
    if isinstance(value, datetime):
        return _iso(value)
    return value


def _js_json(value: Any) -> str:
    """JS `JSON.stringify(value)` — byte-identical: compact, non-ASCII kept
    as-is, JS number formatting (`5.0` → `5`), JS key order. The profile
    checksum is computed over this string, so it must match the hosted build."""
    return js_json_dumps(_js_key_order(value))


def _js_truthy(value: Any) -> bool:
    """JS truthiness: `[]` and `{}` are truthy; 0, "", NaN, null are not."""
    if value is None or value is False:
        return False
    if isinstance(value, (list, dict, tuple)):
        return True
    if isinstance(value, float) and value != value:
        return False
    return bool(value)


def _browser_recognition_field() -> dict:
    """Local addition (improved mode only; production keeps the hosted status
    shape): see SpeechToTextService.browser_recognition_allowed. Never fails
    the status poll."""
    try:
        from buddy.config import get_properties

        if not get_properties().improved:
            return {}
        from buddy.services.buddy.speech_to_text_service import SpeechToTextService

        return {"browserRecognition": bool(Container.get(SpeechToTextService).browser_recognition_allowed())}
    except Exception:  # noqa: BLE001
        return {}


def _resolve_ip_location(ip_address: Optional[str]) -> Optional[str]:
    """Local stand-in for `GeoIpService.resolveLocation`: no geoip database is
    bundled locally, so every lookup resolves to None (same as the hosted
    service when the geoip module is unavailable). Private/invalid IPs are
    rejected exactly like the hosted normalizer would."""
    if not ip_address:
        return None
    try:
        ip = ipaddress.ip_address(ip_address)
    except ValueError:
        return None
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
        return None
    return None


class SessionService:
    def __init__(self) -> None:
        self.domain_track: DomainTrackResolver = Container.get(DomainTrackResolver)
        self.audit_log: AuditLogService = Container.get(AuditLogService)
        self.mp: BuddyMixpanelService = Container.get(BuddyMixpanelService)

    # ── helpers standing in for the custom repository methods ───────────────
    def _find_by_id(self, session_id: str) -> Optional[BuddyInterviewSession]:
        with db_session() as s:
            return s.get(BuddyInterviewSession, session_id)

    def _update_session(self, criteria: dict[str, Any], values: dict[str, Any]) -> int:
        """TypeORM `sessionRepo.update(criteria, partial)`."""
        with db_session() as s:
            stmt = update(BuddyInterviewSession).filter_by(**criteria).values(**values)
            return s.execute(stmt.execution_options(synchronize_session=False)).rowcount or 0

    def create_session(
        self,
        user_id: int,
        identifier: dict[str, Any],
        payload: dict[str, Any],
    ) -> BuddyInterviewSession:
        """Creates a new interview session for the authenticated candidate, or returns
        the existing non-terminal session if the same (user + profile checksum) is
        already in flight (simple idempotency — stricter `Idempotency-Key` handling
        is deferred to a later task).

        Callers identify the originating challenge attempt with either
        `submitId` (preferred — the canonical FK on `alan_interview_sessions`) or
        `trackChallengeId` (used by the candidate frontend, which only knows the
        track-challenge identifier from the `/api/buddy_interview/...` flow). The
        other identifier is resolved from `dv2_track_challenge`.
        """
        # Consent is mandatory and enforced here, at the single chokepoint before
        # the entire interview flow. The "Meet Buddy" screen already gates the
        # launch button on the checkbox, but that only protects the UI path — a
        # candidate landing directly on the launcher route would otherwise create
        # a session (and proceed into consent → device-check → room) without ever
        # signing. Rejecting here makes "store then continue" atomic: a session
        # row can only ever be born with consent_signed = 1.
        if not payload.get("consentSigned"):
            raise BadRequestError("Consent is required to start the Buddy interview.")
        id_submit = identifier.get("submitId")
        id_track = identifier.get("trackChallengeId")
        if not id_submit and not id_track:
            raise BadRequestError(
                "Either submitId or trackChallengeId is required to create a Buddy session."
            )

        with db_session() as s:
            if id_track:
                track_challenge = s.scalars(
                    select(Dv2TrackChallenge).where(Dv2TrackChallenge.track_challenge_id == id_track).limit(1)
                ).first()
            else:
                track_challenge = s.scalars(
                    select(Dv2TrackChallenge).where(Dv2TrackChallenge.submit_id == id_submit).limit(1)
                ).first()
        if not track_challenge:
            raise NotFoundError(
                f"No track challenge found for track_challenge_id={id_track}"
                if id_track
                else f"No track challenge found for submit_id={id_submit}"
            )
        if track_challenge.user_id != user_id:
            raise ForbiddenError("You are not permitted to start a Buddy session for this submission.")

        submit_id = id_submit if id_submit is not None else track_challenge.submit_id
        if not submit_id:
            raise UnprocessableEntityError(
                "Track challenge has no associated submission yet — call load_problem first."
            )

        with db_session() as s:
            challenge_submit = s.scalars(
                select(Dv2ChallengeSubmit).where(Dv2ChallengeSubmit.submit_id == submit_id).limit(1)
            ).first()
        if not challenge_submit:
            raise NotFoundError(f"No challenge submission found for submit_id={submit_id}")
        if challenge_submit.user_id != user_id:
            raise ForbiddenError("You are not permitted to start a Buddy session for this submission.")

        snapshot = self._upsert_profile_snapshot(user_id, payload)

        with db_session() as s:
            existing = s.scalars(
                select(BuddyInterviewSession)
                .where(BuddyInterviewSession.user_id == user_id)
                .where(BuddyInterviewSession.submit_id == submit_id)
                .where(BuddyInterviewSession.profile_snapshot_id == snapshot.id)
                .order_by(BuddyInterviewSession.created_at.desc())
                .limit(1)
            ).first()
        if existing and not self.is_terminal(existing.status):
            from buddy.services.buddy import reconnect

            existing = reconnect.returned(existing)
        if existing and not self.is_terminal(existing.status):
            return existing

        # Which Buddy track is this? Resolved ONCE here and stamped on the row, so
        # every later step (M1 plan, M4 per turn, M5 scoring) reads the answer off
        # the session instead of re-deriving it. A challenge whose domain config or
        # domain prompts change mid-interview therefore cannot split one session
        # across both tracks. Returns None — i.e. the general track — unless the
        # challenge is configured for domain AND has all three domain prompts
        # active. See DomainTrackResolver.
        # Buddy Tech is checked first: a challenge configured for a technical
        # interview (with its tech prompts active) never runs as a domain or
        # general screen. See buddy.tech.resolver.
        from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE
        from buddy.tech.resolver import TechTrackResolver

        tech_context = Container.get(TechTrackResolver).resolve(track_challenge.track_challenge_id)
        domain_context = None if tech_context else self.domain_track.resolve(track_challenge.track_challenge_id)
        if get_properties().improved and not tech_context and not domain_context:
            self._refuse_unready_track(track_challenge.track_challenge_id)
        if tech_context:
            interview_type = BUDDY_TECH_INTERVIEW_TYPE
        else:
            interview_type = BUDDY_DOMAIN_INTERVIEW_TYPE if domain_context else BUDDY_CURRENT_INTERVIEW_TYPE

        session = BuddyInterviewSession(
            user_id=user_id,
            submit_id=submit_id,
            track_challenge_id=track_challenge.track_challenge_id,
            profile_snapshot_id=snapshot.id,
            status=SessionStatus.CREATED.value,
            interview_type=interview_type,
            role_applied=payload.get("roleApplied"),
            # Candidate ticked the mandatory consent checkbox on the "Meet Buddy"
            # screen before this launch. Store 1 when signed; leave NULL when the
            # launcher didn't forward it (legacy / direct navigation) rather than
            # writing a misleading 0.
            consent_signed=1 if payload.get("consentSigned") else None,
            browser_metadata=payload.get("browserMetadata"),
            # Pin brain prompt versions at session start so transcripts remain
            # cross-comparable even as PROMPT_VERSION / SCORER_PROMPT_VERSION bump.
            # PromptStore reads by (key, version), so old in-flight sessions keep
            # reading their pinned rows after deploys.
            prompt_version=PROMPT_VERSION,
            scorer_prompt_version=SCORER_PROMPT_VERSION,
            # Pre-stamp the plan job as QUEUED *inside* the session-create write so
            # there's never a window where the session exists with a null status.
            # Without this, ClaimExtractionService.enqueue() runs fire-and-forget
            # after the POST returns, and a fast candidate could hit start_interview
            # before the worker stamps QUEUED — the gate (which only blocks on
            # QUEUED/RUNNING) would then let them launch onto the scaffold opening.
            plan_generation_status=PlanGenerationStatus.QUEUED.value,
        )
        with db_session() as s:
            s.add(session)
            s.flush()
        saved = session

        # Persist jobId on the linked challenge submit (source of truth for
        # session → job lookups via challengeSubmit.jobId).
        job_id = payload.get("jobId")
        if job_id is not None:
            with db_session() as s:
                s.execute(
                    update(Dv2ChallengeSubmit)
                    .where(Dv2ChallengeSubmit.submit_id == submit_id)
                    .values(job_id=job_id)
                    .execution_options(synchronize_session=False)
                )

        # Local addition: the feature switches this interview runs with.
        from buddy.services.buddy.feature_switches import record_for_session

        record_for_session(saved.id)
        self.audit_log.append(
            saved.id,
            "candidate",
            user_id,
            "session.created",
            {
                "submitId": submit_id,
                "trackChallengeId": track_challenge.track_challenge_id,
                "jobId": job_id,
                "consentSigned": saved.consent_signed == 1,
                "interviewType": interview_type,
                "domain": (domain_context or {}).get("domain"),
                "application": (domain_context or {}).get("application"),
            },
        )
        self.mp.track(
            BUDDY_EVENTS["SESSION_CREATED"],
            saved.id,
            {
                "user_id": user_id,
                "track_challenge_id": track_challenge.track_challenge_id,
                "submit_id": submit_id,
                "job_id": job_id,
                "interview_type": interview_type,
                "domain": (domain_context or {}).get("domain"),
                "application": (domain_context or {}).get("application"),
            },
        )

        return saved

    def _refuse_unready_track(self, track_challenge_id: Optional[int]) -> None:
        """Preflight (improved mode): a challenge set up for a technical or
        domain interview whose prompts are not all active used to fall back to
        the general screen without telling anyone, so the candidate sat the
        wrong assessment. Refuse to start it instead, naming what is missing."""
        from buddy.services.buddy.brain.prompt_store import PromptStore
        from buddy.tech.constants import REQUIRED_TECH_PROMPT_KEYS
        from buddy.services.buddy.domain_track_resolver import REQUIRED_DOMAIN_PROMPT_KEYS

        if track_challenge_id is None:
            return
        store = Container.get(PromptStore)
        try:
            config = store.get_challenge_buddy_configuration(track_challenge_id) or {}
        except Exception:  # noqa: BLE001 - lookup failure keeps the old behaviour
            return
        if not isinstance(config, dict):
            return
        tech = config.get("technical_interview")
        domain = config.get("domain_interview")
        if isinstance(tech, dict) and tech.get("enabled") is not False:
            kind, keys = "technical", list(REQUIRED_TECH_PROMPT_KEYS)
        elif isinstance(domain, dict) and str(domain.get("domain") or "").strip():
            kind, keys = "domain expertise", list(REQUIRED_DOMAIN_PROMPT_KEYS)
        else:
            return
        missing = [k for k in keys if not store.has_active_system_prompts([k], track_challenge_id)]
        detail = f"inactive prompts: {', '.join(missing)}" if missing else "its configuration is incomplete"
        logger.error("[SessionService] refusing %s interview for challenge %s: %s", kind, track_challenge_id, detail)
        raise UnprocessableEntityError(
            f"This {kind} interview is not ready to start ({detail}). Please tell the organiser."
        )

    def get_status(self, session_id: str, user_id: int) -> dict[str, Any]:
        """Returns session status in a shape suitable for candidate polling
        (SessionStatusView)."""
        return self.status_view(self.load_for_candidate(session_id, user_id))

    def status_view(self, session: BuddyInterviewSession) -> dict[str, Any]:
        # `planReady` unlocks the candidate's Start button:
        #   - QUEUED / RUNNING → show "preparing your interview…" loader
        #   - READY            → real LLM plan, proceed
        #   - FAILED           → M1 failed on the configured model AND its
        #                        cross-provider fallback. There is no scaffold
        #                        any more: `planFailed` tells the UI to show the
        #                        generic "technical issue" message instead of
        #                        Start (and /start refuses with a 503 as the
        #                        server-side belt-and-braces).
        #   - None (legacy)    → no telemetry; let them through
        plan_in_flight = session.plan_generation_status in (
            PlanGenerationStatus.QUEUED.value,
            PlanGenerationStatus.RUNNING.value,
        )
        plan_failed = session.plan_generation_status == PlanGenerationStatus.FAILED.value
        from buddy.services.buddy import reconnect

        return {
            "sessionId": session.id,
            "status": session.status,
            "recommendedAction": session.recommended_action,
            "reportAvailable": session.status == SessionStatus.COMPLETED.value,
            # Track stamp resolved once at session creation. The candidate UI reads
            # it off this poll (which already gates Start) to pick the correct
            # pre-interview section roadmap.
            "interviewType": session.interview_type,
            "planGenerationStatus": session.plan_generation_status,
            "planReady": not plan_in_flight and not plan_failed,
            "planFailed": plan_failed,
            **_browser_recognition_field(),
            **reconnect.status_fields(session),
        }

    def record_consent(
        self,
        session_id: str,
        user_id: int,
        payload: dict[str, Any],
        context: Optional[dict[str, Any]] = None,
    ) -> BuddyInterviewSession:
        """Records consent. Accepts `recordingConsent: true` (required) and
        optionally `biometricConsent`. Transitions to `consent_pending` which is
        the design's post-consent intermediate state before device-check."""
        if not payload.get("recordingConsent"):
            raise BadRequestError("Recording consent is required to proceed with the Buddy interview.")
        session = self.load_for_candidate(session_id, user_id)

        # Allow re-acknowledgement when the candidate is resuming any
        # non-terminal session (e.g. after a browser close past
        # `consent_pending`, or a reload mid-interview). The status doesn't
        # roll back; we just refresh `consent_recorded_at` and log the re-ack
        # so the audit trail captures every acknowledgement.
        is_re_acknowledgement = session.status in (
            SessionStatus.CONSENT_PENDING.value,
            SessionStatus.DEVICE_CHECK.value,
            SessionStatus.READY.value,
            SessionStatus.IN_PROGRESS.value,
        )
        if not is_re_acknowledgement:
            self.assert_transition(session.status, SessionStatus.CONSENT_PENDING)

        consent_text_version = payload.get("consentTextVersion")
        expected_version = "mock-1" if getattr(session, "interview_type", None) == MOCK_INTERVIEW_TYPE else BUDDY_CONSENT_VERSION
        if consent_text_version and consent_text_version != expected_version:
            logger.warning(
                "[Buddy] Consent version mismatch — candidate may be using outdated frontend %s",
                {"received": consent_text_version, "expected": expected_version, "sessionId": session_id},
            )

        session.recording_consent = 1
        session.biometric_consent = 1 if payload.get("biometricConsent") else 0
        session.consent_recorded_at = utc_now()
        # Always store what the candidate actually accepted
        session.consent_text_version = (
            consent_text_version if consent_text_version is not None else expected_version
        )

        # VE-5061 — capture the connecting IP alongside the consent timestamp.
        # Server-side only: the candidate is never prompted for a browser
        # location permission. The router already normalized this to a PUBLIC
        # address (or None — private/internal IPs are never stored).
        # Best-effort; consent itself must not fail on it.
        ip_address = (context or {}).get("ipAddress")
        session.consent_ip_address = (ip_address[:64] if ip_address else None) or None
        session.consent_ip_location = _resolve_ip_location(session.consent_ip_address)

        consent_update: dict[str, Any] = {
            "recording_consent": session.recording_consent,
            "biometric_consent": session.biometric_consent,
            "consent_recorded_at": session.consent_recorded_at,
            "consent_text_version": session.consent_text_version,
            "consent_ip_address": session.consent_ip_address,
            "consent_ip_location": session.consent_ip_location,
        }
        if not is_re_acknowledgement:
            session.status = SessionStatus.CONSENT_PENDING.value
            consent_update["status"] = SessionStatus.CONSENT_PENDING.value

        self._update_session({"id": session_id}, consent_update)
        saved = self._find_by_id(session_id) or session
        self.audit_log.append(
            saved.id,
            "candidate",
            user_id,
            "session.consent_recorded",
            {
                "recordingConsent": saved.recording_consent == 1,
                "biometricConsent": saved.biometric_consent == 1,
                "consentTextVersion": saved.consent_text_version,
                "reAcknowledged": is_re_acknowledgement,
                # VE-5061 — the session row holds only the latest acknowledgement;
                # the audit trail keeps one entry per acknowledgement. Email and
                # user agent are intentionally not duplicated here — join
                # user_list_v4 on user_id / read deviceMetadata.
                "ipAddress": saved.consent_ip_address,
                "ipLocation": saved.consent_ip_location,
            },
        )
        self.mp.track(
            BUDDY_EVENTS["CONSENT_RECORDED"],
            saved.id,
            {
                "user_id": user_id,
                "recording_consent": saved.recording_consent == 1,
                "biometric_consent": saved.biometric_consent == 1,
                "re_acknowledged": is_re_acknowledgement,
            },
        )
        return saved

    def record_proctoring_event(
        self,
        session_id: str,
        user_id: int,
        event_type: str,
        detail: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> None:
        """Records a candidate-side proctoring event so the reviewer page's
        counters and Audit Log tab reflect actual candidate behaviour.
        Idempotent on the status — the session state machine isn't touched.

        `event_type` is one of: tab_switch | fullscreen_exit | external_screen |
        connection_lost | camera_disabled | mic_disabled | screen_share_disabled |
        camera_device_changed | mic_device_changed | stt_outage.

        tab_switch / fullscreen_exit / external_screen bump dedicated counters on
        the session; everything else (connection loss, camera/mic/screen disabled,
        device switches) is captured in the audit log only — visible in the
        reviewer Audit Log tab.
        """
        session = self.load_for_candidate(session_id, user_id)
        audit_payload: dict[str, Any] = {}

        from buddy.mock_mode import MOCK_RECORD_ONLY, is_mock_challenge

        mock = event_type in MOCK_RECORD_ONLY and is_mock_challenge(getattr(session, "track_challenge_id", None))
        if mock:
            # Mock interview: allowed, so recorded but not counted against them.
            audit_payload["mockInterview"] = True
        counter_field_by_event = {} if mock else {
            "tab_switch": "tabSwitchCount",
            "fullscreen_exit": "fullscreenExitCount",
            "external_screen": "externalScreenCount",
        }
        counter_field = counter_field_by_event.get(event_type)
        if counter_field:
            audit_payload["count"] = self._increment_proctoring_counter(session_id, counter_field)

        if detail:
            audit_payload["detail"] = detail
        if reason:
            audit_payload["reason"] = reason
        self.audit_log.append(session_id, "candidate", user_id, f"session.{event_type}", audit_payload)

        # The browser's live-transcription outage ("technical issues, retrying
        # in N s") is otherwise invisible server-side when the STT token mint
        # itself succeeded: the recogniser runs browser-side (hosted: a direct
        # browser → Cartesia socket). Count it by stage and browser-observed
        # reason (ve_alan_stt_outage_count) and as a lifecycle event
        # (ve_alan_session_event_count{event="alan_stt_outage"}, Mixpanel
        # funnel). `detail` is the stage the UI reports: attempt_1 | attempt_2
        # | terminal. Only the first attempt opens an episode so the lifecycle
        # count is candidates, not retries.
        if event_type == "stt_outage":
            stage = normalize_stt_outage_stage(detail)
            normalized_reason = normalize_stt_outage_reason(reason)
            record_stt_outage(stage, normalized_reason)
            lifecycle = stt_outage_lifecycle(stage)
            if lifecycle == "terminal":
                self.mp.track(
                    BUDDY_EVENTS.STT_OUTAGE_TERMINAL,
                    session_id,
                    {"stage": stage, "reason": normalized_reason},
                )
            elif lifecycle == "episode":
                self.mp.track(
                    BUDDY_EVENTS.STT_OUTAGE,
                    session_id,
                    {"stage": stage, "reason": normalized_reason},
                )

    def _increment_proctoring_counter(self, session_id: str, field: str) -> int:
        """BuddyInterviewSessionRepository.incrementProctoringCounter — atomically
        bumps a proctoring counter without touching other session columns. Uses
        COALESCE so the first increment from NULL lands at 1."""
        column_name = _PROCTORING_COUNTER_COLUMNS.get(field)
        if not column_name:
            raise ValueError(f"Unknown proctoring counter field: {field}")
        column = getattr(BuddyInterviewSession, column_name)
        with db_session() as s:
            s.execute(
                update(BuddyInterviewSession)
                .where(BuddyInterviewSession.id == session_id)
                .values({column_name: func.coalesce(column, 0) + 1})
                .execution_options(synchronize_session=False)
            )
        updated = self._find_by_id(session_id)
        value = getattr(updated, column_name) if updated is not None else None
        return value if value is not None else 1

    def record_device_check(
        self, session_id: str, user_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Records device-check telemetry. All three permissions (camera, mic, screen
        share) must be present. Missing permissions return a structured
        `{ready: False, missing}` response (HTTP 200) so the client can re-prompt
        without parsing an error string — the session state machine does not
        advance until all three pass.

        On success, a (local) Dyte meeting is created (mandatory). Failure to set
        up the meeting blocks the READY transition so the candidate cannot start
        without a recording room.

        Returns `{session, ready, missing, dyteAuthToken}`.
        """
        session = self.load_for_candidate(session_id, user_id)

        # Allow re-running device-check whenever the candidate is resuming a
        # non-terminal session (DEVICE_CHECK, READY, or IN_PROGRESS after a
        # mid-interview reload). A new Dyte meeting + recording row are minted
        # on each call; status doesn't roll back.
        is_re_run = session.status in (
            SessionStatus.DEVICE_CHECK.value,
            SessionStatus.READY.value,
            SessionStatus.IN_PROGRESS.value,
        )
        if not is_re_run:
            self.assert_transition(session.status, SessionStatus.DEVICE_CHECK)

        is_mock = getattr(session, "interview_type", None) == MOCK_INTERVIEW_TYPE
        missing: list[str] = []
        if not is_mock and not payload.get("cameraAvailable"):
            missing.append("camera")
        if not payload.get("microphoneAvailable"):
            missing.append("microphone")
        if not is_mock and not payload.get("screenShareAvailable"):
            missing.append("screen_share")

        # JSON.stringify drops `undefined`: the fields copied without `?? null`
        # only land in the JSON column when the client sent them.
        _absent = object()
        device_metadata_raw: dict[str, Any] = {
            "browser": payload.get("browser", _absent),
            "os": payload.get("os"),
            "cameraAvailable": payload.get("cameraAvailable", _absent),
            "cameraResolution": payload.get("cameraResolution"),
            "microphoneAvailable": payload.get("microphoneAvailable", _absent),
            "screenShareAvailable": payload.get("screenShareAvailable", _absent),
            "networkQuality": payload.get("networkQuality"),
            "recordedAt": _iso(utc_now()),
        }
        session.device_metadata = {k: v for k, v in device_metadata_raw.items() if v is not _absent}

        if len(missing) > 0:
            self._update_session({"id": session_id}, {"device_metadata": session.device_metadata})
            saved = self._find_by_id(session_id) or session
            self.audit_log.append(
                saved.id, "candidate", user_id, "session.device_check_failed", {"missing": missing}
            )
            self.mp.track(
                BUDDY_EVENTS["DEVICE_CHECK_FAILED"],
                saved.id,
                {"user_id": user_id, "missing_permissions": missing},
            )
            return {"session": saved, "ready": False, "missing": missing, "dyteAuthToken": None}

        if is_mock:
            values = {"device_metadata": session.device_metadata}
            if session.status != SessionStatus.IN_PROGRESS.value:
                values["status"] = SessionStatus.READY.value
            self._update_session({"id": session_id}, values)
            saved = self._find_by_id(session_id) or session
            self.audit_log.append(saved.id, "candidate", user_id, "session.device_check_passed")
            return {"session": saved, "ready": True, "missing": [], "dyteAuthToken": None}

        # B20 (fidelity-gated): a device check re-run after a mid-interview
        # reload must not roll an in-progress interview back to `ready` —
        # every later turn would be refused ("Cannot submit a turn while
        # session is ready"). Production does roll it back; improved mode keeps
        # the status and only refreshes the device metadata.
        from buddy.config import get_properties

        if session.status == SessionStatus.IN_PROGRESS.value and get_properties().fidelity_mode == "improved":
            self._update_session({"id": session_id}, {"device_metadata": session.device_metadata})
            saved = self._find_by_id(session_id) or session
            self.audit_log.append(saved.id, "candidate", user_id, "session.device_check_rerun", {"status": saved.status})
            token: Optional[str] = None
            try:
                from buddy.services.buddy.orchestrator_service import OrchestratorService

                # Re-issue the recording token so the reloaded room rejoins.
                token = Container.get(OrchestratorService).prepare_dyte_meeting(saved.id, user_id)
            except Exception:  # noqa: BLE001 - the interview continues without it
                logger.exception("[Buddy] recording rejoin failed on device-check re-run %s", {"sessionId": saved.id})
            return {"session": saved, "ready": True, "missing": [], "dyteAuthToken": token}

        session.status = SessionStatus.DEVICE_CHECK.value
        self._update_session(
            {"id": session_id},
            {"device_metadata": session.device_metadata, "status": SessionStatus.DEVICE_CHECK.value},
        )

        # After device-check we transition immediately to `ready` — the design
        # document treats `device_check` as a momentary intermediate state.
        session.status = SessionStatus.READY.value
        self._update_session({"id": session_id}, {"status": SessionStatus.READY.value})
        ready = self._find_by_id(session_id) or session
        self.audit_log.append(
            ready.id,
            "candidate",
            user_id,
            "session.device_check_passed",
            {"deviceMetadata": ready.device_metadata},
        )
        self.mp.track(
            BUDDY_EVENTS["DEVICE_CHECK_PASSED"],
            ready.id,
            {
                "user_id": user_id,
                "browser": payload.get("browser"),
                "network_quality": payload.get("networkQuality"),
            },
        )

        # ── Dyte meeting creation is mandatory at device-check time ──────────────
        # Imported lazily to avoid a circular dependency between SessionService
        # and OrchestratorService.
        dyte_auth_token: Optional[str] = None
        try:
            from buddy.services.buddy.orchestrator_service import OrchestratorService

            dyte_auth_token = Container.get(OrchestratorService).prepare_dyte_meeting(ready.id, user_id)
        except Exception as dyte_err:  # noqa: BLE001
            # Dyte meeting creation failed — block device check from completing.
            logger.exception(
                "[Buddy] Dyte meeting creation failed at device-check %s",
                {"sessionId": session.id, "err": str(dyte_err)},
            )
            self.mp.track("buddy_dyte_setup_failed", session.id, {"user_id": user_id, "error": str(dyte_err)})
            # Revert session status to CONSENT_PENDING so the candidate can retry.
            self._update_session({"id": session_id}, {"status": SessionStatus.CONSENT_PENDING.value})
            ready.status = SessionStatus.CONSENT_PENDING.value
            return {
                "session": session,
                "ready": False,
                "missing": ["dyte_meeting"],
                "dyteAuthToken": None,
            }

        return {"session": ready, "ready": True, "missing": [], "dyteAuthToken": dyte_auth_token}

    def load_for_candidate(self, session_id: str, user_id: int) -> BuddyInterviewSession:
        """Loads a session and checks candidate ownership. Orchestrator routes and
        similar callers use this before mutating the session."""
        session = self._find_by_id(session_id)
        if not session:
            raise NotFoundError(f"Buddy session {session_id} not found")
        if session.user_id != user_id:
            raise ForbiddenError("You are not permitted to access this Buddy session.")
        return session

    def mark_room_entered(self, session_id: str, user_id: int) -> None:
        """Emits `session.room_entered` the FIRST time a session requests a realtime
        token. Idempotent — the candidate UI re-mints tokens on reconnect, so we
        rely on `AuditLogService.append_once()` to dedupe by (sessionId, action).
        Best-effort: any failure is logged inside AuditLogService and never
        bubbles to the caller, so the realtime token endpoint stays unaffected."""
        self.audit_log.append_once(session_id, "candidate", user_id, "session.room_entered")

    def record_feedback(self, session_id: str, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """Inserts a feedback row into `alan_interview_session_feedback`.
        No state-machine transition — feedback is accepted regardless of current
        session status so a network retry can never hard-block the user."""
        # Ownership check — raises ForbiddenError if session doesn't belong to user_id.
        self.load_for_candidate(session_id, user_id)

        feedback = BuddyInterviewSessionFeedback(
            session_id=session_id,
            rating=payload.get("rating"),
            tags=payload.get("tags"),
            comment=payload.get("comment"),
        )
        with db_session() as s:
            s.add(feedback)
            s.flush()
        saved = feedback

        self.audit_log.append(
            session_id,
            "candidate",
            user_id,
            "session.feedback_submitted",
            {
                "feedbackId": saved.id,
                "rating": saved.rating,
                "tagCount": len(saved.tags) if saved.tags else 0,
                "hasComment": bool(saved.comment),
            },
        )

        return {
            "feedbackId": saved.id,
            "sessionId": session_id,
            "createdAt": _iso(saved.created_at),
        }

    def abandon_session(
        self, session_id: str, user_id: int, reason: str, turn_count: int = 0
    ) -> BuddyInterviewSession:
        """Transitions the session to `abandoned` and fires the
        `INTERVIEW_ABANDONED` Mixpanel event. Accepts a `reason` string
        (e.g. 'timeout', 'candidate_left', 'admin_action') so funnels can
        distinguish voluntary exits from forced ones.

        Caller must pass the turn count at the point of abandonment (or 0 if the
        interview had not yet started) — the entity has no stored counter so the
        caller derives it from the turns already persisted."""
        session = self.load_for_candidate(session_id, user_id)
        return self._apply_abandon(session, "candidate", user_id, reason, turn_count)

    def abandon_stale_session(
        self, session: BuddyInterviewSession, reason: str, turn_count: int = 0
    ) -> BuddyInterviewSession:
        """System-initiated abandonment used by the stale-session sweeper cron
        (VE-5042: `AbandonStaleSessionsService`). Unlike `abandon_session` it
        skips the candidate ownership check (there is no candidate in the loop) and
        records the audit entry as actor `system` (reason `'timeout'`). The caller
        passes the already-loaded session (from the sweep query) plus its turn
        count so we avoid a redundant re-fetch."""
        return self._apply_abandon(session, "system", None, reason, turn_count)

    def _apply_abandon(
        self,
        session: BuddyInterviewSession,
        actor_type: str,
        actor_id: Optional[int],
        reason: str,
        turn_count: int,
    ) -> BuddyInterviewSession:
        """Shared abandonment core: guards the transition, flips the row to
        `abandoned`, and emits the audit + Mixpanel trail. Actor context differs
        between candidate-initiated exits and the system sweeper."""
        from_status = session.status
        self.assert_transition(from_status, SessionStatus.ABANDONED)

        # Conditional update (guarded on the status we loaded) closes the race
        # between reading the session and writing it — e.g. the sweeper picks up a
        # session and the candidate completes it a moment later. If the row is no
        # longer in `from_status`, zero rows match and we must NOT emit an abandon
        # audit/Mixpanel trail for a session that actually moved on. `abandoned` is
        # terminal, so a re-read seeing it is authoritative.
        self._update_session(
            {"id": session.id, "status": from_status}, {"status": SessionStatus.ABANDONED.value}
        )
        saved = self._find_by_id(session.id) or session
        if saved.status != SessionStatus.ABANDONED.value:
            return saved
        session.status = SessionStatus.ABANDONED.value

        self.audit_log.append(
            saved.id, actor_type, actor_id, "session.abandoned", {"reason": reason, "turn_count": turn_count}
        )
        self.mp.track(
            BUDDY_EVENTS["INTERVIEW_ABANDONED"], saved.id, {"reason": reason, "turn_count": turn_count}
        )
        return saved

    def load_by_id(self, session_id: str) -> BuddyInterviewSession:
        """Unchecked load for reviewer / admin flows."""
        session = self._find_by_id(session_id)
        if not session:
            raise NotFoundError(f"Buddy session {session_id} not found")
        return session

    def assert_transition(
        self, from_: Union[SessionStatus, str], to: Union[SessionStatus, str]
    ) -> None:
        """Validates a proposed status change against the forward-transition graph.
        Exported for callers (orchestrator, post-session pipeline) that need to
        perform their own transitions."""
        from_value = _status_value(from_)
        to_value = _status_value(to)
        if from_value == to_value:
            return
        try:
            from_status = SessionStatus(from_value)
        except ValueError:
            from_status = None
        allowed = FORWARD_TRANSITIONS.get(from_status, []) if from_status is not None else []
        if to_value not in [a.value for a in allowed]:
            raise UnprocessableEntityError(f"Illegal session transition: {from_value} → {to_value}")

    def is_terminal(self, status: Union[SessionStatus, str, None]) -> bool:
        value = _status_value(status)
        return value in (
            SessionStatus.COMPLETED.value,
            SessionStatus.FAILED.value,
            SessionStatus.ABANDONED.value,
        )

    def _upsert_profile_snapshot(self, user_id: int, payload: dict[str, Any]) -> BuddyProfileSnapshot:
        """Snapshots the profile payload. Deduped via `(user_id, checksum)` unique
        key so resubmitting the same resume + LinkedIn does not create duplicate
        snapshots.

        If the candidate frontend did not provide profile sources we fall back to
        the platform's existing record on `developer_detail` + `user_list_v4`
        (resume, LinkedIn URL, profile summary, name, email, role/years of
        experience). This keeps the snapshot non-empty so claim extraction has
        something to work with — the frontend would otherwise have to fetch and
        forward all of this for every interview launch.
        """
        source_types: list[str] = []
        profile: dict[str, Any] = {"roleApplied": payload.get("roleApplied")}
        if payload.get("resumeUrl"):
            source_types.append("resume")
            profile["resumeUrl"] = payload["resumeUrl"]
        if payload.get("linkedinUrl"):
            source_types.append("linkedin")
            profile["linkedinUrl"] = payload["linkedinUrl"]
        if _js_truthy(payload.get("applicationData")):
            source_types.append("application_form")
            profile["applicationData"] = payload["applicationData"]

        # Fallback: pull what the platform already knows about this candidate so
        # the snapshot isn't empty when the launcher only knows trackChallengeId.
        if len(source_types) == 0 or not _js_truthy(profile.get("applicationData")):
            platform_profile = self._load_platform_profile(user_id)
            if platform_profile["resume"] and not profile.get("resumeUrl"):
                source_types.append("resume")
                profile["resumeUrl"] = platform_profile["resume"]
            if _js_truthy(platform_profile["parsedResume"]) and not _js_truthy(profile.get("parsedResume")):
                # Resume already parsed by supply-flow's resume-parser pipeline.
                # We forward the structured JSON (work history, education, skills,
                # etc.) so ClaimExtractionService doesn't have to re-fetch + re-parse
                # the PDF — Buddy only ever needs the parsed shape.
                if "resume" not in source_types:
                    source_types.append("resume")
                profile["parsedResume"] = platform_profile["parsedResume"]
            if platform_profile["linkedinUrl"] and not profile.get("linkedinUrl"):
                source_types.append("linkedin")
                profile["linkedinUrl"] = platform_profile["linkedinUrl"]
            if (
                platform_profile["summary"]
                or platform_profile["fullName"]
                or platform_profile["email"]
                or platform_profile["yearsOfExperience"] is not None
            ) and not _js_truthy(profile.get("applicationData")):
                source_types.append("application_form")
                profile["applicationData"] = {
                    "fullName": platform_profile["fullName"],
                    "email": platform_profile["email"],
                    "summary": platform_profile["summary"],
                    "yearsOfExperience": platform_profile["yearsOfExperience"],
                    "githubUrl": platform_profile["githubUrl"],
                }

        if len(source_types) == 0:
            # Still record an empty snapshot so the FK on alan_interview_sessions is
            # satisfied; downstream claim extraction will mark the session as
            # `claim_extraction_failed` if nothing is parseable.
            source_types.append("none")

        checksum = hashlib.sha256(
            _js_json({"userId": user_id, "profile": profile}).encode("utf-8")
        ).hexdigest()[:64]

        with db_session() as s:
            existing = s.scalars(
                select(BuddyProfileSnapshot)
                .where(BuddyProfileSnapshot.user_id == user_id)
                .where(BuddyProfileSnapshot.checksum == checksum)
                .limit(1)
            ).first()
            if existing:
                return existing

            snapshot = BuddyProfileSnapshot(
                user_id=user_id,
                source_types=source_types,
                raw_profile=profile,
                checksum=checksum,
            )
            s.add(snapshot)
            s.flush()
            return snapshot

    def _load_platform_profile(self, user_id: int) -> dict[str, Any]:
        """Pulls the candidate-relevant fields from `developer_detail` + `user_list_v4`
        so we can hydrate a Buddy profile snapshot without forcing the candidate
        launcher to round-trip the platform first.

        `parsed_resume_data` is the JSON-stringified output of supply-flow's
        resume-parser pipeline (work history, education, skills, summary, etc.).
        It's the richest input we can feed to claim extraction — Buddy never
        needs to re-parse the PDF itself.
        """
        dev = None
        user = None
        try:
            with db_session() as s:
                dev = s.execute(
                    select(
                        DeveloperDetail.resume,
                        DeveloperDetail.parsed_resume_data,
                        DeveloperDetail.linkedin_url,
                        DeveloperDetail.github_url,
                        DeveloperDetail.summary,
                        DeveloperDetail.years_of_experience,
                    )
                    .where(DeveloperDetail.user_id == user_id)
                    .limit(1)
                ).first()
        except Exception:  # noqa: BLE001
            # best-effort fallback; missing developer_detail => snapshot stays empty
            pass
        try:
            with db_session() as s:
                user = s.execute(
                    select(UserListV4.full_name, UserListV4.email).where(UserListV4.id == user_id).limit(1)
                ).first()
        except Exception:  # noqa: BLE001
            # ignore — claim extraction will degrade gracefully
            pass
        parsed_resume: Optional[dict[str, Any]] = None
        if dev is not None and dev.parsed_resume_data:
            try:
                decoded = json.loads(dev.parsed_resume_data)
                # JS `decoded && typeof decoded === 'object'`: any object or
                # array — including an empty `{}` / `[]`, which are truthy in JS.
                if decoded is not None and isinstance(decoded, (dict, list)):
                    parsed_resume = decoded  # type: ignore[assignment]
            except Exception:  # noqa: BLE001
                # fall through — the row may hold legacy plain text or invalid JSON;
                # the resume + summary fallback still seed the snapshot.
                pass
        return {
            "resume": dev.resume if dev is not None else None,
            "parsedResume": parsed_resume,
            "linkedinUrl": dev.linkedin_url if dev is not None else None,
            "githubUrl": dev.github_url if dev is not None else None,
            "summary": dev.summary if dev is not None else None,
            "yearsOfExperience": dev.years_of_experience if dev is not None else None,
            "fullName": user.full_name if user is not None else None,
            "email": user.email if user is not None else None,
        }
