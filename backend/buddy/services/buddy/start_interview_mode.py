"""Port of `server/services/alan/StartInterviewMode.ts`.

How `POST /api/buddy/sessions/:id/start` must behave for a session, decided
from its status and whether an interviewer turn already exists.

  fresh   the normal path: the session is `ready`, flip it to
          `in_progress`, stamp `started_at`, create turn #1.
  resume  the session is already `in_progress` and has a question on
          record. The candidate came back through the launcher (closed
          tab, crash, "my camera died so I reopened the link"): the
          pre-interview pages re-ran and the Ready screen called /start
          again. Nothing may be re-created — `started_at` stays, and the
          latest interviewer turn is returned so the room picks up where
          the interview was. Before this existed the second /start
          inserted another turn #1 and died on `uq_turns_session_seq`,
          which the candidate saw as "Something unexpected happened!".
  repair  the session is `in_progress` but has NO interviewer turn: an
          earlier /start flipped the status and then failed before the
          first turn was saved. Create turn #1 now, keeping the original
          `started_at`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from buddy.services.buddy.types.enums import SessionStatus

StartInterviewMode = Literal["fresh", "resume", "repair"]


def _js_truthy(value: Any) -> bool:
    """JS truthiness of the `latestInterviewerTurn` argument: only `null` /
    `undefined` / `false` / `0` / `NaN` / `''` are falsy — an empty object or
    array (falsy in Python) is still "a turn on record"."""
    if value is None or value is False:
        return False
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return not (value == 0 or value != value)
    if isinstance(value, str):
        return value != ""
    return True


def resolve_start_interview_mode(status: Any, latest_interviewer_turn: Any) -> StartInterviewMode:
    # `status !== SessionStatus.IN_PROGRESS` — the column holds the string
    # value; an enum member compares equal to it as well (str Enum).
    status_value = status.value if isinstance(status, SessionStatus) else status
    if status_value != SessionStatus.IN_PROGRESS.value:
        return "fresh"
    return "resume" if _js_truthy(latest_interviewer_turn) else "repair"


def started_at_for_mode(
    mode: StartInterviewMode, existing: Optional[datetime], now: datetime
) -> Optional[datetime]:
    """The `started_at` value to persist for a mode, or `None` (TS `undefined`)
    when the row must not be touched. A repair keeps the timestamp the failed
    attempt already stamped (duration, chapter offsets and the stale-session
    sweeper all read it) and only falls back to `now` when there is none."""
    if mode == "fresh":
        return now
    if mode == "repair":
        return existing if existing is not None else now
    return None
