"""Port of server/services/alan/brain/scoring/ScorecardPostProcess.ts.

Deterministic post-processing of the M5 v2.9 scorecard, ported from
`run.py` (brain commits 2e8e24a, 4beb5b2 — Nov 11 2026), plus the
projection that keeps this service's existing reviewer fields populated
now that the v2.9 scorecard is the only summariser.

Pure: `BrainScoringPipeline.finish_fraud_stack` calls these on the parsed
scorecard and the report before persisting either.

Scorecards, reports and projections are plain dicts with the TS keys
(PORTING.md rule 5).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

from datetime import datetime
from typing import Any, Optional, Sequence, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import (
    JS_UNDEFINED,
    js_object_keys,
    js_string,
    js_trim,
    js_truthy,
)

# ───────────────────────────────────────────────────────────────────────────
# INCOMPLETE short-circuit — `run.py:_build_incomplete_scorecard`
# ───────────────────────────────────────────────────────────────────────────

INCOMPLETE_SCORECARD_MODEL = "n/a — INCOMPLETE short-circuit"
INCOMPLETE_SCORECARD_HEADLINE = "Interview incomplete — too few substantive answers to score."
_INCOMPLETE_DEFAULT_REASON = "Interview ended before enough substantive answers were collected to score."


class IncompleteScorecardArgs(TypedDict):
    sessionId: str
    userId: Optional[int]
    candidateName: str
    roleTitle: Optional[str]
    #: Tier 2's / call 1's `interviewCompletion.reasoning`, or the Tier 1 trigger.
    reason: Optional[str]
    schemaVersion: str
    promptId: str


def _utc_now() -> datetime:
    """`new Date()` — naive UTC (PORTING.md rule 12). A function so tests can
    freeze the clock."""
    return utc_now()


def _to_iso_string(dt: datetime) -> str:
    """`Date.prototype.toISOString()` — always `YYYY-MM-DDTHH:mm:ss.sssZ`."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _without_undefined(obj: dict[str, Any]) -> dict[str, Any]:
    """An object literal as it reaches JSON: keys whose value is `undefined`
    (an argument the caller left out) are absent, not null."""
    return {k: v for k, v in obj.items() if v is not JS_UNDEFINED}


def build_incomplete_scorecard(args: dict[str, Any]) -> dict[str, Any]:
    """The minimal scorecard an INCOMPLETE session gets WITHOUT running Tier 4,
    Location v2 or the LLM — same top-level keys as a full scorecard so the
    reviewer UI needs no special case (`result` / `severity_label` are the
    INCOMPLETE literal the reference writes; `recommended_action` is the
    `followup_interview` routing the tiered path already persists).

    `args`: `IncompleteScorecardArgs`. Returns the `M5Scorecard` dict plus
    `_provenance` (`M5ScorecardProvenance`).
    """
    now = _utc_now()
    now_iso = _to_iso_string(now)
    raw_reason = args.get("reason")
    if raw_reason is None:
        raw_reason = ""
    if not isinstance(raw_reason, str):
        raise TypeError("(args.reason ?? '').trim is not a function")
    reason = js_trim(raw_reason) or _INCOMPLETE_DEFAULT_REASON
    user_id = args.get("userId")
    role_title = args.get("roleTitle")
    return _without_undefined(
        {
            "schema_version": args.get("schemaVersion", JS_UNDEFINED),
            "overview": _without_undefined(
                {
                    "candidate_name": args.get("candidateName", JS_UNDEFINED),
                    "candidate_user_id": js_string(user_id) if user_id is not None else "",
                    "role_title": role_title if role_title is not None else "",
                    "session_id": args.get("sessionId", JS_UNDEFINED),
                    "report_updated": now_iso[0:10],
                    "result": "INCOMPLETE",
                    "recommended_action": "followup_interview",
                    "fraud_severity": "none",
                    "mean_score": 0,
                    "headline_reason": INCOMPLETE_SCORECARD_HEADLINE,
                    "candidate_summary_bullets": [
                        "Interview ended before enough answers were collected.",
                        "Nothing to evaluate — reinvite recommended.",
                    ],
                    "candidate_summary": "Interview incomplete. Reinvite the candidate for a full session.",
                }
            ),
            "top_cards": {
                "fraud_assessment": {
                    "severity_label": "INCOMPLETE",
                    "patterns": [],
                    "concerns": [],
                    "one_line": "Interview incomplete — no fraud assessment possible with insufficient content.",
                    "human_review_count": 0,
                },
            },
            "concerns_list": [
                {
                    "severity_icon": "info",
                    "title": "Interview incomplete",
                    "description": reason,
                    "related_dimension": "interview_completion",
                    "evidence_refs": [],
                },
            ],
            "resume_authenticity": {
                "fraud_verdict": "INCOMPLETE",
                "fraud_summary": (
                    "Interview ended too early to evaluate resume claims. Follow-up interview recommended."
                ),
                "evidence_refs": [],
            },
            "interview_assessments": [],
            "resume_discrepancies": [],
            "supporting_checks": [],
            "claims_inventory": [],
            "integrity_signals": {},
            "risk_findings": [],
            "domain_expertise": {},
            "practical_tasks": {},
            "fraud_assessment_by_interview": [],
            "evidence_index": [],
            "transcript": [],
            "reviewer_notes": (
                "Interview incomplete — Tier 4 media checks, Location v2 and the scorecard summariser were skipped."
            ),
            "reviewer_notes_evidence_refs": [],
            "_provenance": _without_undefined(
                {
                    "model": INCOMPLETE_SCORECARD_MODEL,
                    "promptId": args.get("promptId", JS_UNDEFINED),
                    "promptVersion": args.get("schemaVersion", JS_UNDEFINED),
                    "seed": None,
                    "systemFingerprint": None,
                    "generatedAt": now_iso,
                    "verdictFieldsSnapped": [],
                }
            ),
        }
    )


# ───────────────────────────────────────────────────────────────────────────
# Curtain v2 soft notes — `run.py:_append_curtain_soft_note`
# ───────────────────────────────────────────────────────────────────────────

_CURTAIN_SOFT_NOTES: dict[str, dict[str, str]] = {
    "HEAVILY_DARK": {
        "title": "Background too dark to verify",
        "description": (
            "The webcam snapshots were too dark across most frames to verify the candidate's environment. "
            "Face is visible but the room context cannot be assessed — treat as inconclusive, not fraud."
        ),
    },
    "HEAVILY_BLURRED": {
        "title": "Background heavily blurred — environment obscured",
        "description": (
            "The background in the webcam snapshots is heavily blurred (Zoom/Teams blur or digital effect) across "
            "most frames, so the candidate's environment cannot be verified — treat as inconclusive, not fraud."
        ),
    },
}


def _get(obj: Any, key: str) -> Any:
    """`obj?.key` on a JSON value: only an object has the keys read here."""
    return obj.get(key) if isinstance(obj, dict) else None


def append_curtain_soft_note(scorecard: dict[str, Any], tier4: Optional[dict[str, Any]] = None) -> Optional[str]:
    """When the curtain pipeline's session verdict is HEAVILY_DARK or
    HEAVILY_BLURRED — non-escalating "could not verify" signals — the reviewer
    must still see that the background check was inconclusive. Deterministic,
    so the surfacing is guaranteed whatever the prompt did. Mutates in place:
      1. a `signal_type: "soft"` entry in `top_cards.fraud_assessment.concerns`,
      2. an info-level entry in `concerns_list`,
      3. one sentence appended to `resume_authenticity.fraud_summary`.
    Returns the label that was surfaced, or None when nothing applied.
    """
    verdict = _get(_get(_get(tier4, "pipelines"), "curtain"), "verdict")
    if not isinstance(verdict, str) or verdict not in _CURTAIN_SOFT_NOTES:
        return None
    title = _CURTAIN_SOFT_NOTES[verdict]["title"]
    description = _CURTAIN_SOFT_NOTES[verdict]["description"]
    card = scorecard

    top_cards = _as_object(card, "top_cards")
    fraud = _as_object(top_cards, "fraud_assessment")
    _as_array(fraud, "concerns").append(
        {
            "pattern": "BACKGROUND_INCONCLUSIVE",
            "signal_type": "soft",
            "observation": f"{title} — {description}",
            "why_concerning": "Inconclusive background check; does not change verdict.",
            "evidence_refs": [],
        }
    )

    _as_array(card, "concerns_list").append(
        {
            "severity_icon": "info",
            "title": title,
            "description": description,
            "related_dimension": "identity",
            "evidence_refs": [],
        }
    )

    resume = _as_object(card, "resume_authenticity")
    fraud_summary = resume.get("fraud_summary")
    summary = fraud_summary if isinstance(fraud_summary, str) else ""
    extra = f" Background check was inconclusive ({verdict.lower().replace('_', ' ')}) — not a fraud signal."
    if js_trim(extra) not in summary:
        resume["fraud_summary"] = js_trim(summary + extra)
    return verdict


def _as_object(parent: dict[str, Any], key: str) -> dict[str, Any]:
    existing = parent.get(key)
    # `existing && typeof existing === 'object' && !Array.isArray(existing)` —
    # an empty object is truthy in JS and is kept.
    if isinstance(existing, dict):
        return existing
    created: dict[str, Any] = {}
    parent[key] = created
    return created


def _as_array(parent: dict[str, Any], key: str) -> list[Any]:
    existing = parent.get(key)
    if isinstance(existing, list):
        return existing
    created: list[Any] = []
    parent[key] = created
    return created


# ───────────────────────────────────────────────────────────────────────────
# Scorecard → this service's reviewer fields (v2.9 as the only summariser)
# ───────────────────────────────────────────────────────────────────────────

#: v2.9 `interview_assessments[].category_key` → the dimension rows this
#: service persists (`alan_track_scores`). identity / liveness are
#: deterministic rows here and `location` has no row, so the three are not
#: projected.
SCORECARD_CATEGORY_TO_DIMENSION: dict[str, str] = {
    "employment": "employment",
    "education": "education",
    "role_credibility": "roleCredibility",
    "communication_clarity": "communicationClarity",
    "job_specific_fit": "jobDescriptionScore",
}


class ScorecardDimensionProse(TypedDict):
    summary: str
    reasonBullets: list[str]
    topConcerns: list[str]
    topEvidence: list[str]


class ScorecardProjection(TypedDict):
    #: The session row's "Reason" line: headline (when any) + the verdict-aware bullet.
    recommendationReason: str
    narrative: dict[str, Any]  # M5SummaryNarrative
    byDimension: dict[str, ScorecardDimensionProse]


def _strings(value: Any, max: Optional[int] = None) -> list[str]:  # noqa: A002 — TS parameter name
    out = [v for v in value if isinstance(v, str) and js_trim(v) != ""] if isinstance(value, list) else []
    return out[0:max] if isinstance(max, int) and not isinstance(max, bool) else out


def _text(value: Any) -> str:
    return js_trim(value) if isinstance(value, str) else ""


def project_scorecard(scorecard: dict[str, Any]) -> ScorecardProjection:
    """What the reviewer surfaces built around the v6.x summariser read off the
    v2.9 scorecard instead (brain team, Nov 11: "v2.9 is the only summariser").
    Only prose moves; every label / score / status stays code-derived.

      recommendation   headline_reason + the third (verdict-aware) bullet,
                       else the fraud assessment one-liner, else reviewer_notes
      key_highlights   the WHO / HOW bullets (bullets 1-2)
      key_concerns     concerns_list "title: description", else the chips,
                       else the fraud assessment observations
      followups        reviewer_notes (the brain's reviewer briefing)
      per dimension    interview_assessments summary / why-concerning bullets
                       and evidence excerpts, by category_key
    """
    card = scorecard
    # `card.overview ?? {}` etc.: a null / missing block reads as empty; any
    # other non-object has none of the keys read below.
    overview = card.get("overview")
    top_cards = card.get("top_cards")
    fraud = _get(top_cards, "fraud_assessment")
    bullets = _strings(_get(overview, "candidate_summary_bullets"))
    headline = _text(_get(overview, "headline_reason"))
    reviewer_notes = _text(card.get("reviewer_notes"))

    # `[headline, bullets[2]].filter(Boolean).join(' — ')`
    recommendation = " — ".join([s for s in [headline, bullets[2] if len(bullets) > 2 else ""] if s])
    recommendation_reason = recommendation or _text(_get(fraud, "one_line")) or reviewer_notes

    raw_concerns = card.get("concerns_list")
    concerns_list = raw_concerns if isinstance(raw_concerns, list) else []
    key_concerns = [
        joined
        for joined in (
            ": ".join([s for s in [_text(_get(c, "title")), _text(_get(c, "description"))] if s])
            for c in concerns_list
        )
        if joined
    ]
    chips = _strings(card.get("key_concerns_chips"))
    raw_fraud_concerns = _get(fraud, "concerns")
    fraud_concerns = (
        [t for t in (_text(_get(c, "observation")) for c in raw_fraud_concerns) if t]
        if isinstance(raw_fraud_concerns, list)
        else []
    )

    by_dimension: dict[str, ScorecardDimensionProse] = {}
    raw_assessments = card.get("interview_assessments")
    assessments = raw_assessments if isinstance(raw_assessments, list) else []
    for entry in assessments:
        key = _text(_get(entry, "category_key"))
        # Own keys only. (The TS indexes a plain object, so a category_key such
        # as "constructor" resolves to an Object.prototype member and leaves a
        # junk key in `byDimension`; `apply_scorecard_projection` finds no
        # report row for it, so nothing reaches the report either way.)
        dim = SCORECARD_CATEGORY_TO_DIMENSION.get(key)
        if not dim:
            continue
        summary = _text(_get(entry, "summary_bullet"))
        why = _text(_get(entry, "why_concerning_bullet"))
        raw_refs = _get(entry, "evidence_refs")
        evidence = (
            [t for t in (_text(_get(r, "excerpt")) for r in raw_refs) if t] if isinstance(raw_refs, list) else []
        )
        by_dimension[dim] = {
            "summary": summary,
            "reasonBullets": [s for s in [summary, why] if s],
            "topConcerns": [why] if why else [],
            "topEvidence": evidence,
        }

    return {
        "recommendationReason": recommendation_reason,
        "narrative": {
            "keyHighlights": bullets[0:2],
            "keyConcerns": key_concerns if len(key_concerns) > 0 else chips if len(chips) > 0 else fraud_concerns,
            "reviewerFollowups": [reviewer_notes] if reviewer_notes else [],
        },
        "byDimension": by_dimension,
    }


def apply_scorecard_projection(
    report: dict[str, Any],
    projection: dict[str, Any],
    leading_bullets: Sequence[str],
) -> list[str]:
    """Overlay the projection onto the report that is about to be persisted —
    the per-dimension prose on `trackScores` (the rows `persist_track_scores`
    writes) and the recommendation on `finalVerdictReasonBullets`, AFTER any
    fraud-stack bullets already at its head. Returns the dimensions touched.
    """
    touched: list[str] = []
    by_dimension = projection["byDimension"]
    for dim in js_object_keys(by_dimension):
        prose = by_dimension[dim]
        row = report["trackScores"].get(dim)
        if not js_truthy(row) or not js_truthy(prose):
            continue
        if js_truthy(prose.get("summary")):
            row["summary"] = prose["summary"]
        if len(prose["reasonBullets"]) > 0:
            row["reasonBullets"] = prose["reasonBullets"]
        row["topConcerns"] = prose["topConcerns"]
        if len(prose["topEvidence"]) > 0:
            row["topEvidence"] = prose["topEvidence"]
        touched.append(dim)
    if js_truthy(projection.get("recommendationReason")):
        report["finalVerdictReasonBullets"] = [*leading_bullets, projection["recommendationReason"]]
    return touched


__all__ = [
    "INCOMPLETE_SCORECARD_MODEL",
    "INCOMPLETE_SCORECARD_HEADLINE",
    "IncompleteScorecardArgs",
    "build_incomplete_scorecard",
    "append_curtain_soft_note",
    "SCORECARD_CATEGORY_TO_DIMENSION",
    "ScorecardDimensionProse",
    "ScorecardProjection",
    "project_scorecard",
    "apply_scorecard_projection",
]
