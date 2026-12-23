"""Expert agreement and fairness (PRD gaps 1 and 5).

People rate finished interviews BLIND — transcript and code only, no Buddy
scores — and this module compares Buddy with them:

* recommendation agreement (advance / review / do not advance) against the
  raters' majority, with the confusion matrix
* rater-to-rater agreement and Cohen's kappa (is the rubric itself clear?)
* overall score difference (1-5) and the false non-advance rate (experts say
  advance, Buddy says do not advance)
* the same broken down by group — spoken vs typed answers, transcript quality
  as the raters judged it, interview track — to see whether Buddy is harsher
  than people for any group

Targets are the PRD's proposals (85% agreement, at most 5% false non-advance);
below 20 rated interviews the report says the sample is too small.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from statistics import mean
from typing import Any, Optional

from sqlalchemy import desc, func, select

from buddy.db import db_session

RECOMMENDATIONS = ("advance", "review", "do_not_advance")
TRANSCRIPT_QUALITY = ("accurate", "minor_errors", "major_errors")
TARGET_AGREEMENT = 0.85
MAX_FALSE_NON_ADVANCE = 0.05
MIN_SAMPLE = 20
_TECH_LEVEL = {"strong_hire": "advance", "hire": "advance", "lean_hire": "review", "no_hire": "do_not_advance"}
_DOMAIN = {"pass": "advance", "fail": "do_not_advance"}


# ── Buddy's side ──────────────────────────────────────────────────────────────
def buddy_verdict(session: Any, report: Optional[dict], track_scores: list[float]) -> dict[str, Any]:
    """Buddy's recommendation on the same three-way scale, and an overall 1-5 score."""
    from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

    report = report or {}
    assessment = report.get("assessment") or {}
    overall = None
    if session.interview_type == BUDDY_TECH_INTERVIEW_TYPE:
        rec = _TECH_LEVEL.get(report.get("hireLevel") or "", "review")
        overall = report.get("weightedScore")
    else:
        decision = (report.get("decision") or {}).get("decision") if isinstance(report.get("decision"), dict) else None
        if decision in _DOMAIN:
            rec = _DOMAIN[decision]
        elif session.recommended_action == "proceed_to_next_stage":
            rec = "advance"
        elif session.recommended_action == "fraud_ops_review":
            rec = "do_not_advance"
        else:
            rec = "review"
        overall = round(mean(track_scores), 2) if track_scores else None
    if assessment.get("status") in ("incomplete", "review"):
        rec = "review"
    return {"recommendation": rec, "overall": float(overall) if overall is not None else None,
            "status": assessment.get("status")}


# ── rating ───────────────────────────────────────────────────────────────────
def _role(s: Any, session: Any) -> Optional[str]:
    """The role as the candidate applied, else the challenge's name (without the "Buddy ... —" prefix)."""
    if session.role_applied:
        return session.role_applied
    from buddy.models.platform import Dv2Challenge, Dv2TrackChallenge

    tc = s.get(Dv2TrackChallenge, session.track_challenge_id)
    ch = s.get(Dv2Challenge, tc.challenge_id) if tc is not None else None
    name = (ch.challenge_name if ch is not None else "") or ""
    return name.split("—", 1)[-1].strip() or None


def queue(rater: Optional[str] = None, limit: int = 200) -> list[dict[str, Any]]:
    """Finished interviews to rate, newest first, without Buddy's result."""
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.models.buddy.buddy_expert_rating import BuddyExpertRating
    from buddy.services.buddy.types.enums import SessionStatus

    with db_session() as s:
        sessions = s.scalars(select(BuddyInterviewSession).where(BuddyInterviewSession.status == SessionStatus.COMPLETED.value)
                             .order_by(desc(BuddyInterviewSession.completed_at)).limit(limit)).all()
        counts = dict(s.execute(select(BuddyExpertRating.session_id, func.count()).group_by(BuddyExpertRating.session_id)).all())
        mine = set(s.scalars(select(BuddyExpertRating.session_id).where(BuddyExpertRating.rater == rater))) if rater else set()
        return [{"sessionId": x.id, "role": _role(s, x), "track": x.interview_type,
                 "completedAt": x.completed_at.isoformat() + "Z" if x.completed_at else None,
                 "ratings": int(counts.get(x.id, 0)), "ratedByYou": x.id in mine} for x in sessions]


def blind_material(session_id: str) -> dict[str, Any]:
    """What a rater sees: the role, the questions and answers, the final code —
    nothing Buddy concluded."""
    from buddy.errors import NotFoundError
    from buddy.models.buddy import BuddyInterviewSession, BuddyInterviewTurn
    from buddy.tech.models import BuddyCodeSnapshot

    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        if session is None:
            raise NotFoundError(f"Interview {session_id} not found")
        turns = s.scalars(select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == session_id)
                          .order_by(BuddyInterviewTurn.sequence_num)).all()
        transcript = [{"role": t.role, "text": t.content_text or "", "typed": t.input_mode == "typed"} for t in turns]
        snaps = s.scalars(select(BuddyCodeSnapshot).where(BuddyCodeSnapshot.session_id == session_id)
                          .order_by(BuddyCodeSnapshot.section_id, BuddyCodeSnapshot.seq)).all()
        last: dict[str, Any] = {}
        for snap in snaps:
            last[snap.section_id] = {"sectionId": snap.section_id, "language": snap.language, "code": snap.code}
        return {"sessionId": session_id, "role": _role(s, session), "track": session.interview_type,
                "transcript": transcript, "code": list(last.values())}


def save_rating(session_id: str, rater: str, body: dict[str, Any]) -> dict[str, Any]:
    from buddy.errors import BadRequestError, NotFoundError
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.models.buddy.buddy_expert_rating import BuddyExpertRating

    rater = " ".join(str(rater or "").split())[:80]
    rec = body.get("recommendation")
    if not rater:
        raise BadRequestError("Enter your name or initials as the rater")
    if rec not in RECOMMENDATIONS:
        raise BadRequestError("recommendation must be advance, review or do_not_advance")
    overall = body.get("overall")
    if overall is not None and not (isinstance(overall, (int, float)) and 1 <= float(overall) <= 5):
        raise BadRequestError("overall must be between 1 and 5")
    quality = body.get("transcriptQuality")
    if quality is not None and quality not in TRANSCRIPT_QUALITY:
        raise BadRequestError("transcriptQuality must be accurate, minor_errors or major_errors")
    skills = {str(k)[:60]: float(v) for k, v in (body.get("skills") or {}).items()
              if isinstance(v, (int, float)) and 1 <= float(v) <= 5}
    with db_session() as s:
        if s.get(BuddyInterviewSession, session_id) is None:
            raise NotFoundError(f"Interview {session_id} not found")
        row = s.scalars(select(BuddyExpertRating).where(BuddyExpertRating.session_id == session_id,
                                                       BuddyExpertRating.rater == rater)).first()
        if row is None:
            row = BuddyExpertRating(session_id=session_id, rater=rater, recommendation=rec)
            s.add(row)
        row.recommendation, row.overall, row.transcript_quality = rec, overall, quality
        row.skills, row.notes = skills or None, (str(body.get("notes") or "")[:4000] or None)
    return {"saved": True, "sessionId": session_id, "rater": rater}


# ── statistics (pure; unit-tested) ───────────────────────────────────────────
def majority(recs: list[str]) -> str:
    counts = Counter(recs).most_common()
    if len(counts) > 1 and counts[0][1] == counts[1][1]:
        return "review"                      # people disagree: the middle answer
    return counts[0][0]


def cohen_kappa(a: list[str], b: list[str]) -> Optional[float]:
    if len(a) != len(b) or not a:
        return None
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return round((observed - expected) / (1 - expected), 3) if expected < 1 else 1.0


def summarise(items: list[dict[str, Any]]) -> dict[str, Any]:
    """items: [{"buddy": {recommendation, overall}, "experts": [{recommendation, overall, ...}], "groups": {...}}]."""
    n = len(items)
    agree = [it["buddy"]["recommendation"] == majority([e["recommendation"] for e in it["experts"]]) for it in items]
    matrix = {e: {a: 0 for a in RECOMMENDATIONS} for e in RECOMMENDATIONS}
    diffs = []
    adv_total = adv_missed = 0
    for it in items:
        consensus = majority([e["recommendation"] for e in it["experts"]])
        matrix[consensus][it["buddy"]["recommendation"]] += 1
        expert_overall = [e["overall"] for e in it["experts"] if e.get("overall") is not None]
        if it["buddy"].get("overall") is not None and expert_overall:
            diffs.append(it["buddy"]["overall"] - mean(expert_overall))
        if consensus == "advance":
            adv_total += 1
            adv_missed += it["buddy"]["recommendation"] == "do_not_advance"
    pairs = [it for it in items if len(it["experts"]) >= 2]
    a = [it["experts"][0]["recommendation"] for it in pairs]
    b = [it["experts"][1]["recommendation"] for it in pairs]
    return {
        "interviews": n,
        "agreement": round(sum(agree) / n, 3) if n else None,
        "confusion": matrix,                           # rows: experts' majority, columns: Buddy
        "overallMeanDiff": round(mean(diffs), 2) if diffs else None,        # + = Buddy scores higher than people
        "overallMeanAbsDiff": round(mean(abs(d) for d in diffs), 2) if diffs else None,
        "falseNonAdvance": round(adv_missed / adv_total, 3) if adv_total else None,
        "expertAdvanceCases": adv_total,
        "raterPairs": len(pairs),
        "raterAgreement": round(sum(x == y for x, y in zip(a, b)) / len(pairs), 3) if pairs else None,
        "raterKappa": cohen_kappa(a, b) if len(pairs) >= 2 else None,
    }


def _groups(items: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    by: dict[str, list] = defaultdict(list)
    for it in items:
        by[it["groups"].get(key) or "unknown"].append(it)
    out = []
    for name, group in sorted(by.items()):
        s = summarise(group)
        out.append({"group": name, "interviews": s["interviews"], "agreement": s["agreement"],
                    "overallMeanDiff": s["overallMeanDiff"],
                    "buddyAdvanceRate": round(sum(i["buddy"]["recommendation"] == "advance" for i in group) / len(group), 3),
                    "expertAdvanceRate": round(sum(majority([e["recommendation"] for e in i["experts"]]) == "advance"
                                                   for i in group) / len(group), 3)})
    return out


# ── reviewers' own decisions (switch `reviewer_tracking`) ────────────────────
_DECISIONS = {"approve_proceed": "advance", "reject": "do_not_advance"}


def reviewer_decisions() -> dict[str, Any]:
    """Each interview's latest approve / reject next to Buddy's recommendation.

    Reviewers have seen Buddy's result when they decide, so agreement here is
    higher than in the blind ratings: read it as "how often is Buddy
    overruled", not as accuracy. When Buddy said "review" it left the decision
    to them, so those are counted apart."""
    from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSession, BuddyReviewerDisposition, BuddyTrackScore

    with db_session() as s:
        latest: dict[str, Any] = {}
        for d in s.scalars(select(BuddyReviewerDisposition).where(BuddyReviewerDisposition.action.in_(list(_DECISIONS)))
                           .order_by(BuddyReviewerDisposition.created_at)):
            latest[d.session_id] = d
        items = []
        for sid, d in latest.items():
            session = s.get(BuddyInterviewSession, sid)
            if session is None:
                continue
            fr = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == sid)
                           .order_by(desc(BuddyFinalReport.generated_at)).limit(1)).first()
            scores = [float(x) for x in s.scalars(select(BuddyTrackScore.score).where(BuddyTrackScore.session_id == sid))
                      if x is not None]
            buddy = buddy_verdict(session, fr.report if fr else None, scores)["recommendation"]
            decision = _DECISIONS[d.action]
            items.append({
                "sessionId": sid, "role": _role(s, session), "track": session.interview_type, "buddy": buddy,
                "reviewer": decision, "reviewerId": d.reviewer_user_id, "notes": d.notes, "at": d.created_at.isoformat() + "Z",
                "outcome": "left_to_reviewer" if buddy == "review" else "agreed" if buddy == decision else "overruled",
            })
    items.sort(key=lambda i: i["at"], reverse=True)
    items.sort(key=lambda i: i["outcome"] != "overruled")  # overruled first, newest first
    clear = [i for i in items if i["outcome"] != "left_to_reviewer"]
    overruled = sum(i["outcome"] == "overruled" for i in clear)
    return {"decided": len(items), "leftToReviewer": len(items) - len(clear), "comparable": len(clear),
            "overruled": overruled, "overruledRate": round(overruled / len(clear), 3) if clear else None,
            "rejectedAdvance": sum(i["outcome"] == "overruled" and i["buddy"] == "advance" for i in clear),
            "approvedNonAdvance": sum(i["outcome"] == "overruled" and i["buddy"] == "do_not_advance" for i in clear),
            "minSample": MIN_SAMPLE, "interviews": items}


# ── report ───────────────────────────────────────────────────────────────────
def report() -> dict[str, Any]:
    from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSession, BuddyInterviewTurn, BuddyTrackScore
    from buddy.models.buddy.buddy_expert_rating import BuddyExpertRating

    with db_session() as s:
        ratings = s.scalars(select(BuddyExpertRating).order_by(BuddyExpertRating.created_at)).all()
        by_session: dict[str, list] = defaultdict(list)
        for r in ratings:
            by_session[r.session_id].append({"rater": r.rater, "recommendation": r.recommendation, "overall": r.overall,
                                             "transcriptQuality": r.transcript_quality})
        items = []
        for sid, experts in by_session.items():
            session = s.get(BuddyInterviewSession, sid)
            if session is None:
                continue
            fr = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == sid)
                           .order_by(desc(BuddyFinalReport.generated_at)).limit(1)).first()
            scores = [float(x) for x in s.scalars(select(BuddyTrackScore.score).where(BuddyTrackScore.session_id == sid)) if x is not None]
            modes = Counter(m or "voice" for m in s.scalars(select(BuddyInterviewTurn.input_mode).where(
                BuddyInterviewTurn.session_id == sid, BuddyInterviewTurn.role == "candidate")))
            mode = ("typed" if modes.get("typed") and not modes.get("voice") else
                    "mixed" if modes.get("typed") else "spoken")
            quality = Counter(e["transcriptQuality"] for e in experts if e["transcriptQuality"]).most_common(1)
            items.append({
                "sessionId": sid,
                "buddy": buddy_verdict(session, fr.report if fr else None, scores),
                "experts": experts,
                "groups": {"inputMode": mode, "transcriptQuality": quality[0][0] if quality else None,
                           "track": session.interview_type},
            })
    summary = summarise(items)
    enough = summary["interviews"] >= MIN_SAMPLE
    return {
        "summary": summary,
        "targets": {"agreement": TARGET_AGREEMENT, "maxFalseNonAdvance": MAX_FALSE_NON_ADVANCE, "minSample": MIN_SAMPLE},
        "verdict": ("not enough rated interviews yet" if not enough else
                    "meets the targets" if (summary["agreement"] or 0) >= TARGET_AGREEMENT
                    and (summary["falseNonAdvance"] or 0) <= MAX_FALSE_NON_ADVANCE else "below the targets"),
        "fairness": {"inputMode": _groups(items, "inputMode"), "transcriptQuality": _groups(items, "transcriptQuality"),
                     "track": _groups(items, "track")},
        "interviews": [{"sessionId": it["sessionId"], "buddy": it["buddy"]["recommendation"],
                        "experts": majority([e["recommendation"] for e in it["experts"]]),
                        "raters": len(it["experts"]), **it["groups"]} for it in items],
    }
