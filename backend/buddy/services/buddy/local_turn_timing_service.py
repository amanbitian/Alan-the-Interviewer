"""Local-only: per-reply audio timing (see `BuddyLocalTurnTiming`).

The question this answers is "how long does the candidate sit in silence after
they stop talking, and where does that time go". Nothing here is on the
interview's critical path: every write is best effort and never raises.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from buddy.db import db_session
from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn
from buddy.models.buddy.buddy_local_turn_timing import BuddyLocalTurnTiming

logger = logging.getLogger("buddy.local_turn_timing")

# A duration outside this range is a clock problem (a suspended laptop, a
# changed system clock), not a measurement.
MAX_DURATION_MS = 10 * 60 * 1000

# What a conversation tolerates before it feels broken. Used only to colour the
# reviewer's table and to phrase the summary.
GOOD_TOTAL_SILENCE_MS = 3_000
SLOW_TOTAL_SILENCE_MS = 6_000

_SERVER_FIELDS = (
    "candidate_turn_id",
    "transcript_source",
    "answer_audio_ms",
    "stt_latency_ms",
    "brain_processing_ms",
    "server_total_ms",
)
_CLIENT_FIELDS = (
    "end_of_speech_wait_ms",
    "round_trip_ms",
    "speech_start_delay_ms",
    "total_silence_ms",
    "playback_via",
    "voice_name",
    "voice_local",
)


def _parse(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _span_ms(start: Optional[datetime], end: Optional[datetime]) -> Optional[int]:
    """`end − start` in ms, or None when either is missing or the span is not a
    plausible measurement."""
    if start is None or end is None:
        return None
    ms = int(round((end - start).total_seconds() * 1000))
    return ms if 0 <= ms <= MAX_DURATION_MS else None


def _clean_ms(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    ms = int(round(value))
    return ms if 0 <= ms <= MAX_DURATION_MS else None


def client_timing_from_timestamps(body: dict) -> dict:
    """The browser sends the four moments it observed (its own clock, so the
    differences are exact even if that clock is wrong); the durations are
    derived here so every reader computes them the same way."""
    last_speech = _parse(body.get("lastSpeechAt"))
    submitted = _parse(body.get("answerSubmittedAt"))
    received = _parse(body.get("responseReceivedAt"))
    playing = _parse(body.get("playbackStartedAt"))
    voice_local = body.get("voiceLocal")
    return {
        "end_of_speech_wait_ms": _span_ms(last_speech, submitted),
        "round_trip_ms": _span_ms(submitted, received),
        "speech_start_delay_ms": _span_ms(received, playing),
        # No detected voice (a silent turn) → measure from the submit instead.
        "total_silence_ms": _span_ms(last_speech or submitted, playing),
        "playback_via": (str(body.get("playbackVia") or "")[:16] or None),
        "voice_name": (str(body.get("voiceName") or "")[:120] or None),
        "voice_local": None if voice_local is None else int(bool(voice_local)),
    }


def _upsert(session_id: str, interviewer_turn_id: str, values: dict, fields: tuple[str, ...]) -> bool:
    try:
        # The server's and the browser's timing for one question can arrive at the
        # same moment: both find no row and both insert, and the second insert hits
        # the unique key. Seen live; once more then finds the row and updates it.
        for attempt in range(2):
            try:
                with db_session() as s:
                    row = s.scalars(
                        select(BuddyLocalTurnTiming).where(BuddyLocalTurnTiming.interviewer_turn_id == interviewer_turn_id)
                    ).first()
                    if row is None:
                        row = BuddyLocalTurnTiming(session_id=session_id, interviewer_turn_id=interviewer_turn_id)
                        s.add(row)
                    elif row.session_id != session_id:
                        return False
                    for name in fields:
                        if name in values:
                            setattr(row, name, values[name])
                return True
            except IntegrityError:
                if attempt:
                    raise
        return False
    except Exception as err:  # noqa: BLE001 - timing must never fail a turn
        logger.warning(
            "[BuddyTiming] could not store turn timing %s",
            {"sessionId": session_id, "interviewerTurnId": interviewer_turn_id, "error": str(err)},
        )
        return False


def record_server_timing(
    session_id: str,
    interviewer_turn_id: Optional[str],
    *,
    candidate_turn_id: Optional[str] = None,
    transcript_source: Optional[str] = None,
    answer_audio_seconds: Optional[float] = None,
    stt_latency_ms: Optional[int] = None,
    brain_processing_ms: Optional[int] = None,
    server_total_ms: Optional[int] = None,
) -> bool:
    if not interviewer_turn_id:
        return False
    return _upsert(
        session_id,
        interviewer_turn_id,
        {
            "candidate_turn_id": candidate_turn_id,
            "transcript_source": (transcript_source or None) and str(transcript_source)[:32],
            "answer_audio_ms": _clean_ms(answer_audio_seconds * 1000) if answer_audio_seconds is not None else None,
            "stt_latency_ms": _clean_ms(stt_latency_ms),
            "brain_processing_ms": _clean_ms(brain_processing_ms),
            "server_total_ms": _clean_ms(server_total_ms),
        },
        _SERVER_FIELDS,
    )


def record_client_timing(session_id: str, interviewer_turn_id: str, body: dict) -> bool:
    """Stores the browser half. The turn must be an interviewer turn of this
    session — a timing report cannot be attached to someone else's interview."""
    try:
        with db_session() as s:
            turn = s.get(BuddyInterviewTurn, interviewer_turn_id)
            if turn is None or turn.session_id != session_id:
                return False
    except Exception as err:  # noqa: BLE001
        logger.warning("[BuddyTiming] turn lookup failed %s", {"sessionId": session_id, "error": str(err)})
        return False
    values = client_timing_from_timestamps(body)
    stored = _upsert(session_id, interviewer_turn_id, values, _CLIENT_FIELDS)
    if stored:
        logger.info(
            "[BuddyTiming] reply reached the candidate %s",
            {
                "sessionId": session_id,
                "interviewerTurnId": interviewer_turn_id,
                "totalSilenceMs": values["total_silence_ms"],
                "endOfSpeechWaitMs": values["end_of_speech_wait_ms"],
                "roundTripMs": values["round_trip_ms"],
                "speechStartDelayMs": values["speech_start_delay_ms"],
                "voiceLocal": values["voice_local"],
            },
        )
    return stored


def _percentile(values: list[int], q: float) -> Optional[int]:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return ordered[idx]


def _summary(values: list[Optional[int]]) -> dict:
    present = [v for v in values if v is not None]
    return {
        "count": len(present),
        "medianMs": _percentile(present, 0.5),
        "p95Ms": _percentile(present, 0.95),
        "maxMs": max(present) if present else None,
    }


def session_audio_timing(session_id: str) -> dict:
    """Every reply of a session in order, plus a summary and the largest
    contributor to the silence."""
    with db_session() as s:
        turn_rows = s.execute(
            select(
                BuddyInterviewTurn.id, BuddyInterviewTurn.sequence_num, BuddyInterviewTurn.brain_processing_duration_ms
            ).where(BuddyInterviewTurn.session_id == session_id)
        ).all()
        seq_by_turn = {tid: seq for tid, seq, _brain in turn_rows}
        # The model time is already on the candidate turn the reply answered.
        brain_by_turn = {tid: brain for tid, _seq, brain in turn_rows}
        rows = list(
            s.scalars(select(BuddyLocalTurnTiming).where(BuddyLocalTurnTiming.session_id == session_id)).all()
        )
        turns = [
            {
                "interviewerTurnId": r.interviewer_turn_id,
                "sequenceNum": seq_by_turn[r.interviewer_turn_id],
                "transcriptSource": r.transcript_source,
                "answerAudioMs": r.answer_audio_ms,
                "sttLatencyMs": r.stt_latency_ms,
                "brainProcessingMs": (
                    r.brain_processing_ms
                    if r.brain_processing_ms is not None
                    else brain_by_turn.get(r.candidate_turn_id or "")
                ),
                "serverTotalMs": r.server_total_ms,
                "endOfSpeechWaitMs": r.end_of_speech_wait_ms,
                "roundTripMs": r.round_trip_ms,
                "speechStartDelayMs": r.speech_start_delay_ms,
                "totalSilenceMs": r.total_silence_ms,
                "playbackVia": r.playback_via,
                "voiceName": r.voice_name,
                "voiceLocal": None if r.voice_local is None else bool(r.voice_local),
            }
            # A row whose reply was rolled back (answer continuation) has no turn any more.
            for r in rows
            if r.interviewer_turn_id in seq_by_turn
        ]
    turns.sort(key=lambda t: t["sequenceNum"])

    parts = {
        "endOfSpeechWaitMs": "waiting to be sure the candidate had finished",
        "sttLatencyMs": "speech recognition",
        "brainProcessingMs": "the model deciding what to say",
        "speechStartDelayMs": "the voice starting",
    }
    medians = {key: _summary([t[key] for t in turns])["medianMs"] for key in parts}
    known = {k: v for k, v in medians.items() if v is not None}
    largest = max(known, key=lambda k: known[k]) if known else None

    total = _summary([t["totalSilenceMs"] for t in turns])
    if total["medianMs"] is None:
        verdict = "not_measured"
    elif total["medianMs"] <= GOOD_TOTAL_SILENCE_MS:
        verdict = "good"
    elif total["medianMs"] <= SLOW_TOTAL_SILENCE_MS:
        verdict = "slow"
    else:
        verdict = "too_slow"

    return {
        "sessionId": session_id,
        "turns": turns,
        "summary": {
            "totalSilence": total,
            "endOfSpeechWait": _summary([t["endOfSpeechWaitMs"] for t in turns]),
            "speechRecognition": _summary([t["sttLatencyMs"] for t in turns]),
            "model": _summary([t["brainProcessingMs"] for t in turns]),
            "roundTrip": _summary([t["roundTripMs"] for t in turns]),
            "speechStartDelay": _summary([t["speechStartDelayMs"] for t in turns]),
            "largestPart": largest,
            "largestPartLabel": parts.get(largest) if largest else None,
            "verdict": verdict,
            "goodBelowMs": GOOD_TOTAL_SILENCE_MS,
            "slowAboveMs": SLOW_TOTAL_SILENCE_MS,
        },
    }
