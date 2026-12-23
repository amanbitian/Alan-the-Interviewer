"""Port of server/services/alan/brain/DomainToolRuleout.ts.

Domain track — tool ruleout and question-variant selection.

The problem this solves (UAT session 905d1b36, Sept 2026): the candidate said
at Q3 "I haven't used Apache Superset, I use Power BI", and Buddy went on asking
Superset questions at Q5 and Q9. The plan is pre-computed, so every stage
anchored on the job's tool keeps naming it no matter what the candidate
already told us.

Ruling: keep the JOB as the thing we evaluate — a candidate with no Superset
experience should still fail M5 if the job needs Superset — but stop the
INTERVIEW from re-asking about a tool the candidate has explicitly ruled out.
Establish the gap once, then spend the remaining turns collecting signal on
tools they actually use.

Mechanism (M1 domain v5.1 + M4 domain v2.0):
  - M1 emits both `primaryQuestion_specific` (names the job tool) and
    `primaryQuestion_generic` (the same template with a `${actualTool}`
    placeholder), plus `toolSlots` and two fallback pools per hands_on stage.
  - M4 emits `toolStatuses` every turn, one entry per job tool the question
    referenced: is that tool ruled out, confirmed, or unknown, and what does
    the candidate use instead.
  - This module holds the ruleout map and picks which variant to speak.

Pure functions — no DI, no DB, no LLM. All state / stage / status values are
plain dicts with the TS keys.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, TypedDict

from pydantic import StrictStr

from buddy.services.buddy.brain.types._zod import (  # noqa: F401
    JS_S,
    JS_WORD_BOUNDARY,
    ZodModel,
    js_object_values,
    js_replace_expand,
    js_trim,
    js_utf16_len,
    parse,
    safe_parse,
)

# The literal placeholder M1 writes into every `_generic` variant.
ACTUAL_TOOL_PLACEHOLDER = "${actualTool}"

# Last-resort substitute when a tool is ruled out and neither the candidate,
# M4, nor the plan's fallback pools name anything usable. M1 v5.1 calls this
# "hollow ... awkward and unhelpful" and adds `resumeAlternatives` /
# `jdSiblingTools` precisely to make it rare — but it is still the string the
# brain team's reference orchestrator falls back to. `${actualTool}` is
# substituted as a tool NAME inside sentences ("Walk through the Airflow + dbt
# + ${actualTool} pipeline"), which is why this has to read as a noun phrase.
GENERIC_TOOL_FALLBACK = "your main tool"


class ToolSlot(ZodModel):
    """One job tool a stage is anchored on. `jobTool` is how the JD/plan spells
    it (e.g. "Apache Superset"); `role` is what it does in the workflow.

    Every consumer below treats the fields as possibly-absent at runtime (the
    TS repo compiles with `strict: false`, so the inferred type was all-optional).
    """

    ZOD_OPTIONAL = frozenset({"role"})
    ZOD_NOT_NULL = frozenset({"role"})

    jobTool: StrictStr
    role: Optional[StrictStr] = None


class ToolStatus(ZodModel):
    """One entry of M4 domain's `toolStatuses` output array — one per job tool
    the question referenced. Every field is defaulted: the general M4 prompt
    never emits this object, and a domain prompt that predates v2.0 must
    degrade to "unknown" rather than fail schema validation and take the whole
    turn to `unclear`.
    """

    ZOD_NOT_NULL = frozenset({"state", "confirmedTools"})

    questionTool: Optional[StrictStr] = None
    state: Literal["hands_on_confirmed", "ruled_out", "unknown"] = "unknown"
    actualTool: Optional[StrictStr] = None
    bestReplacement: Optional[StrictStr] = None
    confirmedTools: List[StrictStr] = []


ToolSlotSchema = ToolSlot
ToolStatusSchema = ToolStatus


class RuledOutTool(TypedDict, total=False):
    """One ruled-out job tool and what to say instead."""

    # The job tool as the plan spells it, e.g. "Apache Superset".
    jobTool: str
    # What the candidate actually uses, when known. None until something in the
    # fallback chain supplies one — the question then uses GENERIC_TOOL_FALLBACK
    # but the tool stays ruled out.
    replacement: Optional[str]
    # Stage on which the ruleout was detected (reviewer trace).
    stageId: str


class DomainToolState(TypedDict, total=False):
    """Per-session tool state. Persisted on `alan_interview_states.tool_state`,
    so a ruleout at Q3 still governs Q9.
    """

    # normalised job-tool key → ruleout record.
    ruledOut: Dict[str, RuledOutTool]
    # Every tool the candidate has demonstrated hands-on with, in order seen.
    confirmedTools: List[str]


def empty_tool_state() -> Dict[str, Any]:
    return {"ruledOut": {}, "confirmedTools": []}


def tool_state_from_json(raw: Any) -> Dict[str, Any]:
    """Hydrate the state off `alan_interview_states.tool_state`, tolerating every
    shape a legacy or hand-edited row can hold. A malformed blob degrades to
    "nothing ruled out yet" rather than throwing on the turn hot path or in
    post-session scoring.
    """
    if not raw or not isinstance(raw, dict):
        return empty_tool_state()
    ruled = raw.get("ruledOut")
    ruled_out = ruled if ruled and isinstance(ruled, dict) else {}
    confirmed_raw = raw.get("confirmedTools")
    confirmed_tools = (
        [t for t in confirmed_raw if isinstance(t, str)] if isinstance(confirmed_raw, list) else []
    )
    return {"ruledOut": ruled_out, "confirmedTools": confirmed_tools}


_NON_ALNUM_RE = re.compile(r"[^a-z0-9]")


def normalize_tool_key(name: Optional[str]) -> str:
    """Comparison key for a tool name. "Apache Superset", "apache superset" and
    "Superset" must not be three different tools, and the brain team's own
    example caches the ruleout under `"apachesuperset"`.
    """
    return _NON_ALNUM_RE.sub("", (name or "").lower())


def is_same_tool(a: Optional[str], b: Optional[str]) -> bool:
    """True when `candidate` names the same tool as `jobTool`, allowing for the
    vendor-prefix aliases candidates drop in speech ("Superset" for "Apache
    Superset", "Power BI" for "Microsoft Power BI").
    """
    ka = normalize_tool_key(a)
    kb = normalize_tool_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    # Prefix/suffix containment, but only when the shorter key is substantial —
    # "R" inside "Rust" must not match, while "superset" inside "apachesuperset"
    # must.
    short, long_ = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    return len(short) >= 4 and short in long_


def find_ruled_out(state: Dict[str, Any], job_tool: Optional[str]) -> Optional[Dict[str, Any]]:
    """Is this job tool currently ruled out for the session?"""
    ruled_out: Dict[str, Any] = state.get("ruledOut") or {}
    direct = ruled_out.get(normalize_tool_key(job_tool))
    if direct or isinstance(direct, dict):  # JS: any object is truthy
        return direct
    for entry in js_object_values(ruled_out):
        if is_same_tool((entry or {}).get("jobTool"), job_tool):
            return entry
    return None


class ReplacementStage(TypedDict, total=False):
    """The stage fields the replacement chain reads."""

    # Job tools this stage is anchored on — part of the stage's JD pool.
    toolSlots: List[Dict[str, Any]]
    # Same-role tools from the candidate's résumé (M1).
    resumeAlternatives: List[str]
    # Same-role tools from the JD (M1) — the rest of the stage's JD pool.
    jdSiblingTools: List[str]


def apply_tool_status(
    state: Dict[str, Any],
    status: Optional[Dict[str, Any]],
    stage_id: str,
    stage: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Fold one entry of a turn's `toolStatuses` into the session tool state.

    `hands_on_confirmed` deliberately does NOT clear an existing ruleout: the
    brain team's detection is conservative and asymmetric — an explicit negation
    ("I haven't used Superset") is load-bearing, while a later confirmation on a
    REROUTED question is about the replacement tool, not the ruled-out one.
    """
    if not status and not isinstance(status, dict):  # JS: `{}` is truthy
        return state

    nxt: Dict[str, Any] = {
        "ruledOut": dict(state.get("ruledOut") or {}),
        "confirmedTools": list(state.get("confirmedTools") or []),
    }

    for tool in status.get("confirmedTools") or []:
        clean = js_trim(tool or "")
        if not clean:
            continue
        if not any(is_same_tool(t, clean) for t in nxt["confirmedTools"]):
            nxt["confirmedTools"].append(clean)

    if status.get("state") != "ruled_out" or not status.get("questionTool"):
        return nxt

    key = normalize_tool_key(status["questionTool"])
    if not key:
        return nxt

    replacement = _resolve_replacement(status, nxt, stage)
    existing = nxt["ruledOut"].get(key)
    nxt["ruledOut"][key] = {
        "jobTool": status["questionTool"],
        # Never downgrade a known replacement back to None on a later turn.
        "replacement": replacement if replacement is not None else (existing or {}).get("replacement"),
        "stageId": (
            (existing or {}).get("stageId") if (existing or {}).get("stageId") is not None else stage_id
        ),
    }
    return nxt


def _resolve_replacement(
    status: Dict[str, Any],
    state: Dict[str, Any],
    stage: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """The fallback chain for "what do we call the tool instead", in the brain
    team's documented order (M1 v5.1 Rule M8c rationale), stopping at the first
    real name:

      1. `bestReplacement`  — M4's same-CATEGORY match, which is why it outranks
                              the next entry: a BI question should reroute to
                              another BI tool, not to whatever the candidate
                              happened to name last
      2. `actualTool`       — the candidate named their replacement outright
      3. `confirmedTools[0]`— any tool they have shown hands-on with
      4. `resumeAlternatives[0]` — same-role tool from their résumé (M1)
      5. `jdSiblingTools[0]`     — same-role tool from the JD (M1)

    On top of that order, a JD-listed candidate wins over a non-JD one (brain
    team, 2026-09-26): `bestReplacement` comes back null on some turns through
    plain model variance, and the chain would then fall through to whichever
    tool the candidate happened to name first, which can be outside the job's
    application list entirely. The JD pool is the STAGE's (`toolSlots` +
    `jdSiblingTools`), so this cannot swap a dashboard question onto a
    transformation tool — the pool is already category-scoped by M1.

    Two candidates are always skipped: the ruled-out tool itself, and any OTHER
    tool already ruled out this session (a multi-tool ruleout must not answer
    "what should replace Oracle E-Business Suite?" with "Oracle Financials" —
    which the candidate declined in the same breath).
    """
    stage = stage or {}
    question_tool = status.get("questionTool") or ""

    jd_keys = set()
    for slot in stage.get("toolSlots") or []:
        if slot and slot.get("jobTool"):
            jd_keys.add(normalize_tool_key(slot["jobTool"]))
    for sibling in stage.get("jdSiblingTools") or []:
        if sibling:
            jd_keys.add(normalize_tool_key(sibling))

    usable: List[str] = []
    for candidate in [
        status.get("bestReplacement"),
        status.get("actualTool"),
        *(state.get("confirmedTools") or []),
        *(stage.get("resumeAlternatives") or []),
        *(stage.get("jdSiblingTools") or []),
    ]:
        clean = js_trim(candidate or "")
        if not clean:
            continue
        if question_tool and is_same_tool(clean, question_tool):
            continue
        if find_ruled_out(state, clean):
            continue
        if any(is_same_tool(existing, clean) for existing in usable):
            continue
        usable.append(clean)

    # Relative order is preserved inside each pass, so a JD-listed
    # `bestReplacement` still outranks a JD-listed `confirmedTools` entry.
    jd_first = next(
        (name for name in usable if len(jd_keys) > 0 and normalize_tool_key(name) in jd_keys),
        None,
    )
    if jd_first is not None:
        return jd_first
    return usable[0] if usable else None


# ───────────────────────────────────────────────────────────────────────────
# Question-variant selection
# ───────────────────────────────────────────────────────────────────────────


class ToolAwareStage(TypedDict, total=False):
    """The stage fields this module reads."""

    stageId: str
    primaryQuestion: str
    primaryQuestionSpecific: str
    primaryQuestionGeneric: str
    toolSlots: List[Dict[str, Any]]
    resumeAlternatives: List[str]
    jdSiblingTools: List[str]
    depthTier: str


class QuestionVariantResult(TypedDict, total=False):
    # The text to speak, placeholders already substituted.
    text: str
    variant: Literal["specific", "generic"]
    # Job tool that was ruled out, when the generic variant was chosen.
    ruledOutTool: Optional[str]
    # What the ruled-out tool was replaced with in the spoken text.
    replacement: Optional[str]


def select_question_variant(stage: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    """Pick which variant of a stage's primary question to speak.

    Returns the `_specific` variant unless one of the stage's `toolSlots` has
    been ruled out, in which case the `_generic` variant is returned with
    `${actualTool}` substituted. A stage with no `_generic` falls back to its
    specific text — the sanitizer sweep is what stops a ruled-out name reaching
    the candidate in that case.
    """
    specific = js_trim(stage.get("primaryQuestionSpecific") or "") or js_trim(
        stage.get("primaryQuestion") or ""
    )

    slots = stage.get("toolSlots") or []
    ruled = None
    for slot in slots:
        entry = find_ruled_out(state, (slot or {}).get("jobTool"))
        if entry is not None:
            ruled = entry
            break

    if ruled is None:
        return {
            "text": specific,
            "variant": "specific",
            "ruledOutTool": None,
            "replacement": None,
        }

    ruled_job_tool = ruled.get("jobTool")

    def _first_other(pool: Optional[List[str]]) -> Optional[str]:
        if pool is None:
            return None
        return next((t for t in pool if not is_same_tool(t, ruled_job_tool)), None)

    replacement = ruled.get("replacement")
    if replacement is None:
        replacement = _first_other(state.get("confirmedTools") or [])
    if replacement is None:
        replacement = _first_other(stage.get("resumeAlternatives"))
    if replacement is None:
        replacement = _first_other(stage.get("jdSiblingTools"))

    generic = js_trim(stage.get("primaryQuestionGeneric") or "")
    spoken = replacement if replacement is not None else GENERIC_TOOL_FALLBACK
    if not generic:
        return {
            "text": specific,
            "variant": "specific",
            "ruledOutTool": ruled_job_tool,
            "replacement": replacement,
        }
    return {
        "text": substitute_actual_tool(generic, spoken),
        "variant": "generic",
        "ruledOutTool": ruled_job_tool,
        "replacement": replacement,
    }


def substitute_actual_tool(text: Optional[str], tool: str) -> str:
    """Replace every `${actualTool}` occurrence."""
    return (text or "").replace(ACTUAL_TOOL_PLACEHOLDER, tool)


def sanitize_ruled_out_tool_names(text: str, state: Dict[str, Any]) -> str:
    """Safety net (step 6 of the brain team's orchestrator contract): strip any
    ruled-out tool name that survived into the text Buddy is about to speak.

    This catches the cases variant selection cannot: a plan whose `_generic` is
    missing, a pre-authored BRANCH question that names the tool, and a dynamic
    follow-up generated from a transcript that still mentions it.

    Only whole-word matches are replaced, longest name first so "Apache
    Superset" is rewritten before a bare "Superset" can half-match it.
    """
    if not text:
        return text
    entries = js_object_values(state.get("ruledOut") or {})
    confirmed = state.get("confirmedTools") or []
    # A stray `${actualTool}` can reach here from a branch question or a
    # follow-up even when nothing has been ruled out, and speaking the literal
    # placeholder is the worst outcome available — so the substitution below
    # runs on every domain turn, not only on turns with a ruleout.
    if len(entries) == 0:
        return substitute_actual_tool(text, confirmed[0] if confirmed else GENERIC_TOOL_FALLBACK)

    out = text
    # `(a, b) => b.jobTool.length - a.jobTool.length` — UTF-16 length, stable.
    by_length = sorted(entries, key=lambda e: js_utf16_len(e.get("jobTool") or ""), reverse=True)
    for entry in by_length:
        replacement = entry.get("replacement")
        if replacement is None:
            replacement = GENERIC_TOOL_FALLBACK
        for name in _tool_name_variants(entry.get("jobTool")):
            # JS `\b` (no `u` flag) is ASCII word-boundary → re.ASCII.
            # `new RegExp(`\\b${escapeRegExp(name)}\\b`, 'gi')`: ASCII `\b`,
            # unicode-folding `i`, and JS `$`-pattern expansion in the
            # replacement string.
            pattern = re.compile(JS_WORD_BOUNDARY + re.escape(name) + JS_WORD_BOUNDARY, re.IGNORECASE)
            out = pattern.sub(lambda m, r=replacement: js_replace_expand(r, m), out)
    best_known = next((e.get("replacement") for e in by_length if e.get("replacement")), None)
    if best_known is None:
        best_known = confirmed[0] if confirmed else GENERIC_TOOL_FALLBACK
    return substitute_actual_tool(out, best_known)


def _tool_name_variants(job_tool: Optional[str]) -> List[str]:
    """"Apache Superset" → ["Apache Superset", "Superset"]. Candidates and prompts
    both drop the vendor prefix, so the bare product name has to be swept too —
    but only when it is long enough to be unambiguous on its own.
    """
    full = js_trim(job_tool or "")
    if not full:
        return []
    variants = [full]
    parts = re.split("[" + JS_S + "]+", full)
    if len(parts) > 1:
        tail = " ".join(parts[1:])
        if js_utf16_len(tail) >= 5:
            variants.append(tail)
    return variants


# ───────────────────────────────────────────────────────────────────────────
# Reviewer / scorer summary
# ───────────────────────────────────────────────────────────────────────────


class ToolCoverageSummary(TypedDict, total=False):
    jobTools: List[str]
    ruledOutTools: List[str]
    confirmedTools: List[str]
    # True when the plan named job tools and every one of them was ruled out.
    allJobToolsRuledOut: bool


def summarise_tool_coverage(stages: List[Dict[str, Any]], state: Dict[str, Any]) -> Dict[str, Any]:
    """What the session established about the job's tools. Feeds the M5 domain
    scorer's hands-on must-have and the reviewer report: per Rule M8, a
    total ruleout does NOT abort the interview, but it is exactly the signal
    "this candidate has zero hands-on with the tools the job requires".
    """
    job_tools: List[str] = []
    for stage in stages:
        for slot in stage.get("toolSlots") or []:
            name = js_trim((slot or {}).get("jobTool") or "")
            if name and not any(is_same_tool(t, name) for t in job_tools):
                job_tools.append(name)
    ruled_out_tools = [tool for tool in job_tools if find_ruled_out(state, tool) is not None]
    return {
        "jobTools": job_tools,
        "ruledOutTools": ruled_out_tools,
        "confirmedTools": list(state.get("confirmedTools") or []),
        "allJobToolsRuledOut": len(job_tools) > 0 and len(ruled_out_tools) == len(job_tools),
    }
