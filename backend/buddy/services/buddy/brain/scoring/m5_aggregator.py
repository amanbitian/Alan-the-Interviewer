"""Port of server/services/alan/brain/scoring/M5Aggregator.ts.

M5 claim-level deterministic helpers shared by the tiered scorer
(`m5_tiered_rules`) and `BrainScoringPipeline`: claim importance from the
plan's depth budget, the stage → conversation-dimension mapping, the stages
that never count toward a verdict, and the claim mean score.

Every rule here is implemented in code rather than trusted to the model, for
the same reason `derive_final_verdict` exists on the SC-3.0 path: an LLM
"MUST" is probabilistic, and a verdict has to be reproducible from the stored
claim assessments.

Port of `ai_interviewer_brain@alan-scoring-fixes:m5_v2_fix/aggregator.py`
(its SC-4.0 verdict rule and Rule 6 dimension table were retired with the
two-call path; the tiered rule table in `m5_tiered_rules` replaced them).

All claim assessments, verdicts and results are plain dicts with the TS keys.

This module also hosts the small JS-semantics helpers (`js_round`,
`js_to_fixed`, `js_number_str`, `js_string`, `js_trim`, `js_json_dumps`)
the M5 scoring modules share, so deterministic outputs (scores, trigger
strings, audit-trail text, prompt payloads) stay bit-for-bit identical to the
TypeScript build: Python's `round()` is banker's rounding, `'%.2f'` rounds
exact halves to even, `str(2.0)` is "2.0" and `json.dumps` writes `1.0` —
JavaScript does none of those.
"""
from __future__ import annotations

import json
import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, Optional

# ───────────────────────────────────────────────────────────────────────────
# JS-semantics helpers (shared by the M5 scoring modules)
# ───────────────────────────────────────────────────────────────────────────

#: Characters JavaScript's String.prototype.trim() removes (WhiteSpace +
#: LineTerminator). Python's str.strip() differs at the edges (it also strips
#: \x1c-\x1f / \x85 and does NOT strip ﻿).
_JS_WHITESPACE = (
    "\t\n\v\f\r          "
    "        　﻿"
)


#: A regex character class equal to JavaScript's `\s` (Python's unicode `\s`
#: additionally matches \x1c-\x1f / \x85 and misses \ufeff). Use it in place
#: of `\s` in every pattern ported from a JS regex literal.
JS_WS = "[" + "".join("\\u%04x" % ord(ch) for ch in _JS_WHITESPACE) + "]"


def js_truthy(v: Any) -> bool:
    """JS truthiness: `[]` / `{}` are truthy, `0`, `''`, NaN, null are not."""
    if v is None or v is False:
        return False
    if isinstance(v, (list, tuple, dict)):
        return True
    if isinstance(v, float) and math.isnan(v):
        return False
    if v is JS_UNDEFINED:
        return False
    return bool(v)


def js_trim(s: str) -> str:
    """`String.prototype.trim()`."""
    return s.strip(_JS_WHITESPACE)


def js_round(x: float) -> Any:
    """`Math.round` — rounds .5 toward +Infinity (Python's round() is banker's).

    Returns an int for finite input; NaN / ±Infinity pass through.
    """
    if isinstance(x, bool):
        x = int(x)
    if isinstance(x, int):
        return x
    if math.isnan(x) or math.isinf(x):
        return x
    f = math.floor(x)
    # x - floor(x) is exact in binary floating point, so this matches the
    # spec's "closest integer, ties toward +Infinity" without the
    # floor(x + 0.5) double-rounding bug (0.49999999999999994 → 0, as in JS).
    r = f + 1 if x - f >= 0.5 else f
    # Beyond 2**53 every double is already an integer; keep it a float so it
    # still prints the way JS prints that double.
    return r if abs(r) < 2**53 else float(r)


def js_number_str(x: Any) -> str:
    """`String(n)` / template-literal interpolation of a JS number."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if isinstance(x, Decimal):
        x = float(x)
    if not isinstance(x, float):
        return str(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    d = Decimal(repr(abs(x))).normalize()
    t = d.as_tuple()
    digits = "".join(str(dg) for dg in t.digits)
    k = len(digits)
    n = t.exponent + k  # position of the decimal point
    if k <= n <= 21:
        out = digits + "0" * (n - k)
    elif 0 < n <= 21:
        out = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        es = ("+" if e >= 0 else "-") + str(abs(e))
        out = (digits if k == 1 else digits[0] + "." + digits[1:]) + "e" + es
    return sign + out


def js_to_fixed(x: Any, digits: int) -> str:
    """`Number.prototype.toFixed(digits)` — exact decimal value, ties away
    from zero (Python's format() rounds exact halves to even)."""
    if isinstance(x, bool):
        x = int(x)
    if isinstance(x, (int, Decimal)):
        x = float(x)
    if math.isnan(x):
        return "NaN"
    if abs(x) >= 1e21 or math.isinf(x):
        return js_number_str(x)
    if x == 0:
        x = 0.0  # (-0).toFixed(n) is "0.00…", not "-0.00…"
    q = Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return format(q, "f")


def js_string(raw: Any) -> str:
    """`String(value)` for the JSON-ish values these modules receive."""
    if raw is None:
        return "null"
    if raw is JS_UNDEFINED:
        return "undefined"
    if isinstance(raw, str):
        return raw
    if isinstance(raw, (bool, int, float, Decimal)):
        return js_number_str(raw)
    if isinstance(raw, (list, tuple)):
        return ",".join("" if v is None or v is JS_UNDEFINED else js_string(v) for v in raw)
    if isinstance(raw, dict):
        return "[object Object]"
    return str(raw)


def js_number(v: Any) -> float:
    """`Number(v)` for the JSON-ish values these modules receive."""
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    if isinstance(v, str):
        t = js_trim(v)
        if t == "":
            return 0.0
        if not t.isascii():
            return math.nan  # float() accepts non-ASCII digits ("٣"); Number() does not
        low = t.lower()
        if low in ("inf", "+inf", "-inf", "infinity", "+infinity", "-infinity", "nan") and t not in (
            "Infinity",
            "+Infinity",
            "-Infinity",
        ):
            return math.nan  # Python spellings JS does not accept
        try:
            if low.startswith(("0x", "0o", "0b")):
                return float(int(t, 0))
            return float(t.replace("_", "\x00"))  # JS rejects numeric separators
        except ValueError:
            return math.nan
    if isinstance(v, list):
        if len(v) == 0:
            return 0.0
        if len(v) == 1:
            return js_number(js_string(v[0]) if v[0] is not None else "")
    return math.nan


def js_slice(s: str, start: int, end: Optional[int] = None) -> str:
    """`String.prototype.slice` — indices count UTF-16 code units, as in JS."""
    if all(ord(ch) < 0x10000 for ch in s):
        return s[start:end]
    units = s.encode("utf-16-le", "surrogatepass")
    n = len(units) // 2
    a = max(0, n + start) if start < 0 else min(start, n)
    if end is None:
        b = n
    else:
        b = max(0, n + end) if end < 0 else min(end, n)
    if b <= a:
        return ""
    return units[2 * a : 2 * b].decode("utf-16-le", "surrogatepass")


class _JsUndefined:
    """`undefined` — a value JSON.stringify drops from objects (and writes as
    `null` inside arrays). Build prompt payloads with `src.get(key,
    JS_UNDEFINED)` where the TS read a possibly-absent property, so an absent
    key stays absent on the wire exactly as it does in the TS build."""

    _inst = None

    def __new__(cls) -> "_JsUndefined":
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "undefined"


JS_UNDEFINED: Any = _JsUndefined()


def _js_json_encode(v: Any, indent: Optional[str], level: int, in_array: bool) -> Optional[str]:
    """One value as JSON.stringify writes it; None means "omit" (undefined)."""
    if v is JS_UNDEFINED:
        return "null" if in_array else None
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (int, float, Decimal)):
        f = float(v) if not isinstance(v, int) else v
        if isinstance(f, float) and (math.isnan(f) or math.isinf(f)):
            return "null"  # JSON.stringify(NaN) → null
        return js_number_str(f)
    if hasattr(v, "model_dump") and not isinstance(v, (dict, list, tuple)):
        v = v.model_dump(mode="json")
    if isinstance(v, dict):
        parts: list[str] = []
        for k, val in v.items():
            enc = _js_json_encode(val, indent, level + 1, False)
            if enc is None:
                continue
            key = json.dumps(str(k), ensure_ascii=False)
            parts.append(f"{key}:{enc}" if indent is None else f"{key}: {enc}")
        if not parts:
            return "{}"
        if indent is None:
            return "{" + ",".join(parts) + "}"
        inner = "\n" + indent * (level + 1)
        return "{" + inner + ("," + inner).join(parts) + "\n" + indent * level + "}"
    if isinstance(v, (list, tuple)):
        items = [_js_json_encode(x, indent, level + 1, True) or "null" for x in v]
        if not items:
            return "[]"
        if indent is None:
            return "[" + ",".join(items) + "]"
        inner = "\n" + indent * (level + 1)
        return "[" + inner + ("," + inner).join(items) + "\n" + indent * level + "]"
    return json.dumps(v, ensure_ascii=False)


def js_json_dumps(obj: Any, indent: Optional[int] = None) -> str:
    """`JSON.stringify(obj)` / `JSON.stringify(obj, null, indent)`.

    Numbers are written with JS Number→String semantics (`1.0` → `1`,
    `1e-7` → `1e-7`, `5276294143623982080.0` → `5276294143623982000`), keys
    holding `JS_UNDEFINED` are dropped, and non-ASCII characters are written
    verbatim — all as JSON.stringify does.
    """
    out = _js_json_encode(obj, None if indent is None else " " * indent, 0, False)
    return out if out is not None else "null"


def js_sorted_strings(keys: Any) -> list[str]:
    """`arr.sort()` on strings — UTF-16 code-unit order (Python's sorted() is
    code-point order, which differs once astral characters are involved)."""
    return sorted(keys, key=lambda k: k.encode("utf-16-be", "surrogatepass"))


def js_object_keys(v: Any) -> list[str]:
    """`Object.keys(v)` for a JSON-parsed value: integer-like keys first in
    ascending numeric order, then the rest in insertion order; arrays and
    strings give their indices; numbers / booleans give []."""
    if isinstance(v, dict):
        keys = [str(k) for k in v]
        ints = [k for k in keys if k.isdigit() and k.isascii() and (k == "0" or not k.startswith("0"))
                and int(k) < 2**32 - 1]
        rest = [k for k in keys if k not in set(ints)]
        return sorted(ints, key=int) + rest
    if isinstance(v, (list, tuple)):
        return [str(i) for i in range(len(v))]
    if isinstance(v, str):
        return [str(i) for i in range(len(v.encode("utf-16-le", "surrogatepass")) // 2)]
    return []


def js_in(key: str, obj: Any) -> bool:
    """`key in obj` for a JSON-parsed value. Like JS, a primitive right-hand
    side throws a TypeError with V8's message (callers relying on that throw
    reproduce the TS failure mode exactly)."""
    if obj is None or isinstance(obj, (str, int, float, bool)) or obj is JS_UNDEFINED:
        raise TypeError(f"Cannot use 'in' operator to search for '{key}' in {js_string(obj)}")
    if isinstance(obj, dict):
        return key in obj
    if isinstance(obj, (list, tuple)):
        return key == "length" or (key.isdigit() and int(key) < len(obj))
    return hasattr(obj, key)


def _is_js_number(v: Any) -> bool:
    """`typeof v === 'number'`."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ───────────────────────────────────────────────────────────────────────────
# Importance
# ───────────────────────────────────────────────────────────────────────────

#: A claim that is not allowed to influence the verdict at all.
ClaimImportanceOrExcluded = Literal["high", "medium", "low", "exclude"]

#: M1's per-stage `depthBudget` IS the importance signal — it is how many
#: follow-ups M1 chose to spend on the claim, which is its own statement of how
#: central the claim is. Mapping from the brain team's aggregator:
#:
#:   0 → exclude   opening / closing / identity — no claim is being tested
#:   1 → low       coverage probe; a concern here does not move the verdict
#:   2 → medium    counts
#:   4 → high      the deep-probe stage; counts
#:
#: `3` is not in the brain team's table because their general-track plans never
#: emit it. This codebase's `DepthBudgetSchema` does allow 3 — the M1 DOMAIN
#: prompt uses it for its two highest-value stages. Domain sessions are scored
#: by `DomainScoringPipeline`, not this one, so 3 should never arrive here;
#: it is mapped to `high` anyway because a 3-follow-up budget is unambiguously
#: a deep probe, and silently reading it as `low` would mean a concern on the
#: interview's most-probed claim could not affect the verdict. Confirmed by the
#: brain team, Sep 2026.
DEPTH_TO_IMPORTANCE: dict[int, str] = {
    0: "exclude",
    1: "low",
    2: "medium",
    3: "high",
    4: "high",
}

#: Only these two importances can move the verdict.
COUNTING_IMPORTANCES: frozenset[str] = frozenset(["high", "medium"])

#: Importance used when the plan declares NO `depthBudget` for a stage.
#:
#: `low`, matching the brain team's aggregator (`depth_by_stage.get(stage, 1)`).
#: Brain team decision, Sep 2026: keep the shared rule rather than fork it.
#:
#: KNOWN CONSEQUENCE, recorded here so it is not rediscovered as a bug: `low`
#: never counts, so on a plan that declares no depth budgets at all — every
#: pv1.x plan, and the three-stage `scaffoldPlan` used when M1 generation fails
#: — no claim can reach the verdict, and the M5 verdict is REAL however the
#: candidate answered. What still catches a bad session on that path is the
#: identity / liveness escalation in `apply_counter_rules` — the contradiction
#: backstop that used to share that job was removed on 2026-09-21. Inert on
#: current traffic: every live M1 shape (pv2.x, v10) emits `depthBudget` on
#: every stage.
UNDECLARED_DEPTH_IMPORTANCE: str = "low"

#: Stages that are INFORMATIONAL ONLY and never count toward the verdict, no
#: matter their depth budget.
#:
#: `jobSpecificFit` is the whole of it: M1 gives it `depthBudget: 2` (medium),
#: so without this guard a CONCERNING job-fit claim flips a REAL to UNCERTAIN
#: — which contradicts the prompt's own rule that `jobDescriptionScore` must
#: not feed `fraudOpsReview` / `recruiterReview` / `proceedToNextStage` logic.
#: Evidence: session 332195be had 10 of 11 claims SUPPORTED or
#: PARTIALLY_SUPPORTED and only jobSpecificFit CONCERNING, and came out
#: UNCERTAIN. Mirrors the existing exclusions in `CounterRules`
#: (VERDICT_DRIVING_DIMENSIONS), `persistRiskFlags`
#: (RISK_FLAG_EXEMPT_DIMENSIONS) and `RoutingEngineService.evaluateRules`.
VERDICT_EXCLUDED_STAGES: frozenset[str] = frozenset(["jobSpecificFit"])

#: Dimensions that are INFORMATIONAL ONLY — a CONCERNING claim rolling up into
#: one of them never moves the verdict.
#:
#: Brain team, Sep 2026: `communicationClarity` is excluded alongside
#: `jobDescriptionScore`, and both keep raising their existing risk flags. This
#: is the dimension-level twin of `VERDICT_EXCLUDED_STAGES`, and it is the
#: durable half of the pair: the stage set has to name every stage that could
#: roll into an informational dimension, while this one holds however the group
#: mapping changes. (`communicationClarity` has no claim stage of its own today
#: — it is a whole-transcript rating — so this is what makes the exclusion
#: true by construction rather than by absence.)
#:
#: Mirrors `INFORMATIONAL_DIMENSIONS` in brain/types/score, which is what
#: keeps the same two dimensions out of the SC-3.0 verdict.
#:
#: NOT the same list as `RISK_FLAG_EXEMPT_DIMENSIONS`: `communicationClarity`
#: is excluded from the VERDICT but still raises `track_score_high_risk` when
#: it comes back CONCERNING, which is the behaviour it has always had and which
#: the brain team confirmed should stay.
VERDICT_EXCLUDED_DIMENSIONS: frozenset[str] = frozenset(["jobDescriptionScore", "communicationClarity"])

#: Stages that are probed and assessed but roll into NO dimension and cannot
#: move the verdict.
#:
#: Brain team, Sep 2026: "behavioralPlausibility + candidateAddendum — remove
#: entirely from verdict grouping". Neither appears in the summary prompt's
#: Rule 6 group table; both exist in this codebase's `StageIdSchema`. An
#: earlier revision rolled them into `roleCredibility`, which would have let a
#: stage the rubric never calibrated pull a real dimension's label down.
#:
#: They are still sent to Call 1 as claim threads. The prompt's aggregate
#: WRONG_CLAIM check is explicitly a scan of ALL the candidate's answers
#: together, so withholding two stages' answers would weaken a check that can
#: mark OTHER, counting claims CONCERNING. Their assessments are persisted on
#: the report blob and can surface in the interview-level concerns; they just
#: carry no dimension card and no vote.
UNGROUPED_STAGES: frozenset[str] = frozenset(["behavioralPlausibility", "candidateAddendum"])


def importance_of(stage_id: str, depth_by_stage: dict[str, Any]) -> str:
    """Importance of a claim's stage, from the M1 plan's depth budget."""
    depth = depth_by_stage.get(stage_id) if depth_by_stage else None
    if not _is_js_number(depth):
        return UNDECLARED_DEPTH_IMPORTANCE
    # JS indexes the table by String(depth): 2 and 2.0 hit, 2.5 / NaN miss.
    if isinstance(depth, float) and not depth.is_integer():
        return UNDECLARED_DEPTH_IMPORTANCE
    return DEPTH_TO_IMPORTANCE.get(int(depth)) or UNDECLARED_DEPTH_IMPORTANCE


def depth_by_stage_from_plan(plan_json: Optional[dict[str, Any]]) -> dict[str, Any]:
    """`{stageId: depthBudget}` from a persisted `plan_json`.

    Read defensively rather than through `PlanSchema`: this runs post-session
    over plans written by every M1 shape the system has shipped, and a strict
    parse failure would cost the depth map — and therefore the verdict — over
    fields that are all individually optional. Stages with no numeric
    `depthBudget` are simply absent from the map, which `importance_of` reads as
    undeclared.
    """
    out: dict[str, Any] = {}
    stages = plan_json.get("stages") if isinstance(plan_json, dict) else None
    if not isinstance(stages, list):
        return out
    for stage in stages:
        if not stage or not isinstance(stage, dict):
            continue
        sid = stage.get("stageId")
        depth = stage.get("depthBudget")
        if isinstance(sid, str) and sid and _is_js_number(depth):
            out[sid] = depth
    return out


# ───────────────────────────────────────────────────────────────────────────
# Stage → dimension mapping
# ───────────────────────────────────────────────────────────────────────────

#: Stages this pipeline must never roll into a dimension. All three carry
#: `depthBudget: 0`, so `buildClaimThreads` already drops them before Call 1 —
#: this is the second line of defence for a plan that omitted the budget.
NON_CLAIM_STAGES: frozenset[str] = frozenset(["opening", "identity", "closing"])

#: Exact-match stage → dimension, from the summary prompt's Rule 6 group
#: mapping, verbatim. Prefix families (`education*`, `employment*`) are handled
#: in `dimension_for_stage`.
#:
#: Stages this codebase can emit that Rule 6 does not name —
#: `behavioralPlausibility` and `candidateAddendum` — are deliberately absent:
#: see `UNGROUPED_STAGES`.
STAGE_TO_DIMENSION: dict[str, str] = {
    "chronology": "employment",
    "projectFocus": "roleCredibility",
    "roleCredibility": "roleCredibility",
    "consistencyStressTest": "roleCredibility",
    "jobSpecificFit": "jobDescriptionScore",
}


def dimension_for_stage(stage_id: Optional[str]) -> Optional[str]:
    """Which dimension a claim rolls up into, or None when it rolls into none:
    the three non-claim stages, and the `UNGROUPED_STAGES` the brain team
    removed from verdict grouping.

    An UNRECOGNISED stage id falls back to `roleCredibility` rather than being
    dropped. That is the opposite treatment to `UNGROUPED_STAGES`, and
    deliberately so: an unknown id is prompt or plan DRIFT — a stage nobody has
    decided about yet — and dropping it would let a CONCERNING claim vanish
    silently. The two named stages are a decision, not drift. The caller reports
    unmapped ids so the drift is visible in the logs.
    """
    sid = js_trim(stage_id or "")
    if not sid:
        return None
    if sid in NON_CLAIM_STAGES:
        return None
    if sid in UNGROUPED_STAGES:
        return None
    exact = STAGE_TO_DIMENSION.get(sid)
    if exact:
        return exact
    # `employmentSkim<N>` matches the employment prefix too, which is correct:
    # a skim probe is still an employment claim, just a shallower one.
    if sid.startswith("education"):
        return "education"
    if sid.startswith("employment"):
        return "employment"
    return "roleCredibility"


def is_mapped_stage(stage_id: Optional[str]) -> bool:
    """True when the stage id is one we have a decision about — whether that
    decision is a dimension, "no claim here", or "ungrouped". False means drift:
    `dimension_for_stage` guessed `roleCredibility`. Telemetry only.
    """
    sid = js_trim(stage_id or "")
    if not sid:
        return False
    return (
        sid in NON_CLAIM_STAGES
        or sid in UNGROUPED_STAGES
        or bool(STAGE_TO_DIMENSION.get(sid))
        or sid.startswith("education")
        or sid.startswith("employment")
    )


def is_claim_thread_stage(stage_id: Optional[str]) -> bool:
    """Whether a stage should be sent to Call 1 as a claim thread at all.

    Wider than "has a dimension": `UNGROUPED_STAGES` ARE probed and assessed,
    they just roll into no dimension and cannot move the verdict. Only the three
    stages that test no claim in the first place are withheld — and the
    orchestrator never evaluates those turns anyway, so this is a second line of
    defence rather than the only one.
    """
    sid = js_trim(stage_id or "")
    return bool(sid) and sid not in NON_CLAIM_STAGES


def claim_mean_score(claims: list[dict[str, Any]]) -> Optional[float]:
    """`overview.mean_score` equivalent over the claim verdicts, on the summary
    prompt's scale (SUPPORTED 5 / PARTIALLY_SUPPORTED 3 / CONCERNING 2).
    Persisted on the report blob for auditability; the reviewer UI's own
    mean comes from `alan_track_scores` and is unaffected.
    """
    if not claims:
        return None
    total = 0
    for c in claims:
        status = c.get("status")
        if status == "SUPPORTED":
            total += 5
        elif status == "PARTIALLY_SUPPORTED":
            total += 3
        else:
            total += 2
    rounded = js_round((total / len(claims)) * 10) / 10
    # Integral means come back as ints, like the JS number they mirror.
    return int(rounded) if float(rounded).is_integer() else rounded


__all__ = [
    "js_trim",
    "js_round",
    "js_number_str",
    "js_to_fixed",
    "js_string",
    "js_number",
    "js_slice",
    "js_truthy",
    "js_sorted_strings",
    "js_object_keys",
    "js_in",
    "JS_WS",
    "js_json_dumps",
    "JS_UNDEFINED",
    "ClaimImportanceOrExcluded",
    "DEPTH_TO_IMPORTANCE",
    "COUNTING_IMPORTANCES",
    "UNDECLARED_DEPTH_IMPORTANCE",
    "VERDICT_EXCLUDED_STAGES",
    "VERDICT_EXCLUDED_DIMENSIONS",
    "UNGROUPED_STAGES",
    "importance_of",
    "depth_by_stage_from_plan",
    "dimension_for_stage",
    "is_mapped_stage",
    "is_claim_thread_stage",
    "claim_mean_score",
]
