"""Local addition: listen to every recorded answer a second time and mark the
answers where the two transcripts differ (Admin → Feature switches).

Speech recognition is never certain, and the model's own confidence missed half
of the wrong answers when it was tried. Two different set-ups rarely make the
same mistake, so a word only one of them heard is worth playing. Whether an
answer is right is still for a person to hear: agreement is not proof.

It runs after the interview, when a reviewer opens the session, so a candidate
never waits for it. It also pauses while somebody is being interviewed. The
result is kept in the audit log under its own action, which no scorer or rule
reads: a doubtful transcript never changes a score by itself.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import timedelta
from difflib import SequenceMatcher
from typing import Any, Callable, Optional

logger = logging.getLogger("buddy.transcript_check")

ACTION = "session.transcript_check"
FINISHED = ("completed", "failed", "abandoned")
MAX_DIFFERENCES = 6
BUSY_WITHIN = timedelta(minutes=2)  # somebody answered this recently: an interview is running
BUSY_WAIT_SECONDS = 5

# ── comparing two transcripts ────────────────────────────────────────────────
_ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_BIG = {"hundred": 100, "thousand": 1000, "million": 1_000_000}
_FILLERS = {"um", "uh", "er", "erm", "hmm", "mm", "ah"}
_SAME = {"cannot": "can't", "ok": "okay", "percent": "%", "ms": "milliseconds", "gonna": "going to", "wanna": "want to"}


def _is_number(w: str) -> bool:
    return w in _ONES or w in _TENS or w in _BIG


def words(text: str) -> list[str]:
    """Lower-case words without fillers; "two hundred and fifty" and "250" become the same."""
    raw = re.findall(r"%|\d+(?:\.\d+)?|[a-z]+(?:'[a-z]+)*", re.sub(r"(?<=\d),(?=\d{3})", "", text.lower().replace("’", "'")))
    out: list[str] = []
    i = 0
    while i < len(raw):
        w = raw[i]
        if not _is_number(w):
            if w not in _FILLERS:
                out.extend(_SAME.get(w, w).split())
            i += 1
            continue
        total = part = 0
        last = None  # "one nine" are two numbers, "twenty one" is one
        while i < len(raw):
            w = raw[i]
            if w == "and" and last in _BIG and i + 1 < len(raw) and _is_number(raw[i + 1]) and raw[i + 1] not in _BIG:
                i += 1
                continue
            if w in _BIG and last is not None:
                part = max(part, 1) * _BIG[w]
                if _BIG[w] > 100:
                    total, part = total + part, 0
            elif w in _BIG and last is None:
                part = _BIG[w]
            elif w in _TENS and (last is None or last in _BIG):
                part += _TENS[w]
            elif w in _ONES and (last is None or last in _BIG or (last in _TENS and 0 < _ONES[w] < 10)):
                part += _ONES[w]
            else:
                break
            last = w
            i += 1
        out.append(str(total + part))
    return out


def differences(first: str, second: str) -> list[dict[str, str]]:
    """Where two transcripts of one answer differ: `wrote` is in the interview's
    transcript, `heard` is what the second listen understood instead."""
    a, b = words(first), words(second)
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        one, two = a[i1:i2], b[j1:j2]
        if op == "equal" or "".join(one) == "".join(two):  # "fast api" and "fastapi"
            continue
        out.append({"wrote": " ".join(one), "heard": " ".join(two)})
    return out


# ── one session ──────────────────────────────────────────────────────────────
_running: dict[str, dict[str, int]] = {}
_lock = threading.Lock()


def _stored(session_id: str) -> Optional[dict[str, Any]]:
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyAuditLog

    with db_session() as s:
        payload = s.scalars(select(BuddyAuditLog.payload).where(
            BuddyAuditLog.session_id == session_id, BuddyAuditLog.action == ACTION).limit(1)).first()
    return payload if isinstance(payload, dict) else None


def _answers(session_id: str) -> list[tuple[str, str, str]]:
    """(turn id, transcript, recording) of every spoken answer."""
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewTurn as T

    with db_session() as s:
        rows = s.execute(select(T.id, T.content_text, T.audio_gcs_path).where(
            T.session_id == session_id, T.role == "candidate", T.audio_gcs_path.is_not(None)).order_by(T.sequence_num))
        return [(i, text or "", path) for i, text, path in rows]


def _somebody_is_being_interviewed() -> bool:
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewSession as S, BuddyInterviewTurn as T
    from buddy.timeutil import utc_now

    with db_session() as s:
        return s.scalars(select(T.id).join(S, S.id == T.session_id).where(
            S.status == "in_progress", T.created_at >= utc_now() - BUSY_WITHIN).limit(1)).first() is not None


def session_check(session_id: str) -> dict[str, Any]:
    """What the reviewer sees. Starts the second listen the first time.
    `state`: off | not_finished | unavailable | running | done."""
    from buddy.container import Container
    from buddy.db import db_session
    from buddy.errors import NotFoundError
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.services.buddy import feature_switches as fs
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    def reply(state: str, **more: Any) -> dict[str, Any]:
        return {"sessionId": session_id, "state": state, "done": 0, "total": 0, "unreadable": 0, "answers": [], **more}

    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        if session is None:
            raise NotFoundError(f"Buddy session {session_id} not found")
        status = session.status
    if not fs.is_on(fs.TRANSCRIPT_CHECK):  # as it is now, so earlier interviews can be checked too
        return reply("off")
    stored = _stored(session_id)
    if stored:
        return reply("done", **stored)
    if status not in FINISHED:
        return reply("not_finished")
    stt = Container.get(SpeechToTextService)
    if not stt.is_enabled():
        return reply("unavailable")
    with _lock:
        progress = _running.get(session_id)
        if progress is None:
            answers = _answers(session_id)
            progress = _running[session_id] = {"done": 0, "total": len(answers)}
            threading.Thread(target=_run, args=(stt, session_id, answers, progress), name="buddy-transcript-check",
                             daemon=True).start()
        return reply("running", **progress)


def _second_listener(stt: Any, session_id: str) -> Callable[[str], Optional[str]]:
    """The set-up that differs most from the one the interview used and still
    makes few mistakes. In a test with 72 answers, half of them noisy or worse,
    the larger model with the names found 14 of 16 wrong transcripts of the
    usual model, with one false alarm."""
    from buddy.container import Container
    from buddy.services.buddy.media_service import MediaService
    from buddy.services.buddy.speech_to_text_service import speech_for_session
    from buddy.services.buddy.speech_vocabulary import session_plan_vocabulary

    used, larger = speech_for_session(stt, session_id), stt.larger()
    second = larger or stt
    try:
        names = session_plan_vocabulary(session_id) if second is not used else None
    except Exception as err:  # noqa: BLE001 - the names only help
        logger.warning("[transcript check] no names for %s: %r", session_id, err)
        names = None
    media = Container.get(MediaService)

    def hear(path: str) -> Optional[str]:
        try:
            with media.download(path) as f:
                heard = second.transcribe(f.read(), "", names)
        except (OSError, ValueError):  # deleted, or never saved
            return None
        return heard["text"] if heard else None

    return hear


def _run(stt: Any, session_id: str, answers: list[tuple[str, str, str]], progress: dict[str, int]) -> None:
    from buddy.container import Container
    from buddy.services.buddy.audit_log_service import AuditLogService

    try:
        found, unreadable = [], 0
        hear = _second_listener(stt, session_id)
        for turn_id, text, path in answers:
            while _somebody_is_being_interviewed():
                time.sleep(BUSY_WAIT_SECONDS)
            second = hear(path)
            if second is None:
                unreadable += 1
            else:
                diff = differences(text, second)
                if diff:
                    found.append({"turnId": turn_id, "differences": diff[:MAX_DIFFERENCES], "more": len(diff[MAX_DIFFERENCES:])})
            progress["done"] += 1
        Container.get(AuditLogService).append(session_id, "system", None, ACTION, {
            "done": len(answers), "total": len(answers), "unreadable": unreadable, "answers": found})
    except Exception as err:  # noqa: BLE001 - the page asks again and it starts over
        logger.warning("[transcript check] stopped for %s: %r", session_id, err)
    finally:
        with _lock:
            _running.pop(session_id, None)
