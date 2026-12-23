"""Port of `test/server/unit/services/alan/StartInterviewMode.test.ts`."""
from __future__ import annotations

from datetime import datetime

from buddy.services.buddy.start_interview_mode import resolve_start_interview_mode, started_at_for_mode
from buddy.services.buddy.types.enums import SessionStatus

TURN = {"id": "q1", "sequenceNum": 1}


# ── resolveStartInterviewMode ────────────────────────────────────────────────
def test_is_a_fresh_start_for_a_ready_session_the_normal_path():
    assert resolve_start_interview_mode(SessionStatus.READY, None) == "fresh"


def test_is_a_fresh_start_for_every_non_in_progress_status_whatever_turns_exist():
    for status in (
        SessionStatus.CREATED,
        SessionStatus.CONSENT_PENDING,
        SessionStatus.DEVICE_CHECK,
        SessionStatus.READY,
    ):
        assert resolve_start_interview_mode(status, TURN) == "fresh"
        assert resolve_start_interview_mode(status, None) == "fresh"
        # The ORM column holds the string value — same answer.
        assert resolve_start_interview_mode(status.value, TURN) == "fresh"
        assert resolve_start_interview_mode(status.value, None) == "fresh"


def test_resumes_an_in_progress_session_that_already_has_a_question_on_record():
    assert resolve_start_interview_mode(SessionStatus.IN_PROGRESS, TURN) == "resume"
    assert resolve_start_interview_mode(SessionStatus.IN_PROGRESS.value, TURN) == "resume"
    # An ORM entity (any object) is "a turn on record".
    assert resolve_start_interview_mode("in_progress", object()) == "resume"


def test_repairs_an_in_progress_session_that_never_got_its_first_turn():
    assert resolve_start_interview_mode(SessionStatus.IN_PROGRESS, None) == "repair"
    assert resolve_start_interview_mode(SessionStatus.IN_PROGRESS.value, None) == "repair"


# ── startedAtForMode ─────────────────────────────────────────────────────────
EARLIER = datetime(2026, 11, 1, 10, 0, 0)
NOW = datetime(2026, 11, 4, 12, 0, 0)


def test_stamps_now_on_a_fresh_start():
    assert started_at_for_mode("fresh", None, NOW) is NOW
    assert started_at_for_mode("fresh", EARLIER, NOW) is NOW


def test_never_touches_started_at_on_a_resume():
    assert started_at_for_mode("resume", EARLIER, NOW) is None
    assert started_at_for_mode("resume", None, NOW) is None


def test_keeps_the_timestamp_the_failed_attempt_stamped_on_a_repair_else_now():
    assert started_at_for_mode("repair", EARLIER, NOW) is EARLIER
    assert started_at_for_mode("repair", None, NOW) is NOW
