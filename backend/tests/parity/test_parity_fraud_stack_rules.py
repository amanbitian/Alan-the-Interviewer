"""Parity fuzz: the M5 v4 (SC-6.0) fraud stack vs the Python port.

Covers, against the ORIGINAL TypeScript under Node:

  brain/scoring/FraudStackRules       every export (R13 / R14, the Location v2
                                      overrides, the scorecard ↔ verdict snap)
  brain/scoring/ScorecardPostProcess  every export (INCOMPLETE card, curtain
                                      soft notes, projection onto the report)
  brain/M5ScorecardWriter             buildScorecardUserMessage (byte-identical
                                      `JSON.stringify(x, null, 2)`), `write`
                                      end to end with a fake brain / prompt
                                      store, `resolvePrompt`, the constants
  brain/types/fraudStack              M5ScorecardSchema / ScorecardVerdictSchema
                                      (success flag, defaults, passthrough,
                                      KEY ORDER of the parsed output)
  brain/scoring/M5TieredRules         SKIPPED tier, skippedTier, aggregate()
                                      with `locationOverride`
  brain/scoring/LivenessScorer        livenessTriggerReason (its new home)

Fixed-seed generators (hundreds of cases per function) plus hand-picked edge
cases. Results are compared as ORDERED JSON text, so key order is part of the
contract. Functions that mutate their arguments are compared on the mutated
arguments too, and `new Date()` is frozen to the same instant on both sides
(tools/ts_parity/shims/fraud_stack_shim.ts).

One normalisation, applied to the Python side only: `js_order` re-orders
integer-like object keys the way every JS object does ("2" before "10" before
any other key). A Python dict keeps the LLM's textual order for such keys; the
port's stringifiers apply the JS order when they write.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import logging
import random
import subprocess
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

import pytest
from pydantic import TypeAdapter

from buddy.services.buddy.brain import m5_scorecard_writer as sw
from buddy.services.buddy.brain.prompt_store import SystemPromptConfig
from buddy.services.buddy.brain.scoring import fraud_stack_rules as fr
from buddy.services.buddy.brain.scoring import liveness_scorer as lv
from buddy.services.buddy.brain.scoring import m5_tiered_rules as tr
from buddy.services.buddy.brain.scoring import scorecard_post_process as pp
from buddy.services.buddy.brain.scoring.m5_aggregator import JS_UNDEFINED, js_object_keys
from buddy.services.buddy.brain.types import fraud_stack as fs
from buddy.services.buddy.brain.types._zod import safe_parse
from tests.parity import m5_gen as g
from tests.parity.m5_bridge import js_normalize
from tests.parity.ts_bridge import HARNESS, _bundle, requires_ts, ts_call

B = "server/services/alan/brain/"
RULES = B + "scoring/FraudStackRules"
POST = B + "scoring/ScorecardPostProcess"
WRITER = B + "M5ScorecardWriter"
TYPES = B + "types/fraudStack"
TIERED = B + "scoring/M5TieredRules"
LIVE = B + "scoring/LivenessScorer"
SHIM = "fraud_stack_shim"
N = 600

EPOCH = datetime(1970, 1, 1)

# ─── bridge ───────────────────────────────────────────────────────────────

_RUNNER = r"""
const mod = require(process.argv[1]);
const fn = process.argv[2];
const calls = JSON.parse(require('fs').readFileSync(0, 'utf8'));
(async () => {
  const out = [];
  for (const args of calls) {
    try {
      let r = mod.__shim[fn](...args);
      if (r && typeof r.then === 'function') r = await r;
      out.push({ value: r === undefined ? null : r });
    } catch (e) {
      out.push({ __error__: String((e && e.message) || e) });
    }
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


def shim_run(module: str, fn: str, arg_lists: list[list[Any]]) -> list[dict[str, Any]]:
    """`__shim.<fn>(...args)` of the ORIGINAL TS module, once per arg list."""
    bundle = _bundle(module, SHIM)
    proc = subprocess.run(
        ["node", "-e", _RUNNER, str(bundle), fn],
        input=json.dumps(arg_lists),
        capture_output=True,
        text=True,
        cwd=HARNESS,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-4000:])
    return json.loads(proc.stdout)


def ts_constant(module: str, name: str) -> Any:
    return shim_run(module, "constant", [[name]])[0]["value"]


def js_order(v: Any) -> Any:
    """Re-key dicts in JS property order (integer-like keys first, ascending)."""
    if isinstance(v, dict):
        return {k: js_order(v[k]) for k in js_object_keys(v)}
    if isinstance(v, list):
        return [js_order(x) for x in v]
    return v


def canon(v: Any) -> str:
    """Order-sensitive text form of a JSON value."""
    return json.dumps(v, ensure_ascii=False)


def py_canon(v: Any) -> str:
    return canon(js_order(js_normalize(v)))


class _Clock:
    """Freeze `_utc_now` of the two modules that call `new Date()`."""

    def __init__(self, now_ms: Optional[int]) -> None:
        self.now_ms = now_ms
        self.saved: list[tuple[Any, Any]] = []

    def __enter__(self) -> None:
        if self.now_ms is None:
            return
        frozen = EPOCH + timedelta(milliseconds=self.now_ms)
        for mod in (pp, sw):
            self.saved.append((mod, mod._utc_now))
            mod._utc_now = lambda frozen=frozen: frozen  # type: ignore[attr-defined]

    def __exit__(self, *exc: Any) -> None:
        for mod, fn in self.saved:
            mod._utc_now = fn  # type: ignore[attr-defined]


def check_call(
    module: str,
    ts_fn: str,
    py_fn: Callable[..., Any],
    arg_lists: list[list[Any]],
    clocks: Optional[list[Optional[int]]] = None,
    max_rejected: float = 0.5,
) -> int:
    """Result AND post-call arguments of `py_fn` must equal the TS's, as ordered JSON."""
    clocks = clocks or [None] * len(arg_lists)
    ts = shim_run(module, "call", [[ts_fn, a, c] for a, c in zip(arg_lists, clocks)])
    mismatches = []
    rejected = 0
    for args, clock, t in zip(arg_lists, clocks, ts):
        py_args = copy.deepcopy(args)
        try:
            with _Clock(clock):
                result = py_fn(*py_args)
            p: Any = py_canon({"result": result, "args": py_args})
        except Exception as e:  # noqa: BLE001
            p = {"__error__": f"{type(e).__name__}: {e}"}
        if "__error__" in t:
            if isinstance(p, dict):
                rejected += 1  # both reject the input
                continue
            mismatches.append((args, p, t))
            continue
        if isinstance(p, dict) or p != canon(t["value"]):
            mismatches.append((args, p, canon(t["value"])))
    assert not mismatches, (
        f"{ts_fn}: {len(mismatches)}/{len(arg_lists)} mismatches; first:\n"
        f"args={json.dumps(mismatches[0][0], ensure_ascii=False)[:3000]}\n"
        f"py={mismatches[0][1]}\nts={mismatches[0][2]}"
    )
    assert rejected <= len(arg_lists) * max_rejected, (
        f"{ts_fn}: both sides rejected {rejected}/{len(arg_lists)} inputs — generator is off"
    )
    return len(arg_lists)


def rng(seed: int) -> random.Random:
    return random.Random(seed)


def opt(r: random.Random, v: Any) -> list[Any]:
    """An argument that may be `undefined`: JSON cannot carry it, so the call
    simply has one argument fewer."""
    return [] if v is g.MISSING else [v]


# ─── generators ───────────────────────────────────────────────────────────

WS = ["", "", "", " ", "\t", "\n", " ", "﻿", " ", " ", "\x1c", "\x85", "​"]
FRAUD_VERDICTS = sorted(fs.TIER4_FRAUD_VERDICTS)
PIPELINE_VERDICTS = FRAUD_VERDICTS * 3 + [
    "REAL", "REAL", "REAL", "NOT_CHECKED", "INSUFFICIENT_DATA", "HEAVILY_DARK", "HEAVILY_BLURRED",
    "NEEDS_REVIEW_UNCERTAIN", "VOICE_SUSPICIOUS", "fraud_impersonation", " AI_VOICE", "", None, g.MISSING, 5, True,
    ["AI_VOICE"], {"verdict": "AI_VOICE"},
]
COUNTS = [0, 1, 3, 10, 2.5, 1e21, -1, None, g.MISSING, "3", True]


def pad(r: random.Random, s: str) -> str:
    return r.choice(WS) + s + r.choice(WS)


def compact_pipeline(r: random.Random, verdicts: Optional[list[Any]] = None) -> Any:
    if r.random() < 0.05:
        return r.choice([None, g.MISSING, {}, "REAL", 0, []])
    p: dict[str, Any] = {}
    g.put(p, "verdict", r.choice(verdicts or PIPELINE_VERDICTS))
    g.put(p, "evidence", r.choice([g.text(r, 0, 6), g.MISSING]))
    g.put(p, "framesFlagged", r.choice(COUNTS))
    g.put(p, "framesTotal", r.choice(COUNTS))
    g.put(p, "gptReasoning", r.choice([g.text(r, 1, 6), "nose and jaw differ", "", None, g.MISSING, 0, 7, ["a", None]]))
    g.put(p, "gptVerdict", r.choice(["SAME", "DIFFERENT_PERSON", None, g.MISSING]))
    g.put(p, "adaFaceSim", r.choice([None, 0.12, 0.6, g.MISSING]))
    g.put(p, "topFlaggedFrames", r.choice([[], [{"frame": "t006.jpg", "content": "c", "reasoning": "r"}], g.MISSING]))
    return p


def tier4_block(r: random.Random, curtain_verdicts: Optional[list[Any]] = None) -> Any:
    x = r.random()
    if x < 0.05:
        return r.choice([
            None, {}, {"overallVerdict": "FRAUD"}, {"overallVerdict": "FRAUD", "pipelines": None},
            {"overallVerdict": "REAL", "pipelines": {}}, {"overallVerdict": "FRAUD", "pipelines": {}},
            {"pipelines": "x"}, {"pipelines": {"curtain": None}},
        ])
    b: dict[str, Any] = {}
    g.put(b, "overallVerdict", r.choice(["FRAUD"] * 6 + ["REAL", "SUSPICIOUS", "fraud", None, g.MISSING]))
    g.put(b, "overallReason", r.choice([g.text(r, 1, 5), "flagged by: video", "", None, g.MISSING]))
    names = list(fs.TIER4_PIPELINES)
    if r.random() < 0.3:
        r.shuffle(names)
    pipelines: dict[str, Any] = {}
    for name in names:
        g.put(pipelines, name, compact_pipeline(r, curtain_verdicts if name == "curtain" else None))
    b["pipelines"] = pipelines
    return b


PROBLEMS = ["PROBLEM_1", "PROBLEM_2", "PROBLEM_3", "PROBLEM_4", "PROBLEM_5"]


def location_block(r: random.Random, wild: bool = True) -> dict[str, Any]:
    if wild and r.random() < 0.03:
        return r.choice([{}, {"problem": None}, {"problem": "PROBLEM_2"}])
    b: dict[str, Any] = {}
    for k in ("profileCountry", "candidateSaidCountry", "deviceCountry"):
        b[k] = r.choice(["IN", "US", "BLANK", None])
    b["browserTimezone"] = r.choice(["Asia/Kolkata", "America/Chicago", None])
    b["browserTzCountryGuess"] = r.choice(["IN", "US", None])
    b["utcOffsetTolerant"] = r.choice([True, False])
    problems: list[Any] = PROBLEMS * 3 + [None] * 6
    narratives: list[Any] = [g.text(r, 1, 8)] * 6
    if wild:
        problems += [g.MISSING, "", "problem_x", "İSTANBUL_ΟΣ", "ẞTRASSE", 0, 3, True, False, ["PROBLEM_1"]]
        narratives += ["", None, g.MISSING, 5]
    g.put(b, "problem", r.choice(problems))
    g.put(b, "narrative", r.choice(narratives))
    b["candidateSaidCity"] = r.choice(["Bangalore", None])
    b["candidateSaidVerbatim"] = g.text(r, 0, 4)
    return b


VERDICT_STRS = ["REAL", "REAL", "UNCERTAIN", "FAKE", "INCOMPLETE", "real", " fake ", "Uncertain", "", "bogus"]
ACTIONS = ["proceed_to_next_stage", "recruiter_review", "fraud_ops_review", "followup_interview", ""]
SEVERITIES = ["none", "medium", "high", ""]
CATEGORY_KEYS = list(pp.SCORECARD_CATEGORY_TO_DIMENSION) * 3 + [
    "identity", "liveness", "location", " employment ", "Employment", "job_specific_fit\n", " education",
    "﻿role_credibility ", "\x85education", "education​", "unknown", "", None, g.MISSING, 5,
]
# NOT generated: Object.prototype member names ("constructor", "toString", …)
# as a category_key. The TS indexes a plain object literal, so those resolve to
# a function and leave a junk key in `byDimension`; the port skips them (see
# scorecard_post_process.project_scorecard). No report row is touched either way.


def prose(r: random.Random, wild: bool) -> Any:
    choices: list[Any] = [pad(r, g.text(r, 1, 6))] * 5 + ["", "  ", " ﻿", g.MISSING]
    if wild:
        choices += [None, 5, 0, True, ["x"], {"a": 1}, "\x85", "​"]
    return r.choice(choices)


def evidence_refs(r: random.Random, wild: bool) -> Any:
    x = r.random()
    if x < 0.2:
        return g.MISSING
    if wild and x < 0.3:
        return r.choice([None, "Q3", {}, 5])
    refs: list[Any] = []
    for _ in range(r.randint(0, 3)):
        if wild and r.random() < 0.15:
            refs.append(r.choice([None, "Q1", 3, [], {}]))
            continue
        ref: dict[str, Any] = {"q": f"Q{r.randint(1, 9)}"}
        g.put(ref, "excerpt", prose(r, wild))
        refs.append(ref)
    return refs


def assessment(r: random.Random, wild: bool) -> Any:
    if wild and r.random() < 0.08:
        return r.choice([None, "x", 5, [], {}, True])
    a: dict[str, Any] = {}
    key = r.choice(CATEGORY_KEYS if wild else list(pp.SCORECARD_CATEGORY_TO_DIMENSION) + ["identity", "liveness"])
    g.put(a, "category_key", key)
    g.put(a, "result", r.choice(["supported", "concerning", g.MISSING]))
    g.put(a, "summary_bullet", prose(r, wild))
    g.put(a, "why_concerning_bullet", prose(r, wild))
    g.put(a, "evidence_refs", evidence_refs(r, wild))
    return a


def concern(r: random.Random, wild: bool) -> Any:
    if wild and r.random() < 0.1:
        return r.choice([None, "x", 5, [], {}])
    c: dict[str, Any] = {"severity_icon": r.choice(["info", "warning"])}
    g.put(c, "title", prose(r, wild))
    g.put(c, "description", prose(r, wild))
    return c


def fraud_assessment(r: random.Random, wild: bool) -> dict[str, Any]:
    f: dict[str, Any] = {}
    g.put(f, "severity_label", r.choice(VERDICT_STRS + [g.MISSING]) if not wild else r.choice(VERDICT_STRS + [g.MISSING, None, 5]))
    g.put(f, "one_line", prose(r, wild))
    x = r.random()
    if x < 0.5:
        obs = []
        for _ in range(r.randint(0, 3)):
            if wild and r.random() < 0.15:
                obs.append(r.choice([None, "x", 5, []]))
            else:
                o: dict[str, Any] = {"pattern": "P"}
                g.put(o, "observation", prose(r, wild))
                obs.append(o)
        f["concerns"] = obs
    elif wild and x < 0.6:
        f["concerns"] = r.choice([None, "x", {}, 5])
    g.put(f, "patterns", r.choice([[], ["A"], g.MISSING]))
    return f


def overview(r: random.Random, mode: str) -> dict[str, Any]:
    wild = mode != "valid"
    o: dict[str, Any] = {}
    g.put(o, "candidate_name", r.choice([g.text(r, 1, 2), g.MISSING]))
    g.put(o, "result", r.choice(VERDICT_STRS + [g.MISSING] + ([None, 5, True] if wild else [])))
    g.put(o, "recommended_action", r.choice(ACTIONS + [g.MISSING] + ([None, 0] if wild else [])))
    g.put(o, "fraud_severity", r.choice(SEVERITIES + [g.MISSING] + ([None, ["none"]] if wild else [])))
    g.put(o, "headline_reason", r.choice(["", "", pad(r, g.text(r, 1, 6)), "  ", g.MISSING] + ([None, 5, 0, ["x"]] if wild else [])))
    x = r.random()
    if x < 0.8:
        bullets: list[Any] = [prose(r, False) for _ in range(r.randint(0, 5))]
        bullets = ["" if b is g.MISSING else b for b in bullets]
        if wild and r.random() < 0.2:
            bullets.insert(r.randint(0, len(bullets)), r.choice([None, 5, {}, []]))
        o["candidate_summary_bullets"] = bullets
    elif wild and x < 0.9:
        o["candidate_summary_bullets"] = r.choice([None, "a, b", {}, 5])
    g.put(o, "mean_score", r.choice([3.5, 4, 4.0, g.MISSING]))
    return o


def scorecard(r: random.Random, mode: str) -> dict[str, Any]:
    """`valid`  passes M5ScorecardSchema;
    `snap`   verdict-bearing values of any type, but the three objects the TS
             writes into stay object / falsy (a truthy primitive there is a
             strict-mode TypeError in the compiled TS that the sloppy-mode
             parity bundle would not reproduce);
    `wild`   anything, anywhere — for the readers (projection, soft note)."""
    wild = mode == "wild"
    sc: dict[str, Any] = {}
    g.put(sc, "schema_version", r.choice(["v2.9", "", g.MISSING]))
    ov: Any = overview(r, mode)
    if wild and r.random() < 0.05:
        ov = r.choice([None, "nope", [], 5, g.MISSING])
    elif mode == "snap" and r.random() < 0.03:
        ov = r.choice([None, g.MISSING])
    g.put(sc, "overview", ov)

    fa_choices: list[Any] = [fraud_assessment(r, mode != "valid")] * 6 + [{}, g.MISSING]
    if mode == "snap":
        fa_choices += [None, 0, "", False]
    if wild:
        fa_choices += [None, "x", [], 5]
    tc: dict[str, Any] = {}
    g.put(tc, "fraud_assessment", r.choice(fa_choices))
    g.put(tc, "other_card", r.choice([{"a": 1}, g.MISSING]))
    tc_choices: list[Any] = [tc] * 6 + [{}, g.MISSING]
    if mode == "snap":
        tc_choices += [None, "str", 5]
    if wild:
        tc_choices += [None, "str", [], 5]
    g.put(sc, "top_cards", r.choice(tc_choices))

    ra: dict[str, Any] = {}
    g.put(ra, "fraud_verdict", r.choice(VERDICT_STRS + [g.MISSING] + ([None, 5] if mode != "valid" else [])))
    g.put(ra, "fraud_summary", r.choice([g.text(r, 1, 8), "", g.MISSING] + ([None, 5, " padded "] if mode != "valid" else [])))
    ra_choices: list[Any] = [ra] * 6 + [{}, g.MISSING]
    if mode == "snap":
        ra_choices += [None, 0, "", False]
    if wild:
        ra_choices += [None, "x", [], 5]
    g.put(sc, "resume_authenticity", r.choice(ra_choices))

    ia: Any = [assessment(r, mode != "valid") for _ in range(r.randint(0, 7))]
    if wild and r.random() < 0.06:
        ia = r.choice([None, "x", {}, 5])
    g.put(sc, "interview_assessments", ia if r.random() < 0.9 else g.MISSING)

    cl: Any = [concern(r, mode != "valid") for _ in range(r.randint(0, 3))]
    if wild and r.random() < 0.08:
        cl = r.choice([None, "x", {}, 5])
    g.put(sc, "concerns_list", cl if r.random() < 0.6 else g.MISSING)
    chips: Any = [prose(r, False) for _ in range(r.randint(0, 3))]
    chips = ["" if c is g.MISSING else c for c in chips]
    if wild and r.random() < 0.1:
        chips = r.choice([None, "chip", [None, 3, "ok"]])
    g.put(sc, "key_concerns_chips", chips if r.random() < 0.4 else g.MISSING)
    g.put(sc, "reviewer_notes", prose(r, mode != "valid"))
    g.put(sc, "integrity_signals", r.choice([{"face_visible_ratio": 1}, g.MISSING]))
    return sc


def json_value(r: random.Random, depth: int = 0) -> Any:
    """Any JSON value, biased toward what JSON.stringify formats differently
    from Python's json: number spellings, escapes, lone surrogates, empty
    containers, integer-like keys."""
    x = r.random()
    if depth > 4 or x < 0.4:
        return r.choice([
            None, True, False, 0, -1, 7, 2**31, 2**53 - 1, 2**53 + 1, -(2**63), 10**21, 10**22,
            0.1, 1.0, 2.5, -0.0, 1e21, 1e-7, 123456789.123, 5e-324, 1.7976931348623157e308, 100.0, 1e20,
            0.000001, 1.5e-10, -3.25, 0.30000000000000004, 4.35,
            g.text(r, 0, 6), "", "é", "😀", "a b c", "\x00\x01\x1f\x7f", '"q"\\', "\ud800", "a\udfffb",
            "\ud83d", "tab\t\b\f\r", "line\nbreak", "</script>", " ﻿", "日本語", "\u0085",
        ])
    if x < 0.7:
        return [json_value(r, depth + 1) for _ in range(r.randint(0, 4))]
    keys = ["finalVerdict", "tier4", "locationV2", "transcript", "evidenceIndex", "a b", "", "10", "2", "01", "-1",
            "1.5", "0", "4294967294", "4294967295", " ", "ключ", "😀", '"', "line\n", "trackScores", "q", "\ud800"]
    out: dict[str, Any] = {}
    for k in r.sample(keys, r.randint(0, 6)):
        out[k] = json_value(r, depth + 1)
    return out


def clock(r: random.Random) -> int:
    return r.choice([
        0, 999, 86_399_999, 1_762_905_599_999, 1_762_905_600_000, 951_782_400_000,  # 2000-02-29
        r.randint(946_684_800_000, 4_102_444_800_000), r.randint(946_684_800_000, 4_102_444_800_000),
    ])


# ─── constants ────────────────────────────────────────────────────────────


@requires_ts
@pytest.mark.parametrize(
    "module,py_mod,name",
    [(RULES, fr, n) for n in ["FRAUD_STACK_RULE_IDS", "TIER4_BUSINESS_NAMES"]]
    + [(POST, pp, n) for n in ["INCOMPLETE_SCORECARD_MODEL", "INCOMPLETE_SCORECARD_HEADLINE",
                               "SCORECARD_CATEGORY_TO_DIMENSION"]]
    + [(WRITER, sw, n) for n in ["M5_SUMMARY_PROMPT_KEY", "M5_SCORECARD_MAX_TOKENS"]]
    + [(TYPES, fs, n) for n in ["TIER4_PIPELINES", "TIER4_FRAUD_VERDICTS"]]
    + [(TIERED, tr, "VERDICT_SEVERITY"), (LIVE, lv, "LIVENESS_TRIGGER_SLOW_PCT")],
)
def test_constants_match(module, py_mod, name):
    py = getattr(py_mod, name)
    if isinstance(py, (set, frozenset)):
        py = sorted(py)
    # Ordered: TIER4_BUSINESS_NAMES' key order IS the registry order.
    assert py_canon(py) == canon(ts_constant(module, name))


# ─── FraudStackRules ──────────────────────────────────────────────────────


@requires_ts
def test_tier4_fraud_pipelines_and_bullets():
    r = rng(101)
    cases = [[tier4_block(r)] for _ in range(N)]
    # hand-picked: every pipeline firing, frames typed / untyped, reasoning present / absent
    full = {
        "overallVerdict": "FRAUD", "overallReason": "flagged by: identity, curtain, video, audio",
        "pipelines": {
            "identity": {"verdict": "FRAUD_IMPERSONATION", "gptReasoning": "nose and jaw differ"},
            "curtain": {"verdict": "CURTAIN_BACKGROUND", "framesFlagged": 2, "framesTotal": 5},
            "video": {"verdict": "AI_TOOL_USAGE", "framesFlagged": 3.0, "framesTotal": 10},
            "audio": {"verdict": "AI_VOICE", "framesFlagged": 1, "framesTotal": 1},
        },
    }
    cases += [[full], [{**full, "pipelines": dict(reversed(list(full["pipelines"].items())))}]]
    cases += [[{"pipelines": {"identity": {"verdict": "FRAUD_IMPERSONATION", "gptReasoning": v}}}]
              for v in ["", None, 0, 5, "x", [], ["a"], {}]]
    cases += [[{"pipelines": {"video": {"verdict": "AI_TOOL_USAGE", "framesFlagged": a, "framesTotal": b}}}]
              for a in [0, 3, "3", None, True, 2.5] for b in [10, "10", None, False, 1e21]]
    check_call(RULES, "tier4FraudPipelines", fr.tier4_fraud_pipelines, cases)
    check_call(RULES, "tier4EscalationBullets", fr.tier4_escalation_bullets, cases)


@requires_ts
def test_apply_fraud_stack_verdict_rules():
    r = rng(102)
    cases = []
    for _ in range(N * 2):
        a: dict[str, Any] = {}
        g.put(a, "verdict", r.choice(["REAL"] * 5 + ["UNCERTAIN", "UNCERTAIN", "FAKE", "FAKE", "INCOMPLETE",
                                                    "INCOMPLETE", "bogus", "real", None, g.MISSING]))
        g.put(a, "tier4", r.choice([tier4_block(r), tier4_block(r), None, g.MISSING]))
        g.put(a, "locationV2", r.choice([location_block(r), location_block(r), None, g.MISSING]))
        cases.append([a])
    for verdict in ["REAL", "UNCERTAIN", "FAKE", "INCOMPLETE"]:
        for t4 in [None, {"overallVerdict": "SUSPICIOUS", "overallReason": "errors: video", "pipelines": {}},
                   {"overallVerdict": "FRAUD", "overallReason": "flagged by: video",
                    "pipelines": {"video": {"verdict": "AI_TOOL_USAGE", "framesFlagged": 3, "framesTotal": 10}}}]:
            for loc in [None, location_block(rng(1), False), {"problem": "PROBLEM_2", "narrative": "No location."},
                        {"problem": None, "narrative": "ok"}]:
                cases.append([{"verdict": verdict, "tier4": t4, "locationV2": loc}])
    check_call(RULES, "applyFraudStackVerdictRules", fr.apply_fraud_stack_verdict_rules, cases, max_rejected=0.1)


@requires_ts
def test_location_v2_overrides_and_tier2_location_only():
    r = rng(103)
    blocks = [[location_block(r)] for _ in range(N)]
    blocks += [[{"problem": p, "narrative": "n"}] for p in PROBLEMS + [None, "", "Problem_İ", "ΣΑΣ"]]
    check_call(RULES, "locationV2TierOverride", fr.location_v2_tier_override, blocks)
    check_call(RULES, "locationV2AggregateOverride", fr.location_v2_aggregate_override, blocks)
    outs = []
    for _ in range(N):
        o: dict[str, Any] = {}
        g.put(o, "verdict", r.choice(["UNCERTAIN", "UNCERTAIN", "FAKE", "CLEAN", "INCOMPLETE", "uncertain", None, g.MISSING]))
        g.put(o, "explicitAbandonment", r.choice([True, False, False, None, g.MISSING, 0, 1, "", "x", [], {}]))
        outs.append([o])
    check_call(RULES, "tier2IsLocationOnly", fr.tier2_is_location_only, outs)


@requires_ts
def test_scorecard_fields_for_verdict():
    cases = [[v] for v in ["REAL", "UNCERTAIN", "FAKE", "INCOMPLETE", "real", "", None, 5, True, "bogus", ["REAL"]]]
    check_call(RULES, "scorecardFieldsForVerdict", fr.scorecard_fields_for_verdict, cases)


@requires_ts
def test_snap_scorecard_to_verdict():
    r = rng(104)
    verdicts = ["REAL", "REAL", "UNCERTAIN", "FAKE", "INCOMPLETE", "bogus", None]
    cases = [[scorecard(r, "snap"), r.choice(verdicts)] for _ in range(N * 2)]
    cases += [[scorecard(r, "valid"), r.choice(verdicts[:4])] for _ in range(N)]
    # already-agreeing cards (nothing to snap) for each verdict
    for v in ["REAL", "UNCERTAIN", "FAKE"]:
        f = fr.scorecard_fields_for_verdict(v)
        cases.append([{"overview": {**f, "headline_reason": ""}, "top_cards": {"fraud_assessment": {"severity_label": v}},
                       "resume_authenticity": {"fraud_verdict": v}}, v])
        cases.append([{"overview": {**f, "headline_reason": "left over"}, "top_cards": {}}, v])
    check_call(RULES, "snapScorecardToVerdict", fr.snap_scorecard_to_verdict, cases, max_rejected=0.1)


# ─── ScorecardPostProcess ─────────────────────────────────────────────────


@requires_ts
def test_build_incomplete_scorecard():
    r = rng(105)
    cases, clocks = [], []
    for _ in range(N):
        a: dict[str, Any] = {}
        g.put(a, "sessionId", r.choice(["sid", "9f1c", "", g.MISSING]))
        g.put(a, "userId", r.choice([42, 0, 7, None, g.MISSING, 4.5, "77", 2**53, True, -1]))
        g.put(a, "candidateName", r.choice([g.text(r, 1, 2), "Rajeev", None, g.MISSING]))
        g.put(a, "roleTitle", r.choice(["Senior SWE", "", None, g.MISSING]))
        g.put(a, "reason", r.choice([g.text(r, 1, 8), pad(r, "cut off after Q3"), "  ", "", " ﻿",
                                     "\x85", "​", None, g.MISSING, 5, ["x"]]))
        g.put(a, "schemaVersion", r.choice(["v2.9", "v2.15", "", g.MISSING]))
        g.put(a, "promptId", r.choice(["row-1", None, g.MISSING]))
        cases.append([a])
        clocks.append(clock(r))
    check_call(POST, "buildIncompleteScorecard", pp.build_incomplete_scorecard, cases, clocks, max_rejected=0.3)


@requires_ts
def test_append_curtain_soft_note():
    r = rng(106)
    curtain = ["HEAVILY_DARK"] * 4 + ["HEAVILY_BLURRED"] * 4 + ["REAL", "CURTAIN_BACKGROUND", "heavily_dark", None, g.MISSING, 5]
    cases = []
    for _ in range(N):
        cases.append([scorecard(r, "wild"), *opt(r, r.choice([tier4_block(r, curtain)] * 8 + [None, g.MISSING]))])
    for v in ["HEAVILY_DARK", "HEAVILY_BLURRED"]:
        t4 = {"pipelines": {"curtain": {"verdict": v}}}
        cases += [[{}, t4], [{"overview": {}}, t4],
                  [{"top_cards": {"fraud_assessment": {"concerns": [{"pattern": "X"}]}}, "concerns_list": [{"title": "t"}],
                    "resume_authenticity": {"fraud_summary": "Claims held up. "}}, t4],
                  [{"resume_authenticity": {"fraud_summary": "  "}}, t4]]
    check_call(POST, "appendCurtainSoftNote", pp.append_curtain_soft_note, cases)
    # A second pass over the already-noted cards: the two concern entries are
    # appended again, the résumé sentence is not ("once").
    again = []
    for args in cases:
        a = copy.deepcopy(args)
        if pp.append_curtain_soft_note(*a) is not None:
            again.append([js_normalize(a[0]), *a[1:]])
    assert len(again) > N // 3
    check_call(POST, "appendCurtainSoftNote", pp.append_curtain_soft_note, again)


@requires_ts
def test_project_scorecard():
    r = rng(107)
    cases = [[scorecard(r, "wild")] for _ in range(N * 2)] + [[scorecard(r, "valid")] for _ in range(N)]
    cases += [[{}], [{"overview": None, "top_cards": None}], [{"reviewer_notes": " only notes "}],
              [{"overview": {"headline_reason": "H", "candidate_summary_bullets": ["a", "b"]}}],
              [{"overview": {"headline_reason": "", "candidate_summary_bullets": ["a", " ", "b", "c"]}}],
              [{"interview_assessments": [{"category_key": "employment", "summary_bullet": "first"},
                                          {"category_key": "education", "summary_bullet": "edu"},
                                          {"category_key": " employment ", "summary_bullet": "second"}]}]]
    check_call(POST, "projectScorecard", pp.project_scorecard, cases, max_rejected=0)


DIMS = ["employment", "education", "roleCredibility", "communicationClarity", "jobDescriptionScore", "identity", "liveness"]


def _row(r: random.Random) -> dict[str, Any]:
    return {
        "label": r.choice(["PASS", "UNCERTAIN", "CONCERNING"]), "status": "likelyTrue", "score": r.randint(2, 5),
        "reasonBullets": ["old"], "summary": "old", "topEvidence": ["old evidence"], "topConcerns": ["old concern"],
        "evidenceQuestion": None,
    }


def _report(r: random.Random) -> dict[str, Any]:
    track: dict[str, Any] = {}
    for d in r.sample(DIMS, len(DIMS)):
        g.put(track, d, r.choice([_row(r)] * 8 + [None, g.MISSING, {}]))
    rep: dict[str, Any] = {"finalVerdict": "UNCERTAIN", "trackScores": track}
    g.put(rep, "finalVerdictReasonBullets", r.choice([["claim-derived reason"], [], g.MISSING]))
    return rep


@requires_ts
def test_apply_scorecard_projection():
    r = rng(108)
    cases = []
    for _ in range(N):
        projection = js_normalize(pp.project_scorecard(scorecard(r, r.choice(["valid", "valid", "wild"]))))
        leading = [g.text(r, 1, 5) for _ in range(r.randint(0, 2))]
        cases.append([_report(r), projection, leading])
    empty = {"summary": "", "reasonBullets": [], "topConcerns": [], "topEvidence": []}
    full = {"summary": "s", "reasonBullets": ["s", "w"], "topConcerns": ["w"], "topEvidence": ["e"]}
    narrative = {"keyHighlights": [], "keyConcerns": [], "reviewerFollowups": []}
    for by_dim in [{}, {"employment": empty}, {"employment": full, "education": empty, "liveness": full},
                   {"unknownDim": full, "roleCredibility": full}]:
        for reason in ["", "Because."]:
            cases.append([_report(r), {"recommendationReason": reason, "narrative": narrative, "byDimension": by_dim},
                          ["lead"]])
    check_call(POST, "applyScorecardProjection", pp.apply_scorecard_projection, cases, max_rejected=0)


# ─── M5ScorecardWriter ────────────────────────────────────────────────────


@requires_ts
def test_build_scorecard_user_message_is_byte_identical():
    r = rng(109)
    values = [json_value(r) for _ in range(N * 2)]
    values += [
        {}, [], "", 0, None, {"finalVerdict": "REAL", "tier4": {"overallVerdict": "REAL"}},
        {"b": 1, "2": [], "1": {}, "a": [[], {}, [[]]], "10": {"z": None, "0": 1}},
        {"n": [1.0, 2.50, -0.0, 1e21, 1e-7, 2**53 + 1, 0.1 + 0.2]},
        {"s": "é😀 \x00\x1f\x7f\"\\\t\n\r\b\f\ud800</x>"},
    ]
    ts = shim_run(WRITER, "call", [["buildScorecardUserMessage", [v]] for v in values])
    for v, t in zip(values, ts):
        expected = t["value"]["result"]
        got = sw.build_scorecard_user_message(v)
        assert got == expected, f"input={json.dumps(v)[:800]}\npy={got!r}\nts={expected!r}"
        # byte-identical on the wire (lone surrogates are \u-escaped by both, so this always encodes)
        assert got.encode("utf-8") == expected.encode("utf-8")
    # `buildScorecardUserMessage(undefined)`
    undefined = shim_run(WRITER, "call", [["buildScorecardUserMessage", []]])[0]["value"]["result"]
    assert sw.build_scorecard_user_message(JS_UNDEFINED) == undefined
    assert undefined.endswith("```json\nundefined\n```")


def wrap(r: random.Random, obj: Any) -> str:
    """The canned LLM text: clean JSON, fenced, wrapped in prose, trailing
    comma (repairable), truncated, or garbage."""
    body = json.dumps(obj, ensure_ascii=r.random() < 0.3, indent=r.choice([None, 2]))
    x = r.random()
    if x < 0.15:
        return "```json\n" + body + "\n```"
    if x < 0.25:
        return "Here is the scorecard:\n" + body + "\nThanks."
    if x < 0.3 and body.endswith("}"):
        return body[:-1].rstrip() + ",}"
    if x < 0.33:
        return body[: max(1, len(body) // 2)]
    if x < 0.36:
        return r.choice(["", "not json", "[]", "null", '"str"', "42", "{}", "{\"overview\": \"nope\"}"])
    return body


class _FakeUsage:
    inputTokens = 11
    outputTokens = 22


class _FakeResult:
    def __init__(self, text: str, model: Any) -> None:
        self.text = text
        self.usage = _FakeUsage()
        self.latencyMs = 33
        self.model = model
        self.isFallback = False
        self.fallbackOf = None


class _FakeBrain:
    def __init__(self, setup: dict[str, Any]) -> None:
        self.setup = setup
        self.calls: list[dict[str, Any]] = []

    def call(self, args: Any) -> _FakeResult:
        d = dataclasses.asdict(args)
        self.calls.append(d)
        if self.setup.get("brainThrows"):
            raise RuntimeError(self.setup["brainThrows"])
        text = self.setup.get("brainText")
        model = self.setup.get("resultModel")
        return _FakeResult("" if text is None else text, model if model is not None else d.get("model"))


DEFAULT_PROMPT = {"content": "SYSTEM PROMPT", "modelName": "m-model", "promptId": "row-7", "version": "v2.9"}


class _FakeStore:
    def __init__(self, setup: dict[str, Any]) -> None:
        prompt = setup["prompt"] if "prompt" in setup else DEFAULT_PROMPT
        self.prompt = None if prompt is None else SystemPromptConfig(**prompt)
        self.calls: list[list[Any]] = []

    def try_get_system_prompt_with_model(self, key: str, tcid: Any) -> Any:
        self.calls.append([key, tcid])
        return self.prompt


class _Levels(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.levels: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.levels.append({"WARNING": "warn"}.get(record.levelname, record.levelname.lower()))


def _py_write(setup: dict[str, Any], args: dict[str, Any], resolved: Optional[dict[str, Any]], now_ms: int) -> dict[str, Any]:
    brain, store = _FakeBrain(setup), _FakeStore(setup)
    handler = _Levels()
    sw.logger.addHandler(handler)
    old_level = sw.logger.level
    sw.logger.setLevel(logging.DEBUG)
    out: dict[str, Any]
    try:
        with _Clock(now_ms):
            writer = sw.M5ScorecardWriter(brain=brain, prompt_store=store)  # type: ignore[arg-type]
            cfg = None if resolved is None else SystemPromptConfig(**resolved)
            value = writer.write(args, cfg) if cfg is not None else writer.write(args)
        out = {"value": value}
    except Exception as e:  # noqa: BLE001
        out = {"error": str(e)}
    finally:
        sw.logger.removeHandler(handler)
        sw.logger.setLevel(old_level)
    return {**out, "brainCalls": brain.calls, "promptCalls": store.calls, "levels": handler.levels}


@requires_ts
def test_scorecard_writer_write_end_to_end():
    r = rng(110)
    fuzz_cards = ts_call(TYPES, "__shim.cases", "M5ScorecardSchema", 4242, 150, 150, shim="zodFuzz")
    cases = []
    for i in range(N):
        x = r.random()
        card = r.choice(fuzz_cards) if x < 0.3 else scorecard(r, "valid" if x < 0.85 else "wild")
        setup: dict[str, Any] = {"brainText": wrap(r, card)}
        if r.random() < 0.05:
            setup["brainThrows"] = "brain down"
        if r.random() < 0.15:
            setup["resultModel"] = "fallback-model"
        px = r.random()
        if px < 0.08:
            setup["prompt"] = None
        elif px < 0.3:
            setup["prompt"] = {"content": g.text(r, 1, 8) + " é😀", "modelName": r.choice(["gpt-5.4", None]),
                               "promptId": f"row-{i}", "version": r.choice(["v2.9", "v2.15", ""])}
        resolved = None
        if r.random() < 0.3:
            resolved = {"content": "RESOLVED PROMPT", "modelName": r.choice(["gpt-5.4", None]),
                        "promptId": "resolved-row", "version": "v2.10"}
        inp = r.choice([json_value(r, 3), {"finalVerdict": "REAL", "tier4": tier4_block(r), "locationV2": location_block(r),
                                           "transcript": [{"q": "Q1", "question": "hi", "candidateResponse": "hello"}] * r.randint(0, 3),
                                           "evidenceIndex": []}])
        if isinstance(inp, (str, int, float)) or inp is None:
            # A primitive input is the TS's `'tier4' in <primitive>` TypeError — keep it
            # rare, and out of the range where only the number's SPELLING in that
            # message differs (a Python int beyond 2**53 prints exactly).
            if isinstance(inp, (int, float)) and not isinstance(inp, bool) and abs(inp) >= 2**53:
                inp = 7
            inp = r.choice([inp, {}, {}, {}])
        args: dict[str, Any] = {"sessionId": f"sess-{i}", "input": inp,
                                "lockedVerdict": r.choice(["REAL", "REAL", "UNCERTAIN", "FAKE", "INCOMPLETE"])}
        g.put(args, "trackChallengeId", r.choice([5, 12, None, g.MISSING]))
        if r.random() < 0.02:
            del args["input"]
        cases.append([setup, args, resolved, clock(r)])

    # hand-picked: an agreeing card (no snap, no warning), a disagreeing one, a `_provenance` the model wrote itself
    agree = {"schema_version": "model-said", "overview": {"result": " real ", "recommended_action": "proceed_to_next_stage",
                                                           "fraud_severity": "none", "headline_reason": ""},
             "top_cards": {"fraud_assessment": {"severity_label": "real"}}, "resume_authenticity": {"fraud_verdict": "REAL"}}
    base_args = {"sessionId": "s", "input": {"finalVerdict": "REAL"}, "lockedVerdict": "REAL", "trackChallengeId": 3}
    cases.append([{"brainText": json.dumps(agree)}, base_args, None, 1_762_905_599_999])
    cases.append([{"brainText": json.dumps(agree)}, {**base_args, "lockedVerdict": "FAKE"}, None, 0])
    cases.append([{"brainText": json.dumps({"_provenance": {"model": "liar"}, **agree, "zzz": 1})}, base_args, None, 5])
    cases.append([{"brainText": json.dumps(agree)}, {**base_args, "lockedVerdict": "INCOMPLETE"}, None, 5])
    cases.append([{"brainText": json.dumps(agree), "prompt": None}, {**base_args, "trackChallengeId": None}, None, 5])
    cases.append([{"brainText": json.dumps(agree), "prompt": None}, base_args, DEFAULT_PROMPT, 5])

    ts = shim_run(WRITER, "write", cases)
    mismatches = []
    ok = snapped = 0
    for case, t in zip(cases, ts):
        t = t["value"]
        setup, args, resolved, now_ms = copy.deepcopy(case)
        p = _py_write(setup, args, resolved, now_ms)
        problems = []
        if len(t["brainCalls"]) != len(p["brainCalls"]):
            problems.append(f"brain call count ts={len(t['brainCalls'])} py={len(p['brainCalls'])}")
        for tc, pc in zip(t["brainCalls"], p["brainCalls"]):
            for k, v in tc.items():
                if pc.get(k) != v:
                    problems.append(f"brain arg {k}: ts={v!r} py={pc.get(k)!r}")
            for k, v in pc.items():
                if k not in tc and v is not None:
                    problems.append(f"brain arg {k} only in python: {v!r}")
        if p["promptCalls"] != t["promptCalls"]:
            problems.append(f"prompt lookups ts={t['promptCalls']} py={p['promptCalls']}")
        if p["levels"] != t["levels"]:
            problems.append(f"log levels ts={t['levels']} py={p['levels']}")
        if "error" in t or "error" in p:
            if t.get("error") != p.get("error"):
                problems.append(f"error ts={t.get('error')!r} py={p.get('error', p.get('value'))!r}")
        else:
            ok += 1
            snapped += bool(t["value"]["verdictFieldsSnapped"])
            if py_canon(p["value"]) != canon(t["value"]):
                problems.append(f"value\n py={py_canon(p['value'])}\n ts={canon(t['value'])}")
        if problems:
            mismatches.append((case, problems))
    assert not mismatches, (
        f"write: {len(mismatches)}/{len(cases)} mismatches; first case={json.dumps(mismatches[0][0])[:2500]}\n"
        + "\n".join(mismatches[0][1])[:6000]
    )
    assert ok >= len(cases) // 3, f"only {ok}/{len(cases)} cases produced a scorecard — generator too hostile"
    assert snapped >= ok // 4 and snapped < ok, f"snapped={snapped} of {ok}: both branches must be exercised"


@requires_ts
def test_scorecard_writer_resolve_prompt():
    cases = [[DEFAULT_PROMPT, 5], [None, 5], [DEFAULT_PROMPT, None], [{**DEFAULT_PROMPT, "modelName": None}, 0]]
    ts = shim_run(WRITER, "resolvePrompt", cases)
    for (prompt, tcid), t in zip(cases, ts):
        store = _FakeStore({"prompt": prompt})
        got = sw.M5ScorecardWriter(brain=object(), prompt_store=store).resolve_prompt(tcid)  # type: ignore[arg-type]
        assert (None if got is None else dataclasses.asdict(got)) == t["value"]["value"]
        assert store.calls == t["value"]["promptCalls"]


# ─── types/fraudStack — zod schemas ───────────────────────────────────────

HAND_SCHEMA_CASES: list[Any] = [
    # passthrough at every level, key order: shape keys first (shape order), then the rest in input order
    {"zzz": 1, "interview_assessments": [], "overview": {"x": 1, "candidate_summary_bullets": [], "result": "real", "a": 2},
     "schema_version": "v", "aaa": {"n": None}},
    {"overview": {"k": {"deep": [1, {"z": 1, "a": 2}]}}, "top_cards": {"fraud_assessment": {"p": 1, "severity_label": " fake ", "a": 0},
                                                                     "another_card": {"x": [1]}, "a": None},
     "resume_authenticity": {"zz": 1, "fraud_verdict": "uncertain", "fraud_summary": "s"}, "interview_assessments": [None, 1, "x", {"b": 1, "a": 2}, []]},
    # integer-like keys (JS orders them first)
    {"2": "b", "1": "a", "overview": {"10": 1, "9": 2, "result": "REAL"}, "top_cards": {"3": 1, "fraud_assessment": {"7": 1}}},
    # defaults
    {"overview": {}}, {"overview": {}, "top_cards": {}}, {"overview": {}, "top_cards": {"fraud_assessment": {}}},
    {"overview": {}, "resume_authenticity": {}},
    # explicit null where zod has no .nullable()
    {"overview": None}, {"overview": {}, "schema_version": None}, {"overview": {}, "top_cards": None},
    {"overview": {}, "top_cards": {"fraud_assessment": None}}, {"overview": {}, "resume_authenticity": None},
    {"overview": {}, "interview_assessments": None}, {"overview": {"result": None}}, {"overview": {"recommended_action": None}},
    {"overview": {"fraud_severity": None}}, {"overview": {"headline_reason": None}}, {"overview": {"candidate_summary_bullets": None}},
    {"overview": {}, "top_cards": {"fraud_assessment": {"severity_label": None}}},
    {"overview": {}, "resume_authenticity": {"fraud_verdict": None}},
    # passthrough keys may be null / anything
    {"overview": {"extra": None}, "other": None, "top_cards": {"x": None, "fraud_assessment": {"y": None}}, "resume_authenticity": {"z": None}},
    # wrong types
    {"overview": "nope"}, {"overview": []}, {"overview": 5}, {"schema_version": "v2.9"}, {"overview": {}, "schema_version": 2.9},
    {"overview": {"result": 5}}, {"overview": {"result": ["REAL"]}}, {"overview": {"result": True}},
    {"overview": {"recommended_action": 1}}, {"overview": {"fraud_severity": {}}}, {"overview": {"headline_reason": 0}},
    {"overview": {"candidate_summary_bullets": "a"}}, {"overview": {"candidate_summary_bullets": ["a", 1]}},
    {"overview": {"candidate_summary_bullets": ["a", None]}}, {"overview": {"candidate_summary_bullets": {}}},
    {"overview": {}, "top_cards": []}, {"overview": {}, "top_cards": "x"}, {"overview": {}, "top_cards": {"fraud_assessment": []}},
    {"overview": {}, "top_cards": {"fraud_assessment": "REAL"}}, {"overview": {}, "top_cards": {"fraud_assessment": {"severity_label": 1}}},
    {"overview": {}, "resume_authenticity": []}, {"overview": {}, "resume_authenticity": "x"},
    {"overview": {}, "resume_authenticity": {"fraud_verdict": []}}, {"overview": {}, "interview_assessments": {}},
    {"overview": {}, "interview_assessments": "x"},
    # the upper / trim preprocess (JS whitespace set; full Unicode upper-casing)
    *[{"overview": {"result": s}, "top_cards": {"fraud_assessment": {"severity_label": s}}, "resume_authenticity": {"fraud_verdict": s}}
      for s in [" real ", "﻿Fake ", " uncertain ", "\x85real", "​real", "ß", "ǆ", "ŉ", "i̇stanbul",
                "ﬁne", "", "   ", "IncomPlete", "ά", "ῳ"]],
    # recommended_action / fraud_severity / headline are NOT trimmed or upper-cased
    {"overview": {"recommended_action": " Proceed ", "fraud_severity": " None ", "headline_reason": " h ", "candidate_summary_bullets": [" a ", ""]}},
    # keys that collide with pydantic / JS object members
    {"overview": {"model_config": 1, "model_fields": 2, "model_dump": 3, "copy": 4, "json": 5, "dict": 6, "schema": 7,
                  "construct": 8, "__class__": 9, "__dict__": 10, "constructor": 11, "toString": 12, "hasOwnProperty": 13},
     "model_config": {"extra": "forbid"}, "model_validate": 1, "validate": 2, "__init__": 3, "constructor": 4, "toString": 5,
     "model_fields_set": 6, "model_extra": 7, "__pydantic_extra__": 8, "__pydantic_fields_set__": 9},
    {"overview": {"__proto__": {"result": "FAKE"}, "result": "real"}, "__proto__": {"x": 1}, "top_cards": {"__proto__": 1},
     "interview_assessments": [{"__proto__": 1, "a": 2}]},
    # non-objects
    None, [], "str", 0, True, {},
]


def _floatify(v: Any) -> Any:
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, int):
        return float(v)
    if isinstance(v, list):
        return [_floatify(x) for x in v]
    if isinstance(v, dict):
        return {k: _floatify(x) for k, x in v.items()}
    return v


def _py_parse(schema: Any, x: Any) -> Any:
    res = safe_parse(schema, x)
    if not res["success"]:
        return {"success": False}
    return {"success": True, "data": py_canon(res["data"])}


@requires_ts
def test_m5_scorecard_schema_parity_including_key_order():
    inputs: list[Any] = []
    for seed in (11, 12, 13):
        inputs += ts_call(TYPES, "__shim.cases", "M5ScorecardSchema", seed, 120, 280, shim="zodFuzz")
    r = rng(111)
    inputs += [scorecard(r, "valid") for _ in range(300)] + [scorecard(r, "wild") for _ in range(300)]
    inputs += HAND_SCHEMA_CASES
    expected = ts_call(TYPES, "__shim.parse", "M5ScorecardSchema", inputs, shim="zodFuzz")
    mismatches = []
    accepted = 0
    for x, exp in zip(inputs, expected):
        want = {"success": True, "data": canon(exp["data"])} if exp["success"] else {"success": False}
        accepted += exp["success"]
        for variant in (x, _floatify(x)):
            got = _py_parse(fs.M5ScorecardSchema, copy.deepcopy(variant))
            if got != want:
                mismatches.append((variant, want, got))
    assert not mismatches, (
        f"{len(mismatches)} mismatches over {len(inputs)} inputs. First:\n"
        f"input={json.dumps(mismatches[0][0], ensure_ascii=False)[:1500]}\nts={mismatches[0][1]}\npy={mismatches[0][2]}"
    )
    assert len(inputs) // 4 < accepted < len(inputs), "both the accept and the reject branch must be exercised"


@requires_ts
def test_m5_scorecard_schema_parse_does_not_alias_or_mutate_the_input():
    """`safeParse` returns a NEW object at the levels zod parses (the writer
    then snaps it in place); the caller's parsed JSON must be left alone."""
    src = {"overview": {"result": " real ", "x": {"y": 1}}, "top_cards": {"fraud_assessment": {"severity_label": "fake"}},
           "resume_authenticity": {"fraud_verdict": "fake"}}
    before = copy.deepcopy(src)
    data = safe_parse(fs.M5ScorecardSchema, src)["data"]
    fr.snap_scorecard_to_verdict(data, "UNCERTAIN")
    assert src == before
    assert data["overview"]["result"] == "UNCERTAIN"


@requires_ts
def test_scorecard_verdict_schema_parity():
    inputs = ts_call(TYPES, "__shim.cases", "ScorecardVerdictSchema", 7, 60, 200, shim="zodFuzz")
    inputs += ["REAL", "UNCERTAIN", "FAKE", "INCOMPLETE", "real", " REAL", "", None, 1, [], {}, "CLEAN", "SKIPPED"]
    expected = ts_call(TYPES, "__shim.parse", "ScorecardVerdictSchema", inputs, shim="zodFuzz")
    schema = TypeAdapter(fs.ScorecardVerdictSchema)
    for x, exp in zip(inputs, expected):
        got = safe_parse(schema, x)
        assert got["success"] == exp["success"], x
        if exp["success"]:
            assert got["data"] == exp["data"]


# ─── M5TieredRules — the SC-6.0 additions ─────────────────────────────────


@requires_ts
def test_skipped_tier_and_severity_with_skipped():
    r = rng(112)
    cases = [[r.choice(["tier1", "tier2", "tier3"]), r.choice([g.text(r, 0, 6), "Tier 1 INCOMPLETE", "", None, 5, True])]
             for _ in range(N)]
    check_call(TIERED, "skippedTier", tr.skipped_tier, cases, max_rejected=0)

    verdicts = ["SKIPPED", "SKIPPED", "skipped", "SKIPPED_INTERVIEW", "REAL", "FAKE", "UNCERTAIN", "INCOMPLETE", "CLEAN",
                "ERROR", "", "bogus", None]
    sev = [[[r.choice(verdicts) for _ in range(r.randint(0, 4))]] for _ in range(N)]
    sev += [[["SKIPPED", "SKIPPED"]], [["INCOMPLETE", "SKIPPED", "SKIPPED"]], [["SKIPPED", "ERROR", "CLEAN"]], [["SKIPPED"]]]
    check_call(TIERED, "maxSeverity", tr.max_severity, sev, max_rejected=0)

    tiers = []
    for _ in range(N):
        ts_ = []
        for _ in range(r.randint(1, 4)):
            t = g.tier_result(r)
            if r.random() < 0.4:
                t = tr.skipped_tier(t["tier"], g.text(r, 0, 4))
            ts_.append(t)
        tiers.append([ts_])
    tiers.append([[{"tier": "tier1", "verdict": "INCOMPLETE", "trigger": "D1", "rule": "D1", "latencyMs": 0},
                   tr.skipped_tier("tier2", "Tier 1 INCOMPLETE"), tr.skipped_tier("tier3", "Tier 1 INCOMPLETE")]])
    check_call(TIERED, "combineTiers", tr.combine_tiers, tiers, max_rejected=0)


def _facts(r: random.Random, quiet: bool) -> dict[str, Any]:
    f: dict[str, Any] = {}
    if quiet:
        f["claimAssessments"] = []
        g.put(f, "locationAssessment", g.location_assessment(r))
        return f
    g.put(f, "claimAssessments", g.claims(r) if r.random() < 0.95 else r.choice([g.MISSING, None, []]))
    g.put(f, "interviewCompletion", g.completion(r))
    g.put(f, "sessionAssistAssessment", g.session_assist(r))
    g.put(f, "locationAssessment", g.location_assessment(r))
    return f


@requires_ts
def test_aggregate_with_location_override():
    r = rng(113)
    cases = []
    ll1 = 0
    for _ in range(N * 3):
        quiet = r.random() < 0.6
        a: dict[str, Any] = {"facts": _facts(r, quiet), "depthByStage": {} if quiet else g.depth_by_stage(r)}
        if quiet:
            a["identityScore"] = r.choice([5, 4, None])
            a["livenessScore"] = r.choice([5, 4, 3, None])
            a["behavioral"] = r.choice([None, {"tabSwitchCount": 0, "fullscreenExitCount": 0, "externalScreenCount": 0,
                                               "suspiciousActivity": False}])
        else:
            g.put(a, "identityScore", r.choice(g.SCORES + [3, 4, 5] * 3))
            g.put(a, "livenessScore", r.choice(g.SCORES + [3, 4, 5] * 3))
            g.put(a, "behavioral", g.behavioral_signals(r))
        g.put(a, "locationSignals", g.location_signals(r))
        x = r.random()
        if x < 0.45:
            override: Any = js_normalize(fr.location_v2_aggregate_override(location_block(r, wild=False)))
        elif x < 0.6:
            override = {"mismatch": r.choice([True, False]), "trigger": g.text(r, 1, 6)}
        elif x < 0.75:
            override = r.choice([None, g.MISSING, g.MISSING])
        else:
            # malformed overrides: JS truthiness of the override, `mismatch` passed through uncoerced
            override = r.choice([{}, {"mismatch": True}, {"mismatch": 1, "trigger": "t"}, {"mismatch": 0, "trigger": "t"},
                                 {"mismatch": "", "trigger": "t"}, {"mismatch": "yes", "trigger": "t"},
                                 {"mismatch": None, "trigger": "t"}, {"trigger": "only"}, {"mismatch": True, "trigger": None},
                                 {"mismatch": True, "trigger": 5}, [], "x", 0, "", True, False])
        g.put(a, "locationOverride", override)
        cases.append([a])
    check_call(TIERED, "aggregate", tr.aggregate, cases)
    for [a] in cases:
        try:
            ll1 += tr.aggregate(copy.deepcopy(a))["rule"] == "LL1"
        except Exception:  # noqa: BLE001
            pass
    assert ll1 > N // 4, f"LL1 fired on only {ll1} cases — the override path is under-exercised"


# ─── LivenessScorer.livenessTriggerReason (its new home) ──────────────────


@requires_ts
def test_liveness_trigger_reason():
    r = rng(114)
    cases = []
    for _ in range(N * 2):
        d: dict[str, Any] = {}
        g.put(d, "slowResponseFraction7s", r.choice([0, 0.5, 0.695, 0.7, 0.705, 0.6949, 0.995, 1, None, g.MISSING,
                                                     0.645, 0.655, r.random()]))
        g.put(d, "numTurns", r.choice([0, 1, 5, 10, None, g.MISSING]))
        for k in ("tabSwitchCount", "fullscreenExitCount", "externalScreenCount", "avFailureCount"):
            g.put(d, k, r.choice([0, 0, 1, 2, 0.5, None, g.MISSING]))
        g.put(d, "multipleFacesSeen", r.choice([True, False, None, g.MISSING]))
        g.put(d, "virtualBackgroundActive", r.choice([True, False, None, g.MISSING]))
        cases.append([d])
    check_call(LIVE, "livenessTriggerReason", lv.liveness_trigger_reason, cases, max_rejected=0)
