"""Report history (PRD gap 2): rescoring keeps the report it replaces.

`archive_reports(session_id)` copies the session's current final report(s)
and recommendation into `alan_report_versions` before a rescore deletes them;
both rescore paths call it (the post-session pipeline reset and Buddy Tech's
own reset), so whichever runs first archives and the second finds nothing.
`apply_outcome` stamps the new report with its version number and how many
earlier versions exist.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy import func, select

logger = logging.getLogger("buddy.assessment.history")


def archive_reports(session: Any, session_id: str, reason: str = "rescore") -> int:
    """Inside the caller's db session (so it commits or rolls back with the
    delete that follows). Returns how many reports were archived."""
    from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSession
    from buddy.models.buddy.buddy_report_version import BuddyReportVersion

    rows = list(session.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)
                                .order_by(BuddyFinalReport.generated_at)))
    if not rows:
        return 0
    sess = session.get(BuddyInterviewSession, session_id)
    last = session.scalar(select(func.max(BuddyReportVersion.version)).where(BuddyReportVersion.session_id == session_id)) or 0
    for row in rows:
        last += 1
        session.add(BuddyReportVersion(
            session_id=session_id, version=last, schema_version=row.schema_version, report=dict(row.report or {}),
            recommended_action=sess.recommended_action if sess is not None else None,
            recommendation_reason=sess.recommendation_reason if sess is not None else None,
            generated_at=row.generated_at, reason=reason,
        ))
    session.flush()
    logger.info("[ReportHistory] archived %s", {"sessionId": session_id, "reports": len(rows), "lastVersion": last})
    return len(rows)


def version_count(session_id: str) -> int:
    from buddy.db import db_session
    from buddy.models.buddy.buddy_report_version import BuddyReportVersion

    with db_session() as s:
        return int(s.scalar(select(func.count()).select_from(BuddyReportVersion)
                            .where(BuddyReportVersion.session_id == session_id)) or 0)


def list_versions(session_id: str) -> list[dict[str, Any]]:
    """Earlier reports, newest first (summary fields plus the report itself)."""
    from buddy.db import db_session
    from buddy.models.buddy.buddy_report_version import BuddyReportVersion

    with db_session() as s:
        rows = s.scalars(select(BuddyReportVersion).where(BuddyReportVersion.session_id == session_id)
                         .order_by(BuddyReportVersion.version.desc())).all()
        out = []
        for r in rows:
            assessment = (r.report or {}).get("assessment") or {}
            out.append({
                "version": r.version,
                "reason": r.reason,
                "generatedAt": _iso(r.generated_at),
                "supersededAt": _iso(r.superseded_at),
                "recommendedAction": r.recommended_action,
                "recommendationReason": r.recommendation_reason,
                "status": assessment.get("status"),
                "policyVersion": assessment.get("policyVersion"),
                "report": r.report,
            })
        return out


def _iso(dt: Optional[Any]) -> Optional[str]:
    return dt.isoformat() + "Z" if dt is not None else None
