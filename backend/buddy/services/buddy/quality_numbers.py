"""The Quality tab of the monitoring page: how good Buddy's own work was in the last days.

Everything is read from what the interviews saved, nothing is measured again. A number without data is None, and the page
shows "not measured": an empty week must never look like a perfect one.
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import select

from buddy.db import db_session
from buddy.models.buddy import BuddyAuditLog, BuddyInterviewPlan, BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn
from buddy.models.buddy.buddy_learner import BuddyQuestionCheck
from buddy.models.buddy.buddy_local_turn_timing import BuddyLocalTurnTiming
from buddy.services.admin.buddy_monitoring_service import BuddyMonitoringService
from buddy.services.buddy import local_turn_timing_service as timings
from buddy.services.buddy import transcript_check
from buddy.services.buddy.blueprint import live, scoring, talk_bank
from buddy.services.buddy.types.enums import SessionStatus, TurnRole
from buddy.timeutil import utc_now

DAYS = (7, 30, 90)
BANKS = {"skills": ("Skills", "skill"), "cases": ("Case studies", "case"), "behaviour": ("Behaviour", "beh")}
# What a label means for the person who reads the page. "first" = written before questions had labels.
LABELS = {"first": "First set, in use", "live": "Approved, in use", "checked": "Checked, in use", "draft": "Not checked yet", "retired": "Taken out"}
MOST_REPORTED = 5


def _share(part: float, whole: float) -> Optional[float]:
    return round(part / whole, 4) if whole else None


def numbers(days: int) -> dict[str, Any]:
    now = utc_now()
    since = now - timedelta(days=days)
    S, T = BuddyInterviewSession, BuddyInterviewTurn
    with db_session() as s:
        ended = [row for row in s.execute(select(S.id, S.status, S.mock_setup, S.mock_feedback).where(
            S.interview_type == "mock_interview", S.completed_at >= since)) if live.is_blueprint(row.mock_setup)]
        # An extra round shares the report of its first interview, so it would count twice.
        reports = [row.mock_feedback for row in ended if isinstance(row.mock_feedback, dict) and row.mock_feedback.get("result")
                   and not row.mock_setup["setup"].get("extraRoundOf")]
        started = [row.id for row in s.execute(select(S.id, S.mock_setup).where(S.interview_type == "mock_interview", S.started_at >= since))
                   if live.is_blueprint(row.mock_setup)]
        alone = {session_id: ((kept or {}).get("without_model") or {}).get("total", 0) for session_id, kept in s.execute(
            select(BuddyInterviewState.session_id, BuddyInterviewState.followup_per_stage).where(BuddyInterviewState.session_id.in_(started)))}
        turns = Counter(s.scalars(select(T.session_id).where(T.session_id.in_(started), T.role == TurnRole.CANDIDATE.value)))
        calls = BuddyMonitoringService._llm_calls(s, since, now + timedelta(seconds=1))
        # A reply that was taken back (the person went on talking) was never heard, and its turn is gone.
        silence = list(s.scalars(select(BuddyLocalTurnTiming.total_silence_ms).join(T, T.id == BuddyLocalTurnTiming.interviewer_turn_id)
                                 .where(BuddyLocalTurnTiming.created_at >= since, BuddyLocalTurnTiming.total_silence_ms.is_not(None))))
        listens = list(s.scalars(select(BuddyAuditLog.payload).where(
            BuddyAuditLog.action == transcript_check.ACTION, BuddyAuditLog.created_at >= since)))
        checks = s.execute(select(BuddyQuestionCheck.question, BuddyQuestionCheck.created_at).where(BuddyQuestionCheck.kind == "report")).all()
        ids = [row.id for row in ended if isinstance(row.mock_feedback, dict) and row.mock_feedback.get("result")]
        plans = s.execute(select(BuddyInterviewPlan.session_id, BuddyInterviewPlan.plan_json, BuddyInterviewState.followup_per_stage)
                          .join(BuddyInterviewState, BuddyInterviewState.session_id == BuddyInterviewPlan.session_id)
                          .where(BuddyInterviewPlan.session_id.in_(ids))).all()
    final = {row.id: row.mock_feedback for row in ended}
    rows = [row for report in reports for row in report.get("questions") or []]
    return {
        "days": days, "interviews": len(reports),
        "scoredAnswers": sum(row.get("score") is not None and row.get("repeats") is None for row in rows) if reports else None,
        "secondLook": _second_look(reports), "transcript": _transcript(reports, listens),
        "live": _live_points([(plan, kept or {}, final[sid]) for sid, plan, kept in plans]), "repeated": _repeated([plan for _, plan, _ in plans]),
        "people": _people(), "backup": _backup(alone, turns, calls), "silence": _silence(silence),
        "failed": _failed(ended, reports, rows), "badQuestions": _bad_questions([q for q, at in checks if at >= since], bool(started or checks)),
        "labels": _labels(),
    }


def _second_look(reports: list[dict]) -> dict[str, Any]:
    """How many scored answers were judged again, and how often the looks were more than half a point apart."""
    scored = looked = differed = 0
    for report in reports:
        answers = {row["id"] for row in report.get("questions") or [] if row.get("score") is not None and row.get("repeats") is None}
        again = {group: saved["again"] for group, saved in (report.get("judged") or {}).items() if group in answers and saved.get("again")}
        sign = (report.get("indicators") or {}).get("agreement") or {}
        # A third look is only taken when two differ. For the answers that never get one, the sign names the worst.
        apart = {group for group, more in again.items() if len(more) > 1}
        if (sign.get("value") or 0) > scoring.LOOKS_AGREE and sign.get("questionId") in again:
            apart.add(sign["questionId"])
        scored, looked, differed = scored + len(answers), looked + len(again), differed + len(apart)
    return {"answers": looked if scored else None, "share": _share(looked, scored), "differed": differed if looked else None,
            "differedShare": _share(differed, looked)}


def _transcript(reports: list[dict], listens: list[Any]) -> dict[str, Any]:
    """`doubt` = the average share of answers in an interview that Buddy did not hear clearly."""
    clear = [value for report in reports if (value := ((report.get("indicators") or {}).get("transcript") or {}).get("value")) is not None]
    heard = [x for x in listens if isinstance(x, dict)]
    checked = sum((x.get("total") or 0) - (x.get("unreadable") or 0) for x in heard)
    differ = sum(len(x.get("answers") or []) for x in heard)
    return {"doubt": round(sum(100 - value for value in clear) / len(clear) / 100, 4) if clear else None, "interviews": len(clear),
            "listenedAgain": checked or None, "differed": differ if checked else None, "differedShare": _share(differ, checked)}


def _live_points(interviews: list[tuple[dict, dict, dict]]) -> dict[str, Any]:
    """The points Buddy noticed while talking, against those the scorer found afterwards. A low share means that Buddy asks
    about things people already said. The last answer to a question is not judged live, so a few points are always missing."""
    same = whole = 0
    for plan, kept, report in interviews:
        proved = {point["point"] for row in report.get("questions") or [] for point in row.get("right") or []}
        open_points = {text for row in report.get("questions") or [] for text in row.get("missing") or []}
        for number, stage in enumerate(live.all_stages(plan), 1):
            noticed = (kept.get(f"practice_{number}") or {}).get("said") or []
            for n, point in enumerate(stage.get("points") or [], 1):
                if point["point"] in proved | open_points and f"practice_{number}" in kept:
                    whole += 1
                    same += (n in noticed) == (point["point"] in proved)
    return {"points": whole or None, "share": _share(same, whole)}


def _repeated(plans: list[dict]) -> dict[str, Any]:
    """Interviews in which a question came again, because this person has had every one that fits."""
    again = sum(any("one is repeated" in note for note in plan.get("notes") or []) for plan in plans)
    return {"interviews": again if plans else None, "share": _share(again, len(plans))}


def _people() -> dict[str, Any]:
    """How far Buddy is from people, once two of them have scored the 40 answers."""
    from buddy.services.buddy.questions import ratings

    found = (ratings.sheet("")["result"] or {}) if ratings.anyone() else {}
    buddy = [x["distance"] for x in (found.get("buddy") or {}).values() if x.get("distance") is not None]
    return {"buddy": round(sum(buddy) / len(buddy), 2) if buddy else None, "eachOther": (found.get("people") or {}).get("distance")}


def _backup(alone: dict[str, int], turns: Counter, calls: list[Any]) -> dict[str, Any]:
    """Turns where the main model did not answer: prepared follow-ups took over, or the small model answered a question."""
    whole, without = sum(turns.values()), sum(alone.values())
    small = sum(call.call_type == "m4_blueprint_backup" and not call.is_error for call in calls)
    return {"turns": without if whole else None, "allTurns": whole or None, "share": _share(min(without, whole), whole), "smallModel": small if whole else None}


def _silence(values: list[int]) -> dict[str, Any]:
    found = timings._summary(values)
    typical = found["medianMs"]
    level = None if typical is None else "good" if typical <= timings.GOOD_TOTAL_SILENCE_MS else "slow" if typical <= timings.SLOW_TOTAL_SILENCE_MS else "too_slow"
    return {"replies": found["count"] or None, "typicalMs": typical, "slowMs": found["p95Ms"], "worstMs": found["maxMs"], "level": level}


def _failed(ended: list[Any], reports: list[dict], rows: list[dict]) -> dict[str, Any]:
    return {"interviews": sum(row.status == SessionStatus.FAILED.value for row in ended) if ended else None, "allInterviews": len(ended) or None,
            "answers": sum(row.get("state") == "failed" for row in rows) if reports else None}


def _bad_questions(refs: list[str], measured: bool) -> dict[str, Any]:
    counts, texts = Counter(refs), _question_texts() if refs else {}
    return {"reports": len(refs) if measured else None, "questions": len(counts) if measured else None,
            "most": [{"question": texts.get(ref, "A question that is no longer in the bank"), "reports": n} for ref, n in counts.most_common(MOST_REPORTED)]}


def _question_texts() -> dict[str, str]:
    out = {}
    for bank, (_, kind) in BANKS.items():
        for record in talk_bank.every_record(bank):
            text = record.get("question") or next(iter((record.get("parts") or {}).values()), {}).get("question") or record.get("title") or ""
            out[f"{kind}:{record['id']}"] = out[record["id"]] = text
    return out


def _labels() -> list[dict[str, Any]]:
    """Questions by label for each bank. This is how it is now, whatever period is chosen."""
    notes, out = talk_bank.labels(), []
    for bank, (title, _) in BANKS.items():
        usable = {record["id"] for record in talk_bank._bank(bank)}
        counts = Counter(notes.get(record["id"], {}).get("label") or ("first" if record["id"] in usable else "draft") for record in talk_bank.every_record(bank))
        out.append({"bank": bank, "title": title, "usable": len(usable), "total": sum(counts.values()),
                    "labels": [{"key": key, "label": LABELS.get(key, key.replace("_", " ").capitalize()), "count": n} for key, n in counts.most_common()]})
    return out
