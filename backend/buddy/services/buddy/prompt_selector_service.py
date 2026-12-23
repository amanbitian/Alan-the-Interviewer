"""Port of `server/services/alan/PromptSelectorService.ts`.

Static prompt-library — mirrors `frontend-v2/docs/buddy/prompt-library.md`
verbatim. Each section keeps the prompt_id naming the design uses
(`opening_01`, `identity_core_01`, `employment_followup_02`, etc.) so
downstream evidence-extraction and reviewer tooling can join on
`prompt_id` without translation.

`text` may contain `{{placeholder}}` tokens that are filled from the
matching claim's `normalized` payload. Unknown placeholders fall back to
the claim's subtype, so a partially-extracted claim still produces a
grammatical prompt.

Until the `alan_prompt_library` DB seed (T039) lands, `_compose_plan` reads
directly from this table — swapping to the DB-backed library is a single
function-replacement change inside `_compose_plan`.

Local replacement: the hosted build caches plans in Redis (`SET ... EX ttl`);
here a process-wide dict with the same TTL (`prompt_plan_cache_ttl_seconds`)
stores the JSON string, so readers always get a fresh copy like a Redis GET.

Plans and nodes are plain dicts with the TS `PromptPlan` / `PromptPlanNode`
keys (`version, generatedAt, entryPromptId, nodes` / `promptId, claimId,
claimCategory, stage, text, expectedSignalTypes, followups`).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import json
import re
import threading
import time
from datetime import datetime
from typing import Any, Optional, TypedDict

from sqlalchemy import select

from buddy.config import get_properties
from buddy.db import db_session
from buddy.models.buddy import BuddyClaim, BuddyTimelineIssue
from buddy.services.buddy.constants import BUDDY_PROMPT_PLAN_CACHE_PREFIX
from buddy.services.buddy.types.enums import ClaimCategory, ClaimImportance, Severity


class LibraryPrompt(TypedDict, total=False):
    promptId: str
    text: str
    goal: str
    expectedSignalTypes: list[str]
    followupIds: list[str]


LIB: dict[str, LibraryPrompt] = {
    # 3. Opening
    "opening_01": {
        "promptId": "opening_01",
        "text": "Thanks for taking the time to do this. I'll ask you a few questions about your background and experience so we can better understand your profile and the kind of work you've done. This is a short, non-technical conversation, and I may ask follow-up questions for clarity where needed.",
        "goal": "set tone",
        "expectedSignalTypes": ["rapport"],
    },
    # 4. Identity and logistics
    "identity_core_01": {
        "promptId": "identity_core_01",
        "text": "To get started, could you please confirm your full name and where you're currently based?",
        "goal": "basic identification",
        "expectedSignalTypes": ["identity_confirmation"],
    },
    "identity_core_02": {
        "promptId": "identity_core_02",
        "text": "What are you currently doing professionally, and what kind of opportunity are you exploring right now?",
        "goal": "present work situation",
        "expectedSignalTypes": ["role_awareness", "logistics"],
    },
    "identity_core_03": {
        "promptId": "identity_core_03",
        "text": "If the right opportunity came up, what would your availability look like? For example, are you actively interviewing, and what would your notice period be?",
        "goal": "availability and notice period",
        "expectedSignalTypes": ["logistics"],
    },
    "identity_followup_01": {
        "promptId": "identity_followup_01",
        "text": "I want to make sure I understood that correctly. Could you clarify your current location and whether you're working full-time right now?",
        "goal": "location or work status is inconsistent",
        "expectedSignalTypes": ["identity_confirmation"],
    },
    # 5. Career chronology
    "chronology_core_01": {
        "promptId": "chronology_core_01",
        "text": "Could you walk me through your career journey from university to what you’re doing today?",
        "goal": "overall timeline",
        "expectedSignalTypes": ["chronology"],
    },
    "chronology_followup_01": {
        "promptId": "chronology_followup_01",
        "text": "I may have missed something, so I want to clarify. Earlier, I understood that you started {{role_or_degree}} in {{date_1}}, but just now I heard {{date_2}}. Which one is more accurate?",
        "goal": "dates do not line up",
        "expectedSignalTypes": ["chronology"],
    },
    "chronology_followup_02": {
        "promptId": "chronology_followup_02",
        "text": "Can you help me understand how those two commitments overlapped? Were they both full-time, or was one part-time, contract-based, or transitional?",
        "goal": "overlap seems implausible",
        "expectedSignalTypes": ["chronology"],
    },
    "chronology_followup_03": {
        "promptId": "chronology_followup_03",
        "text": "What was the context during that period? Were you studying, interviewing, freelancing, taking time off, or doing something else?",
        "goal": "unexplained gap remains unclear",
        "expectedSignalTypes": ["chronology"],
    },
    # 6. Education
    "education_core_01": {
        "promptId": "education_core_01",
        "text": "I see that you studied at {{institution}}. What degree did you pursue there, and what drew you to that program?",
        "goal": "validate institution and degree",
        "expectedSignalTypes": ["claim_validation"],
        "followupIds": ["education_followup_01"],
    },
    "education_core_02": {
        "promptId": "education_core_02",
        "text": "What were one or two courses, projects, or areas of study there that ended up being most relevant to your later work?",
        "goal": "natural recall",
        "expectedSignalTypes": ["claim_validation", "specificity"],
    },
    "education_followup_01": {
        "promptId": "education_followup_01",
        "text": "Could you make that a bit more concrete? What was the project about, and what part of it did you personally work on?",
        "goal": "answers are generic",
        "expectedSignalTypes": ["specificity"],
    },
    # 7. Employment
    "employment_core_01": {
        "promptId": "employment_core_01",
        "text": "Tell me about your role at {{company}}. What team were you on, and what kind of work did you personally own?",
        "goal": "validate team and ownership",
        "expectedSignalTypes": ["claim_validation", "ownership"],
        "followupIds": ["employment_followup_01", "employment_followup_02"],
    },
    "employment_core_02": {
        "promptId": "employment_core_02",
        "text": "Can you describe one meaningful project you worked on at {{company}} and what your exact contribution was?",
        "goal": "validate specific contribution",
        "expectedSignalTypes": ["ownership", "specificity"],
    },
    "employment_followup_01": {
        "promptId": "employment_followup_01",
        "text": "Could you make that more specific? For example, what system, workflow, customer problem, or internal process did you directly work on?",
        "goal": "answer is generic",
        "expectedSignalTypes": ["specificity"],
    },
    "employment_followup_02": {
        "promptId": "employment_followup_02",
        "text": "What part of that work did you personally drive versus what the broader team handled?",
        "goal": "ownership is unclear",
        "expectedSignalTypes": ["ownership"],
    },
    "employment_followup_04": {
        "promptId": "employment_followup_04",
        "text": "Could you confirm roughly when you joined and when you left {{company}}?",
        "goal": "timeline conflict appears",
        "expectedSignalTypes": ["chronology"],
    },
    # 8. Role credibility
    "role_core_01": {
        "promptId": "role_core_01",
        "text": "If someone shadowed you for a typical week in your most recent role, what kinds of work would they actually see you doing?",
        "goal": "sense-check day-to-day reality",
        "expectedSignalTypes": ["role_plausibility"],
    },
    "role_core_02": {
        "promptId": "role_core_02",
        "text": "What tools, systems, or workflows did you use most often in {{capability}}?",
        "goal": "validate practical familiarity",
        "expectedSignalTypes": ["role_plausibility"],
    },
    # 9. Behavioral plausibility
    "behavior_core_01": {
        "promptId": "behavior_core_01",
        "text": "Tell me about a challenge you handled personally in one of your recent roles. What was happening, and what did you do?",
        "goal": "assess real ownership",
        "expectedSignalTypes": ["ownership"],
    },
    # 11. Consistency stress-test
    "consistency_core_01": {
        "promptId": "consistency_core_01",
        "text": "Earlier you mentioned {{claim_summary}}. Could you unpack that a bit more and explain what that looked like in practice?",
        "goal": "revisit earlier claim from another angle",
        "expectedSignalTypes": ["claim_validation"],
    },
    # Timeline-issue prompts (synthesised from chronology engine output)
    "timeline_reconcile": {
        "promptId": "timeline_reconcile",
        "text": "I noticed something on your timeline — {{issue_description}}. Could you help me understand that?",
        "goal": "reconcile a chronology issue",
        "expectedSignalTypes": ["timeline_reconciliation"],
    },
    # 12. Closing
    "closing_core_01": {
        "promptId": "closing_core_01",
        "text": "Before we wrap up, is there anything about your background or experience that you think is important context and may not have come through clearly yet?",
        "goal": "final context check",
        "expectedSignalTypes": ["rapport"],
    },
    "closing_core_02": {
        "promptId": "closing_core_02",
        "text": "Thank you. That covers everything I wanted to ask for now.",
        "goal": "graceful close",
        "expectedSignalTypes": [],
    },
}

# Per-category claim-prompt sequence. The first entry is asked once per
# high/medium-importance claim; the others are wired in as follow-ups via
# `LibraryPrompt.followupIds`.
CATEGORY_PRIMARY_PROMPT: dict[str, str] = {
    ClaimCategory.IDENTITY.value: "identity_core_02",
    ClaimCategory.EDUCATION.value: "education_core_01",
    ClaimCategory.EMPLOYMENT.value: "employment_core_01",
    ClaimCategory.CREDENTIAL.value: "education_core_02",
    ClaimCategory.ROLE_CAPABILITY.value: "role_core_02",
}

# Default ordering from prompt-library.md §13. Drives `_compose_plan`'s
# top-level structure.
DEFAULT_OPENING_IDS = ["opening_01", "identity_core_01"]
CHRONOLOGY_OVERVIEW_ID = "chronology_core_01"
ROLE_CREDIBILITY_ID = "role_core_01"
BEHAVIORAL_PLAUSIBILITY_ID = "behavior_core_01"
DEFAULT_CLOSING_IDS = ["closing_core_01", "closing_core_02"]

# JS `/{{\s*(\w+)\s*}}/g`: `\w` is ASCII-only, `\s` is JS's Unicode whitespace set
# (no \x1c-\x1f / \x85, but NBSP, U+2000-200A, BOM, ...).
_JS_S = "[\\t\\n\\x0b\\x0c\\r \\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff]"
_PLACEHOLDER_RE = re.compile("{{" + _JS_S + "*([A-Za-z0-9_]+)" + _JS_S + "*}}")

# ── In-process stand-in for the Redis plan cache ─────────────────────────────
_cache: dict[str, tuple[str, float]] = {}
_cache_lock = threading.Lock()


def _cache_set(key: str, value: str, ttl_seconds: int) -> None:
    with _cache_lock:
        _cache[key] = (value, time.monotonic() + ttl_seconds)


def _cache_get(key: str) -> Optional[str]:
    with _cache_lock:
        hit = _cache.get(key)
        if hit is None:
            return None
        value, expires_at = hit
        if time.monotonic() >= expires_at:
            _cache.pop(key, None)
            return None
        return value


def _cache_del(key: str) -> None:
    with _cache_lock:
        _cache.pop(key, None)


def _iso_now() -> str:
    """JS `new Date().toISOString()`."""
    now = utc_now()
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def value_of(obj: dict[str, Any], key: str) -> Optional[str]:
    v = obj.get(key)
    return v if isinstance(v, str) and len(v) > 0 else None


class PromptSelectorService:
    """T009 — Prompt selector with (Redis →) in-process caching.

    - `build_plan()` generates the full question plan from extracted claims +
      timeline issues, mirroring the suggested sequence from the prompt
      library design doc:
        opening → identity → chronology overview → high-priority education
          → high-priority employment → role credibility → behavioral
          → consistency stress-tests on weak claims → closing.
    - `get_next_prompt()` returns the next node for a given turn index. When the
      previous answer was classified `inconsistent` we pivot to the
      library-defined follow-up rather than advancing.
    """

    def __init__(self) -> None:
        self.properties = get_properties()

    def _cache_key(self, session_id: str) -> str:
        return f"{BUDDY_PROMPT_PLAN_CACHE_PREFIX}{session_id}"

    def build_plan(
        self,
        session_id: str,
        claims: Optional[list[BuddyClaim]] = None,
        timeline_issues: Optional[list[BuddyTimelineIssue]] = None,
    ) -> dict[str, Any]:
        if claims is None or timeline_issues is None:
            with db_session() as s:
                if claims is None:
                    claims = list(
                        s.scalars(select(BuddyClaim).where(BuddyClaim.session_id == session_id)).all()
                    )
                if timeline_issues is None:
                    timeline_issues = list(
                        s.scalars(
                            select(BuddyTimelineIssue).where(BuddyTimelineIssue.session_id == session_id)
                        ).all()
                    )
        plan = self._compose_plan(claims, timeline_issues)
        self._cache_plan(session_id, plan)
        return plan

    def get_plan(self, session_id: str) -> dict[str, Any]:
        cached = self._read_cached_plan(session_id)
        if cached:
            return cached
        return self.build_plan(session_id)

    def get_next_prompt(
        self, session_id: str, turn_index: int, last_classification: Optional[str] = None
    ) -> Optional[dict[str, Any]]:
        """Returns the next prompt to ask. `turn_index` is 0-based over
        interviewer-role turns. When `last_classification == 'inconsistent'`
        (or `unclear`) and the **previous** node has a follow-up wired up, we
        pivot to that follow-up instead of advancing the index."""
        plan = self.get_plan(session_id)
        nodes: list[dict[str, Any]] = plan["nodes"]

        if turn_index > 0 and last_classification in ("inconsistent", "unclear", "generic"):
            previous = nodes[turn_index - 1] if 0 <= turn_index - 1 < len(nodes) else None
            # Match the first followup whose `when` clause covers this
            # classification. Library default uses `inconsistent`/`unclear`/`generic`
            # as primary triggers; followups that omit `when` match anything.
            followup = None
            for fu in (previous or {}).get("followups") or []:
                when = fu.get("when")
                if not when or when == last_classification or when in ("inconsistent", "unclear"):
                    followup = fu
                    break
            if followup and followup.get("nextPromptId"):
                followup_node = next(
                    (n for n in nodes if n.get("promptId") == followup["nextPromptId"]), None
                )
                if followup_node:
                    return followup_node

        if turn_index >= len(nodes):
            return None
        # `plan.nodes[turnIndex]` — a negative index reads `undefined` in JS (no
        # wrap-around like Python's `nodes[-1]`).
        if turn_index < 0:
            return None
        return nodes[turn_index]

    def invalidate(self, session_id: str) -> None:
        _cache_del(self._cache_key(session_id))

    def _compose_plan(
        self, claims: list[BuddyClaim], timeline_issues: list[BuddyTimelineIssue]
    ) -> dict[str, Any]:
        nodes: list[dict[str, Any]] = []
        used_followup_ids: set[str] = set()

        # 1-2. Opening + identity
        for id_ in DEFAULT_OPENING_IDS:
            node = self._to_node(LIB.get(id_), None, None)
            if node:
                nodes.append(node)

        # 3. Chronology overview — always asked once.
        chronology_node = self._to_node(LIB.get(CHRONOLOGY_OVERVIEW_ID), None, None)
        if chronology_node:
            nodes.append(chronology_node)

        # 4-5. High-priority education + employment claims.
        def w(c: BuddyClaim) -> int:
            if c.importance == ClaimImportance.HIGH.value:
                return 3
            if c.importance == ClaimImportance.MEDIUM.value:
                return 2
            return 1

        # Stable sort by descending weight (matches V8's stable Array#sort).
        ordered_claims = sorted(claims, key=lambda c: -w(c))

        # Group by category so we hit education claims first, then employment,
        # matching the suggested ordering from the prompt-library design doc.
        ordering_by_category = [
            ClaimCategory.EDUCATION.value,
            ClaimCategory.EMPLOYMENT.value,
            ClaimCategory.CREDENTIAL.value,
            ClaimCategory.ROLE_CAPABILITY.value,
            ClaimCategory.IDENTITY.value,
        ]
        for cat in ordering_by_category:
            in_cat = [c for c in ordered_claims if c.category == cat]
            for claim in in_cat:
                # Skip low-importance claims — the design doc explicitly says
                # "do not over-probe when the claim is low importance".
                if claim.importance == ClaimImportance.LOW.value:
                    continue
                primary_id = CATEGORY_PRIMARY_PROMPT.get(cat)
                if not primary_id:
                    continue
                primary = LIB.get(primary_id)
                if not primary:
                    continue

                followups: list[dict[str, Any]] = []
                for fid in primary.get("followupIds") or []:
                    p = LIB.get(fid)
                    if not p:
                        continue
                    n = self._to_node(p, claim.claim_id, claim.category, claim)
                    if n is not None:
                        followups.append(n)
                # Dedupe followups within the plan by promptId — claim_id-scoped
                # (employment_followup_01 etc. attach to one specific claim only).
                followup_refs: list[dict[str, Any]] = []
                for f in followups:
                    key = f"{f['promptId']}:{f.get('claimId') or ''}"
                    if key in used_followup_ids:
                        continue
                    used_followup_ids.add(key)
                    followup_refs.append({"when": "inconsistent", "nextPromptId": f["promptId"]})

                primary_node = self._to_node(primary, claim.claim_id, claim.category, claim)
                if not primary_node:
                    continue
                primary_node["followups"] = followup_refs
                nodes.append(primary_node)
                for f_node in followups:
                    nodes.append(f_node)

        # 6. Role credibility — asked once.
        role_node = self._to_node(LIB.get(ROLE_CREDIBILITY_ID), None, None)
        if role_node:
            nodes.append(role_node)

        # 7. Behavioral plausibility — asked once.
        behavior_node = self._to_node(LIB.get(BEHAVIORAL_PLAUSIBILITY_ID), None, None)
        if behavior_node:
            nodes.append(behavior_node)

        # 9. Timeline reconciliation — one prompt per high/medium-severity
        # chronology issue. Low-severity issues stay in the report, not the
        # interview, per the prompt-library guidance.
        for issue in timeline_issues:
            if issue.severity == Severity.LOW.value:
                continue
            tmpl = LIB.get("timeline_reconcile")
            if not tmpl:
                continue
            text = self._fill(tmpl["text"], None, {"issue_description": issue.description})
            nodes.append(
                {
                    "promptId": f"timeline_{issue.issue_id}",
                    "claimId": None,
                    "claimCategory": None,
                    "stage": "timeline",
                    "text": text,
                    "expectedSignalTypes": tmpl["expectedSignalTypes"],
                    "followups": [],
                }
            )

        # 10. Closing — final context check + graceful close.
        for id_ in DEFAULT_CLOSING_IDS:
            node = self._to_node(LIB.get(id_), None, None)
            if node:
                nodes.append(node)

        return {
            "version": "prompt-library-v1",
            "generatedAt": _iso_now(),
            "entryPromptId": nodes[0]["promptId"] if nodes else "opening_01",
            "nodes": nodes,
        }

    def _to_node(
        self,
        prompt: Optional[LibraryPrompt],
        claim_id: Optional[str],
        claim_category: Optional[str],
        claim: Optional[BuddyClaim] = None,
    ) -> Optional[dict[str, Any]]:
        if not prompt:
            return None
        return {
            "promptId": f"{prompt['promptId']}::{claim_id}" if claim_id else prompt["promptId"],
            "claimId": claim_id,
            "claimCategory": claim_category,
            "stage": self._stage_for_prompt(prompt["promptId"]),
            "text": self._fill(prompt["text"], claim, {}),
            "expectedSignalTypes": list(prompt["expectedSignalTypes"]),
            "followups": [],
        }

    def _stage_for_prompt(self, prompt_id: str) -> str:
        if prompt_id.startswith("opening_"):
            return "opening"
        if prompt_id.startswith("identity_"):
            return "identity"
        if prompt_id.startswith("chronology_"):
            return "chronology"
        if prompt_id.startswith("education_"):
            return "education"
        if prompt_id.startswith("employment_"):
            return "employment"
        if prompt_id.startswith("role_"):
            return "role_credibility"
        if prompt_id.startswith("behavior_"):
            return "behavioral"
        if prompt_id.startswith("consistency_"):
            return "consistency"
        if prompt_id.startswith("timeline_"):
            return "timeline"
        if prompt_id.startswith("closing_"):
            return "closing"
        return "misc"

    def _fill(
        self, template: str, claim: Optional[BuddyClaim], extras: dict[str, Optional[str]]
    ) -> str:
        """Fill `{{token}}` placeholders from the claim's normalized payload + an
        optional ad-hoc map (used for timeline issue descriptions). Unknown
        tokens fall back to the claim's subtype, then to the literal token, so
        a partially-extracted claim still produces a grammatical prompt
        instead of leaking template syntax."""
        mapping: dict[str, Optional[str]] = {}
        if claim is not None and isinstance(claim.normalized, dict):
            norm = claim.normalized
            # Map both prompt-library tokens (`institution`, `company`) and likely
            # claim-graph keys (`company_name`, `institution_name`, `program`) to
            # the same set of values so the doc's wording matches our extractor's
            # output.
            company = value_of(norm, "company_name") or value_of(norm, "company")
            institution = value_of(norm, "institution_name") or value_of(norm, "institution")
            program = value_of(norm, "major") or value_of(norm, "program") or value_of(norm, "degree")
            capability = value_of(norm, "capability") or value_of(norm, "skill")
            claim_summary = value_of(norm, "summary") or value_of(norm, "description")

            mapping["company"] = company
            mapping["company_name"] = company
            mapping["institution"] = institution
            mapping["institution_name"] = institution
            mapping["program"] = program
            mapping["major"] = program
            mapping["degree"] = program
            mapping["capability"] = capability
            mapping["claim_summary"] = claim_summary
        mapping.update(extras)

        def repl(m: re.Match[str]) -> str:
            v = mapping.get(m.group(1))
            if isinstance(v, str) and len(v) > 0:
                return v
            # Sensible fallback so the prompt stays grammatical even when the
            # extractor produced a sparse claim.
            if claim is not None and claim.subtype:
                return claim.subtype
            if claim is not None and claim.category:
                return claim.category
            return "this"

        return _PLACEHOLDER_RE.sub(repl, template)

    def _cache_plan(self, session_id: str, plan: dict[str, Any]) -> None:
        ttl = self.properties.prompt_plan_cache_ttl_seconds
        _cache_set(self._cache_key(session_id), json.dumps(plan), ttl)

    def _read_cached_plan(self, session_id: str) -> Optional[dict[str, Any]]:
        try:
            raw = _cache_get(self._cache_key(session_id))
            if not raw:
                return None
            return json.loads(raw)
        except Exception:  # noqa: BLE001
            return None
