"""Port of `server/services/alan/ChronologyEngineService.ts`.

T006 — chronology engine, core 3 rules:
 1. Overlapping employment    (>1 month overlap between two employments)
 2. Timeline gap              (>6 month gap between consecutive nodes)
 3. Education-employment overlap (full-time work + full-time education)

T033 expands this to all 8 rules in the design (concurrent freelance OK,
pre-graduation employment, sub-tenure jumps, etc.) — same pipeline, just
additional rule functions plugged into `run_rules`.

Issues are persisted to `alan_timeline_issues`. The prompt selector picks
up high/medium severity issues to inject reconciliation prompts; the post-
session pipeline includes them in the report.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import delete, select

from buddy.config import get_properties
from buddy.db import db_session
from buddy.models.buddy import BuddyRiskFlag, BuddyTimelineIssue, BuddyTimelineNode
from buddy.repositories.buddy.buddy_timeline_issue_repository import BuddyTimelineIssueRepository
from buddy.services.buddy.types.enums import Severity

logger = logging.getLogger("buddy.chronology_engine_service")


@dataclass
class DateRange:
    start_month: int  # months since epoch (year 0 based: year*12 + month-1)
    end_month: int


@dataclass
class ScopedNode:
    node: BuddyTimelineNode
    range: DateRange


MAX_GAP_MONTHS = 6
MAX_OVERLAP_MONTHS = 1

_YYYYMM_RE = re.compile(r"([0-9]{4})-([0-9]{2})")
# JS regexes without the `u` flag: `\b` is an ASCII word boundary and `/i` folds ASCII
# only (so "éjunior" matches /\bjunior\b/ in JS) — hence re.ASCII. JS `.` also excludes
# \r, \u2028 and \u2029, which Python's `.` would match.
_JS_DOT = r"[^\n\r\u2028\u2029]"
_JUNIOR_PATTERNS = re.compile(
    rf"\b(junior|jr\.?|entry{_JS_DOT}?level|associate|intern)\b", re.IGNORECASE | re.ASCII
)
_SENIOR_PATTERNS = re.compile(r"\b(senior|sr\.?|lead|principal|staff|director|vp|head of)\b", re.IGNORECASE | re.ASCII)
_PARTTIME_HINT = re.compile(
    rf"\b(part{_JS_DOT}?time|intern|internship|contract|freelance)\b", re.IGNORECASE | re.ASCII
)


def _new_issue(
    session_id: str,
    issue_id: str,
    type_: str,
    severity: Severity,
    description: str,
    related_node_ids: list[str],
) -> BuddyTimelineIssue:
    return BuddyTimelineIssue(
        id=str(uuid.uuid4()),
        session_id=session_id,
        issue_id=issue_id,
        type=type_,
        severity=severity.value,
        description=description,
        related_node_ids=related_node_ids,
    )


def _is_present(value: Optional[str]) -> bool:
    return isinstance(value, str) and value.strip().lower() == "present"


_analysis_ctx = threading.local()


class ChronologyEngineService:
    @property
    def _present_month(self) -> Optional[str]:
        """B8 (improved mode only): the month an `end_date: "present"` maps to —
        the session's creation month, so a rescore later gives the same answer.
        Per-thread: the service is a container singleton shared by job threads."""
        return getattr(_analysis_ctx, "present_month", None)

    @_present_month.setter
    def _present_month(self, value: Optional[str]) -> None:
        _analysis_ctx.present_month = value

    def analyze(self, session_id: str) -> list[BuddyTimelineIssue]:
        try:
            return self._analyze(session_id)
        finally:
            self._present_month = None

    def _analyze(self, session_id: str) -> list[BuddyTimelineIssue]:
        with db_session() as s:
            nodes = list(
                s.scalars(select(BuddyTimelineNode).where(BuddyTimelineNode.session_id == session_id)).all()
            )
            self._present_month = self._session_month(s, session_id) if get_properties().improved else None
        scoped: list[ScopedNode] = []
        for n in nodes:
            r = self._parse_range(n)
            if r is not None:
                scoped.append(ScopedNode(node=n, range=r))

        issues = self._run_rules(session_id, scoped)
        if len(issues) == 0:
            return []
        # Insert-or-update on `uq_timeline_issues_session_id` (session + issue
        # id): the analysis can run twice for one session (VE-5277) and must
        # refresh the existing issue rows instead of failing on the unique key.
        with db_session() as s:
            BuddyTimelineIssueRepository().insert_or_update(
                s, issues, ["type", "severity", "description", "related_node_ids"]
            )

        # High-severity timeline issues surface as risk flags so the routing
        # engine can short-circuit on chronology problems.
        high_severity = [i for i in issues if i.severity == Severity.HIGH.value]
        if len(high_severity) > 0:
            with db_session() as s:
                s.execute(
                    delete(BuddyRiskFlag)
                    .where(BuddyRiskFlag.session_id == session_id)
                    .where(BuddyRiskFlag.flag == "timeline_high_severity")
                    .execution_options(synchronize_session=False)
                )
            with db_session() as s:
                s.add_all(
                    [
                        BuddyRiskFlag(
                            id=str(uuid.uuid4()),
                            session_id=session_id,
                            flag="timeline_high_severity",
                            severity=Severity.HIGH.value,
                            description=f"{i.type}: {i.description}",
                        )
                        for i in high_severity
                    ]
                )
        return issues

    def _run_rules(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        """Pluggable rule runner. Each rule returns issue rows; caller persists the union."""
        return [
            *self._detect_employment_overlap(session_id, nodes),
            *self._detect_gaps(session_id, nodes),
            *self._detect_education_employment_overlap(session_id, nodes),
            *self._detect_concurrent_multi_employment(session_id, nodes),
            *self._detect_sub_tenure_jumps(session_id, nodes),
            *self._detect_yoe_inconsistency(session_id, nodes),
            *self._detect_seniority_jump(session_id, nodes),
            *self._detect_pre_graduation_full_time_work(session_id, nodes),
            *self._detect_future_start_date(session_id, nodes),
            *self._detect_recent_trailing_gap(session_id, nodes),
            *self._detect_concurrent_present_employment(session_id, nodes),
        ]

    def _detect_future_start_date(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        """BC-032 / CHR-010 — employment start_date later than today. Distinct
        from CHR-008 (future end_date). High severity."""
        now_month = self._to_months(self._current_year_month())
        if now_month is None:
            return []
        issues: list[BuddyTimelineIssue] = []
        employments = [n for n in nodes if n.node.type == "employment"]
        for e in employments:
            if e.range.start_month > now_month:
                issues.append(
                    _new_issue(
                        session_id,
                        f"tl_future_start_{e.node.node_id}",
                        "future_start_date",
                        Severity.HIGH,
                        f"{e.node.label} starts {e.node.start_date}, which is later than today",
                        [e.node.node_id],
                    )
                )
        return issues

    def _detect_recent_trailing_gap(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        """BC-032 / CHR-011 — recent trailing gap of 3 to 12 months between the
        most recent employment end_date and today, when end_date is NOT
        "present" / null. Medium severity. Complements CHR-009 (>12 months)
        which produces a long-unemployment signal; CHR-011 surfaces "ambiguous
        current employment status" so the chronology stage probes "what have
        you been doing since"."""
        employments = [n for n in nodes if n.node.type == "employment"]
        if len(employments) == 0:
            return []
        # Only fires when there is no current ("present") employment — i.e. every
        # employment has an explicit end_date in the past.
        any_open = any(self._is_open(e.node) for e in employments)
        if any_open:
            return []
        now_month = self._to_months(self._current_year_month())
        if now_month is None:
            return []
        last = employments[0]
        for e in employments[1:]:
            if e.range.end_month > last.range.end_month:
                last = e
        gap = now_month - last.range.end_month
        if gap < 3 or gap > 12:
            return []
        return [
            _new_issue(
                session_id,
                f"tl_recent_trailing_gap_{last.node.node_id}",
                "recent_trailing_gap",
                Severity.MEDIUM,
                f"Most recent role ({last.node.label}) ended {gap} months ago — ambiguous current employment status",
                [last.node.node_id],
            )
        ]

    def _detect_concurrent_present_employment(
        self, session_id: str, nodes: list[ScopedNode]
    ) -> list[BuddyTimelineIssue]:
        """BC-032 / CHR-012 — two or more employments with end_date = "present"
        (null in our storage) whose date ranges overlap. Catches concurrent
        founder/executive roles or moonlighting. High severity."""
        open_employments = [n for n in nodes if n.node.type == "employment" and self._is_open(n.node)]
        if len(open_employments) < 2:
            return []
        issues: list[BuddyTimelineIssue] = []
        for i in range(len(open_employments)):
            for j in range(i + 1, len(open_employments)):
                a = open_employments[i]
                b = open_employments[j]
                # Both run to "now" so they always overlap from max(start) to now.
                overlap_start = max(a.range.start_month, b.range.start_month)
                overlap_months = a.range.end_month - overlap_start
                if overlap_months > MAX_OVERLAP_MONTHS:
                    issues.append(
                        _new_issue(
                            session_id,
                            f"tl_concurrent_present_{a.node.node_id}_{b.node.node_id}",
                            "concurrent_present_employment",
                            Severity.HIGH,
                            f"{a.node.label} and {b.node.label} are both marked as current (present) "
                            f"and overlap by ~{overlap_months} months",
                            [a.node.node_id, b.node.node_id],
                        )
                    )
        return issues

    def _detect_employment_overlap(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        issues: list[BuddyTimelineIssue] = []
        employments = [n for n in nodes if n.node.type == "employment"]
        for i in range(len(employments)):
            for j in range(i + 1, len(employments)):
                a = employments[i]
                b = employments[j]
                overlap = min(a.range.end_month, b.range.end_month) - max(
                    a.range.start_month, b.range.start_month
                )
                if overlap > MAX_OVERLAP_MONTHS:
                    issues.append(
                        _new_issue(
                            session_id,
                            f"tl_overlap_{a.node.node_id}_{b.node.node_id}",
                            "employment_overlap",
                            Severity.HIGH if overlap > 6 else Severity.MEDIUM,
                            f"{a.node.label} overlaps {b.node.label} by {overlap} months",
                            [a.node.node_id, b.node.node_id],
                        )
                    )
        return issues

    def _detect_gaps(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        issues: list[BuddyTimelineIssue] = []
        # Python's sort is stable, like Array.prototype.sort in modern V8.
        sorted_nodes = sorted(nodes, key=lambda x: x.range.start_month)
        for i in range(1, len(sorted_nodes)):
            previous = sorted_nodes[i - 1]
            current = sorted_nodes[i]
            gap = current.range.start_month - previous.range.end_month
            if gap > MAX_GAP_MONTHS:
                issues.append(
                    _new_issue(
                        session_id,
                        f"tl_gap_{previous.node.node_id}_{current.node.node_id}",
                        "timeline_gap",
                        Severity.HIGH if gap > 12 else Severity.MEDIUM,
                        f"{gap} month gap between {previous.node.label} and {current.node.label}",
                        [previous.node.node_id, current.node.node_id],
                    )
                )
        return issues

    def _detect_concurrent_multi_employment(
        self, session_id: str, nodes: list[ScopedNode]
    ) -> list[BuddyTimelineIssue]:
        """T033 #4 — Concurrent multi-employment: more than 2 simultaneous
        non-freelance employments active in the same month is anomalous."""
        employments = [n for n in nodes if n.node.type in ("employment", "freelance")]
        if len(employments) < 3:
            return []
        month_occupancy: dict[int, list[ScopedNode]] = {}
        for e in employments:
            for m in range(e.range.start_month, e.range.end_month + 1):
                month_occupancy.setdefault(m, []).append(e)
        offenders: dict[str, None] = {}  # insertion-ordered set
        peak_count = 0
        peak_month = 0
        for m, lst in month_occupancy.items():
            full_time = [x for x in lst if x.node.type == "employment"]
            if len(full_time) > 2:
                for f in full_time:
                    offenders.setdefault(f.node.node_id, None)
                if len(full_time) > peak_count:
                    peak_count = len(full_time)
                    peak_month = m
        if len(offenders) == 0:
            return []
        offender_ids = list(offenders.keys())
        return [
            _new_issue(
                session_id,
                f"tl_concurrent_{'_'.join(offender_ids)[:30]}",
                "concurrent_multi_employment",
                Severity.HIGH if peak_count > 3 else Severity.MEDIUM,
                f"{peak_count} simultaneous full-time employments around {self._from_months(peak_month)}",
                offender_ids,
            )
        ]

    def _detect_sub_tenure_jumps(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        """T033 #5 — Sub-tenure jumps: 4 or more employment changes within any
        24-month window. Two-job churn is normal; four+ in 2 years suggests
        either fraud or extreme instability worth probing."""
        employments = sorted(
            [n for n in nodes if n.node.type == "employment"], key=lambda x: x.range.start_month
        )
        if len(employments) < 4:
            return []
        i = 0
        while i + 3 < len(employments):
            window = employments[i : i + 4]
            span = window[-1].range.start_month - window[0].range.start_month
            if span <= 24:
                return [
                    _new_issue(
                        session_id,
                        f"tl_sub_tenure_{window[0].node.node_id}",
                        "sub_tenure_jumps",
                        Severity.HIGH if span <= 12 else Severity.MEDIUM,
                        f"{len(window)} employment changes within {span} months — short tenures warrant explanation",
                        [w.node.node_id for w in window],
                    )
                ]
            i += 1
        return []

    def _detect_yoe_inconsistency(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        """T033 #6 — YoE consistency check: claimed years of experience significantly
        exceeds calculable non-overlapping work history from timeline nodes."""
        issues: list[BuddyTimelineIssue] = []
        employments = [n for n in nodes if n.node.type in ("employment", "freelance")]
        if len(employments) == 0:
            return issues

        # Calculate total unique working months (non-overlapping)
        months: set[int] = set()
        for emp in employments:
            for m in range(emp.range.start_month, emp.range.end_month + 1):
                months.add(m)
        calculated_yoe = math.floor(len(months) / 12)

        # No metadata column on BuddyTimelineNode — surface the calculated YoE
        # as a low-severity flag so reviewers can validate against the candidate's
        # stated experience during the interview.
        if calculated_yoe < 1 and len(employments) >= 2:
            # Multiple employment nodes but less than 1 calculable year — likely
            # overlapping date ranges that compress the total, worth flagging.
            issues.append(
                _new_issue(
                    session_id,
                    f"tl_yoe_{session_id[:8]}",
                    "yoe_inconsistency",
                    Severity.LOW,
                    f"Timeline contains {len(employments)} employment nodes but only ~{calculated_yoe} "
                    f"non-overlapping year(s) of work history",
                    [],
                )
            )
        return issues

    def _detect_seniority_jump(self, session_id: str, nodes: list[ScopedNode]) -> list[BuddyTimelineIssue]:
        """T033 #7 — Seniority jump detection: job title jumps from junior/mid to
        senior/lead in less than 2 years."""
        issues: list[BuddyTimelineIssue] = []
        employments = sorted(
            [n for n in nodes if n.node.type == "employment"], key=lambda x: x.range.start_month
        )
        for i in range(len(employments) - 1):
            prev = employments[i]
            nxt = employments[i + 1]
            is_junior_to_senior = bool(_JUNIOR_PATTERNS.search(prev.node.label or "")) and bool(
                _SENIOR_PATTERNS.search(nxt.node.label or "")
            )
            months_between = nxt.range.start_month - prev.range.start_month

            if is_junior_to_senior and months_between < 24:
                issues.append(
                    _new_issue(
                        session_id,
                        f"tl_seniority_jump_{prev.node.node_id}_{nxt.node.node_id}",
                        "implausible_progression",
                        Severity.HIGH if months_between < 12 else Severity.MEDIUM,
                        f'Seniority jump from "{prev.node.label}" to "{nxt.node.label}" in only {months_between} months',
                        [prev.node.node_id, nxt.node.node_id],
                    )
                )
        return issues

    def _detect_pre_graduation_full_time_work(
        self, session_id: str, nodes: list[ScopedNode]
    ) -> list[BuddyTimelineIssue]:
        """T033 #8 — Pre-graduation full-time employment: full-time employment that
        starts more than 12 months before graduation while education is in progress."""
        issues: list[BuddyTimelineIssue] = []
        educations = [n for n in nodes if n.node.type == "education"]
        # No metadata column — exclude nodes whose label hints at part-time/internship
        full_time_employments = [
            n for n in nodes if n.node.type == "employment" and not _PARTTIME_HINT.search(n.node.label or "")
        ]

        for edu in educations:
            # Flag employment that starts MORE than 12 months before graduation
            # while the education is still in progress
            for emp in full_time_employments:
                emp_start_before_grad = edu.range.end_month - emp.range.start_month
                if emp_start_before_grad > 12 and emp.range.start_month >= edu.range.start_month:
                    issues.append(
                        _new_issue(
                            session_id,
                            f"tl_pregradwork_{edu.node.node_id}_{emp.node.node_id}",
                            "education_employment_overlap",
                            Severity.LOW,
                            f'Full-time role "{emp.node.label}" started {math.floor(emp_start_before_grad / 12)}+ '
                            f'years before graduation from "{edu.node.label}"',
                            [edu.node.node_id, emp.node.node_id],
                        )
                    )
        return issues

    def _from_months(self, months: int) -> str:
        year = math.floor(months / 12)
        # JS `%` keeps the dividend's sign (Python's follows the divisor).
        month = int(math.fmod(months, 12)) + 1
        return f"{year}-{str(month).rjust(2, '0')}"

    def _detect_education_employment_overlap(
        self, session_id: str, nodes: list[ScopedNode]
    ) -> list[BuddyTimelineIssue]:
        issues: list[BuddyTimelineIssue] = []
        educations = [n for n in nodes if n.node.type == "education"]
        employments = [n for n in nodes if n.node.type == "employment"]
        for e in educations:
            for j in employments:
                overlap = min(e.range.end_month, j.range.end_month) - max(
                    e.range.start_month, j.range.start_month
                )
                if overlap > MAX_OVERLAP_MONTHS:
                    issues.append(
                        _new_issue(
                            session_id,
                            f"tl_eduwork_{e.node.node_id}_{j.node.node_id}",
                            "education_employment_overlap",
                            Severity.MEDIUM,
                            f"Full-time {j.node.label} overlaps full-time {e.node.label} by {overlap} months",
                            [e.node.node_id, j.node.node_id],
                        )
                    )
        return issues

    def _session_month(self, s, session_id: str) -> str:
        from buddy.models.buddy import BuddyInterviewSession

        created = s.scalar(select(BuddyInterviewSession.created_at).where(BuddyInterviewSession.id == session_id))
        if created is None:
            return self._current_year_month()
        return f"{created.year}-{created.month:02d}"

    def _is_open(self, node: BuddyTimelineNode) -> bool:
        """A current role: no end date, or (B8, improved mode) `"present"`.
        In production mode a "present" node never gets this far — `_to_months`
        drops it in `_parse_range` (the reproduced bug)."""
        return not node.end_date or (self._present_month is not None and _is_present(node.end_date))

    def _parse_range(self, node: BuddyTimelineNode) -> Optional[DateRange]:
        """Parses YYYY-MM strings into integer months so range math is trivial.
        Open-ended ranges (`end_date = None`) treat "now" as the close.

        Production: `end_date = "present"` (what the normaliser writes) parses
        to None and the current role is dropped before any rule runs (B8).
        Improved mode maps "present" to the session's creation month."""
        start = self._to_months(node.start_date)
        if start is None:
            return None
        if self._present_month is not None and _is_present(node.end_date):
            end = self._to_months(self._present_month)
        else:
            end = (
                self._to_months(node.end_date)
                if node.end_date
                else self._to_months(self._current_year_month())
            )
        if end is None:
            return None
        return DateRange(start_month=start, end_month=max(start, end))

    def _to_months(self, yyyymm: Optional[str]) -> Optional[int]:
        if not isinstance(yyyymm, str):
            return None
        match = _YYYYMM_RE.fullmatch(yyyymm)
        if not match:
            return None
        year = int(match.group(1))
        month = int(match.group(2))
        return year * 12 + (month - 1)

    def _current_year_month(self) -> str:
        now = datetime.now(timezone.utc)
        return f"{now.year}-{now.month:02d}"
